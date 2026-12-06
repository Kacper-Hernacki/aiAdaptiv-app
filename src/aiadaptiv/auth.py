"""OIDC sign-in with Microsoft (Entra ID) and Google, via Authlib's Starlette client.

`build_oauth(settings)` registers every provider whose client id and secret
are set. The routes (`aiadaptiv.routes.auth`) run the authorization-code flow;
Authlib checks state and nonce and validates the ID token's signature against
the provider's JWKS. This module adds the provider-specific claim rules:

- **Issuer.** Google's is fixed. Microsoft's multi-tenant endpoints (`common`,
  `organizations`, `consumers`) publish the template
  `https://login.microsoftonline.com/{tenantid}/v2.0` as issuer, so a fixed
  comparison would reject every token; instead the `iss` claim must equal the
  template filled with the token's own `tid` claim. With a single-tenant
  setting (a tenant id) this gives the same result as a fixed issuer.
  Additionally, when `microsoft_tenant` is a tenant GUID, `tid` must match it.
- **Audience** must be our client id.
- **Email.** A sign-in without an email is refused. Google: `email_verified`
  must be true. Microsoft: we take `email`, else `preferred_username`.

  Caveat (Microsoft): Entra ID does not guarantee either claim is a verified
  address. `email` is set by the user's tenant admin and `preferred_username`
  is the sign-in name (UPN), which may be any domain the tenant has, or for
  guests an external address. With `microsoft_tenant=common` any tenant can
  sign in, so a hostile tenant could present someone else's address and get
  that user's account and clearance. We reject tokens that carry Microsoft's
  `xms_edov` ("email domain owner verified") claim set to false, but it is only
  present if the app registration adds it as an optional claim. **For
  production, set `AIADAPTIV_MICROSOFT_TENANT` to your own tenant id** (then only
  your directory's accounts can sign in) and add the `xms_edov` optional claim.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from authlib.integrations.starlette_client import OAuth

from aiadaptiv.config import Settings
from aiadaptiv.users import normalize_email

log = logging.getLogger(__name__)

PROVIDERS: tuple[str, ...] = ("microsoft", "google")
PROVIDER_LABELS = {"microsoft": "Microsoft", "google": "Google"}

MICROSOFT_AUTHORITY = "https://login.microsoftonline.com"
MICROSOFT_ISSUER_TEMPLATE = MICROSOFT_AUTHORITY + "/{tenantid}/v2.0"
GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPE = "openid email profile"

_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


class AuthError(Exception):
    """The provider's answer is not acceptable for sign-in (shown to the user)."""


@dataclass(frozen=True)
class Identity:
    email: str
    name: str | None
    provider: str


def microsoft_metadata_url(tenant: str) -> str:
    return f"{MICROSOFT_AUTHORITY}/{tenant}/v2.0/.well-known/openid-configuration"


def provider_credentials(settings: Settings, provider: str) -> tuple[str, str] | None:
    """(client_id, client_secret) when both are set, else None."""
    client_id = getattr(settings, f"{provider}_client_id", None)
    client_secret = getattr(settings, f"{provider}_client_secret", None)
    if client_id and client_secret:
        return client_id, client_secret
    return None


def apply_stored_oidc(settings: Settings, stored: dict[str, Any], secret_key: str) -> Settings:
    """`settings` with the OIDC clients saved in the app (step 14) on top.

    `stored` is `{provider: {client_id, client_secret (Fernet token), tenant}}`
    from `settings_store`. A stored provider replaces the environment's
    client for that provider. One whose secret cannot be decrypted (the
    secret key changed) is left out entirely, so it is not offered for
    sign-in rather than tried with a wrong secret.
    """
    from aiadaptiv import secrets as secret_box

    update: dict[str, Any] = {}
    for provider in PROVIDERS:
        entry = stored.get(provider)
        if not isinstance(entry, dict) or not entry.get("client_id"):
            continue
        try:
            secret = secret_box.decrypt(entry.get("client_secret", ""), secret_key)
        except secret_box.SecretError:
            log.warning("stored %s sign-in secret cannot be decrypted; provider disabled", provider)
            update[f"{provider}_client_id"] = None
            update[f"{provider}_client_secret"] = None
            continue
        update[f"{provider}_client_id"] = str(entry["client_id"])
        update[f"{provider}_client_secret"] = secret
        if provider == "microsoft" and entry.get("tenant"):
            update["microsoft_tenant"] = str(entry["tenant"])
    return settings.model_copy(update=update) if update else settings


def oidc_fingerprint(settings: Settings) -> str:
    """Changes whenever a configured OIDC client changes (to rebuild the registry)."""
    import hashlib

    parts = [settings.microsoft_tenant]
    for provider in PROVIDERS:
        creds = provider_credentials(settings, provider)
        parts.append("|".join(creds) if creds else "-")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def configured_providers(settings: Settings) -> list[str]:
    return [p for p in PROVIDERS if provider_credentials(settings, p)]


def build_oauth(settings: Settings, client_kwargs: dict[str, Any] | None = None) -> OAuth:
    """Authlib registry with every configured provider.

    `client_kwargs` is passed to the HTTP client (tests pass a mock
    `transport` so no request leaves the process).
    """
    oauth = OAuth()
    extra = dict(client_kwargs or {})
    for provider in configured_providers(settings):
        client_id, client_secret = provider_credentials(settings, provider)  # type: ignore[misc]
        metadata_url = (
            microsoft_metadata_url(settings.microsoft_tenant)
            if provider == "microsoft"
            else GOOGLE_METADATA_URL
        )
        oauth.register(
            name=provider,
            client_id=client_id,
            client_secret=client_secret,
            server_metadata_url=metadata_url,
            client_kwargs={"scope": SCOPE, **extra},
        )
    return oauth


def microsoft_issuer_valid(claims: Any, issuer: Any) -> bool:
    """`iss` must be the Microsoft v2.0 issuer for the token's own tenant (`tid`)."""
    tid = claims.get("tid")
    if not isinstance(tid, str) or not _GUID.match(tid):
        return False
    return issuer == MICROSOFT_ISSUER_TEMPLATE.format(tenantid=tid)


def claims_options(settings: Settings, provider: str) -> dict[str, Any]:
    """Options for Authlib's ID-token validation (issuer and audience)."""
    creds = provider_credentials(settings, provider)
    if creds is None:
        raise AuthError(f"provider {provider!r} is not configured")
    options: dict[str, Any] = {"aud": {"essential": True, "values": [creds[0]]}}
    if provider == "google":
        options["iss"] = {"essential": True, "values": list(GOOGLE_ISSUERS)}
    elif provider == "microsoft":
        options["iss"] = {"essential": True, "validate": microsoft_issuer_valid}
        tenant = settings.microsoft_tenant
        if _GUID.match(tenant):
            options["tid"] = {"essential": True, "value": tenant.lower()}
    else:
        raise AuthError(f"unknown provider {provider!r}")
    return options


def _truthy(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.lower() == "true")


def _falsy(value: Any) -> bool:
    return value is False or (isinstance(value, str) and value.lower() == "false")


def identity_from_claims(provider: str, claims: dict[str, Any]) -> Identity:
    """Validated ID-token claims -> Identity. Raises AuthError without a usable email."""
    if provider == "google":
        email = claims.get("email")
        if not email:
            raise AuthError("Google did not return an email address")
        if not _truthy(claims.get("email_verified")):
            raise AuthError("Google reports this email address as not verified")
    elif provider == "microsoft":
        email = claims.get("email") or claims.get("preferred_username")
        if not email:
            raise AuthError("Microsoft did not return an email address")
        if _falsy(claims.get("xms_edov")):
            raise AuthError("Microsoft reports this email domain as not verified")
    else:
        raise AuthError(f"unknown provider {provider!r}")

    name = claims.get("name")
    return Identity(
        email=clean_email(str(email)), name=str(name) if name else None, provider=provider
    )


MAX_NEXT_LENGTH = 2000


def safe_next(target: object, default: str = "/") -> str:
    """`target` if it is a same-origin relative path, else `default`.

    Used for the `next` parameter of the login routes (open-redirect guard).
    Accepted: a string of printable ASCII starting with a single "/" ("/ask",
    "/documents?id=3"). Refused: "//host" and "/\\host" (protocol-relative),
    any backslash, absolute URLs ("https://..."), control characters and
    whitespace (browsers drop tabs and newlines, so "/\t/host" would become
    "//host"), non-ASCII, and anything longer than MAX_NEXT_LENGTH.
    """
    if not isinstance(target, str) or not target or len(target) > MAX_NEXT_LENGTH:
        return default
    if not target.startswith("/") or target.startswith("//"):
        return default
    if "\\" in target or any(not (0x21 <= ord(c) <= 0x7E) for c in target):
        return default
    return target


def clean_email(email: str) -> str:
    """Normalized email, or AuthError if it does not look like one."""
    email = normalize_email(email)
    local, _, domain = email.rpartition("@")
    if not local or not domain or "." not in domain or any(c.isspace() for c in email):
        raise AuthError("not a usable email address")
    return email
