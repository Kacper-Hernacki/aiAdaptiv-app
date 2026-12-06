"""Admin settings: domains, budgets, sign-in and models (wizard steps 2-4 and
the settings page). Admin only. Not a user-management panel: user levels stay
with the CLI (`aiadaptiv users set-level`).

- GET    /api/admin/settings                     everything below, as shown
- PUT    /api/admin/settings/domains             `{"domains": {"example.com": "internal"}}`
- PUT    /api/admin/settings/budgets             `{"per_user_monthly_usd", "global_monthly_usd"}`
- PUT    /api/admin/settings/sign-in/{provider}  `{"client_id", "client_secret"?, "tenant"?}`
- DELETE /api/admin/settings/sign-in/{provider}
- PUT    /api/admin/settings/models              `{"private": bool, "fast": {"provider",
                                                  "model"?, "api_key"?} | null}`
- POST   /api/admin/settings/models/test         `{"provider", "model"?, "api_key"?}`

Every PUT answers with the new GET body. Values are stored as `AppSetting`
rows (`settings_store`) and take effect on the next request through
`effective_policy` / `effective_settings`.

Secrets (OIDC client secrets, API keys) are stored Fernet-encrypted
(`aiadaptiv.secrets`). Responses carry only their last 4 characters; they
are never logged, and the "Test key" result is scrubbed of the key. They can
only be stored once `AIADAPTIV_SECRET_KEY` is set (409 otherwise). Secret
fields are plain strings without schema limits, so a validation error never
echoes a key back; they are checked by hand.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from aiadaptiv import llm, settings_store
from aiadaptiv import secrets as secret_box
from aiadaptiv.auth import PROVIDER_LABELS, PROVIDERS, provider_credentials
from aiadaptiv.config import ModelConfig, Policy, PolicyError, Settings, get_settings
from aiadaptiv.db import get_session
from aiadaptiv.deps import require_admin
from aiadaptiv.models import User
from aiadaptiv.routes.auth import callback_url

log = logging.getLogger(__name__)

router = APIRouter(tags=["settings"])

DOMAIN_RE = re.compile(r"^(?=.{3,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._:@\-]{4,200}$")
TENANT_RE = re.compile(
    r"^(common|organizations|consumers|"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|"
    r"[a-z0-9-]+(\.[a-z0-9-]+)+)$",
    re.I,
)
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:\-]+/[A-Za-z0-9._:\-/]{1,150}$")
MIN_KEY, MAX_KEY = 8, 500
MAX_SECRET = 500
MAX_DOMAINS = 50
MAX_TEST_DETAIL = 300


def _settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _require_secret_storage(settings: Settings) -> None:
    if not secret_box.can_store_secrets(settings.secret_key):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "set AIADAPTIV_SECRET_KEY to a long random value before storing keys",
        )


def _check_secret(value: str | None, what: str, low: int = 1, high: int = MAX_SECRET) -> str:
    """A pasted secret, stripped; the error never contains the value."""
    text = value.strip() if isinstance(value, str) else ""
    if not (low <= len(text) <= high) or any(c.isspace() for c in text):
        raise _unprocessable(f"the {what} does not look right")
    return text


# ---- the GET body ---------------------------------------------------------------
def _level_name(policy: Policy, level: int) -> str:
    try:
        return policy.level_name(level)
    except PolicyError:
        return str(level)


def _model_json(policy: Policy, spec: ModelConfig, last4: dict[str, str]) -> dict[str, Any]:
    return {
        "name": spec.name,
        "litellm_model": spec.litellm_model,
        "external": spec.external,
        "max_level": spec.max_level,
        "max_level_name": _level_name(policy, spec.max_level),
        "provider": llm.provider_label(spec),
        "api_key_ref": spec.api_key_ref,
        "key_last4": last4.get(spec.api_key_ref or ""),
    }


def settings_body(request: Request, session: Session) -> dict[str, Any]:
    base = _settings(request)
    policy = settings_store.effective_policy(session, base.policy)
    effective = settings_store.effective_settings(session, base)
    stored_oidc = settings_store.oidc_entries(session)
    last4 = settings_store.api_key_last4(session)
    fast = next((m for m in policy.models if m.external and m.api_key_ref), None)
    providers: dict[str, Any] = {}
    for provider in PROVIDERS:
        entry = stored_oidc.get(provider)
        creds = provider_credentials(effective, provider)
        providers[provider] = {
            "label": PROVIDER_LABELS[provider],
            "configured": creds is not None,
            "source": "app" if entry else ("environment" if creds else None),
            "client_id": creds[0] if creds else (entry or {}).get("client_id"),
            "secret_last4": (entry or {}).get("secret_last4") or None,
            "tenant": effective.microsoft_tenant if provider == "microsoft" else None,
            "redirect_uri": callback_url(request, provider),
        }
    return {
        "setup_complete": settings_store.setup_completed(session),
        "levels": list(policy.levels),
        "domains": {d: _level_name(policy, lvl) for d, lvl in sorted(policy.domains.items())},
        "default_clearance": _level_name(policy, policy.default_clearance),
        "budgets": policy.budgets.model_dump(),
        "models": [_model_json(policy, m, last4) for m in policy.models],
        "private_model": any(not m.external for m in policy.models),
        "fast": (
            {
                "provider": fast.api_key_ref,
                "model": fast.litellm_model,
                "key_last4": last4.get(fast.api_key_ref or ""),
            }
            if fast
            else None
        ),
        "fast_providers": [
            {"name": name, "label": p["label"], "default_model": p["model"]}
            for name, p in settings_store.FAST_PROVIDERS.items()
        ],
        "sign_in": {
            "auth_mode": effective.auth_mode,
            "public_url": base.public_url,
            "providers": providers,
        },
        "secrets_storable": secret_box.can_store_secrets(base.secret_key),
    }


@router.get("/api/admin/settings")
def get_settings_page(
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return settings_body(request, session)


def _save(request: Request, session: Session, field: str, value: Any) -> dict[str, Any]:
    try:
        settings_store.set_policy_field(session, field, value, _settings(request).policy)
    except PolicyError as exc:
        session.rollback()
        raise _unprocessable(str(exc)) from exc
    session.commit()
    return settings_body(request, session)


# ---- domains and budgets -----------------------------------------------------------
class DomainsBody(BaseModel):
    domains: dict[str, str | int] = Field(default_factory=dict)


@router.put("/api/admin/settings/domains")
def put_domains(
    body: DomainsBody,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Company email domains and the level a new user of each gets at first
    sign-in. Existing users keep their level (see users.py)."""
    if len(body.domains) > MAX_DOMAINS:
        raise _unprocessable(f"at most {MAX_DOMAINS} domains")
    policy = settings_store.effective_policy(session, _settings(request).policy)
    domains: dict[str, int] = {}
    for raw, level in body.domains.items():
        domain = raw.strip().lower().lstrip("@")
        if not DOMAIN_RE.match(domain):
            raise _unprocessable(f"not a domain name: {raw!r}")
        try:
            domains[domain] = policy.level_value(level)
        except PolicyError as exc:
            raise _unprocessable(str(exc)) from exc
    return _save(request, session, "domains", domains)


class BudgetsBody(BaseModel):
    per_user_monthly_usd: float = Field(ge=0, le=1_000_000)
    global_monthly_usd: float = Field(ge=0, le=10_000_000)


@router.put("/api/admin/settings/budgets")
def put_budgets(
    body: BudgetsBody,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return _save(request, session, "budgets", body.model_dump())


# ---- sign-in -------------------------------------------------------------------------
class SignInBody(BaseModel):
    client_id: str = ""
    client_secret: str | None = None
    tenant: str | None = None


def _require_known_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown sign-in provider")


@router.put("/api/admin/settings/sign-in/{provider}")
def put_sign_in(
    provider: str,
    body: SignInBody,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Store a Microsoft Entra ID or Google OIDC client. Omit `client_secret`
    to keep the stored one. Register the `redirect_uri` from GET with the
    provider; then use "Test sign-in" (`/login/{provider}`)."""
    _require_known_provider(provider)
    settings = _settings(request)
    _require_secret_storage(settings)
    client_id = body.client_id.strip()
    if not CLIENT_ID_RE.match(client_id):
        raise _unprocessable("the client id does not look right")
    secret = None
    if body.client_secret is not None and body.client_secret.strip():
        secret = _check_secret(body.client_secret, "client secret")
    tenant = None
    if provider == "microsoft":
        tenant = (body.tenant or "common").strip()
        if not TENANT_RE.match(tenant):
            raise _unprocessable("tenant: use your tenant id, a verified domain, or common")
    try:
        settings_store.set_oidc(
            session,
            provider,
            client_id=client_id,
            client_secret=secret,
            tenant=tenant,
            secret_key=settings.secret_key,
        )
    except ValueError as exc:
        session.rollback()
        raise _unprocessable(str(exc)) from exc
    session.commit()
    return settings_body(request, session)


@router.delete("/api/admin/settings/sign-in/{provider}")
def delete_sign_in(
    provider: str,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _require_known_provider(provider)
    settings_store.remove_oidc(session, provider)
    session.commit()
    return settings_body(request, session)


# ---- models ----------------------------------------------------------------------------
class FastBody(BaseModel):
    provider: str
    model: str | None = None
    api_key: str | None = None


class ModelsBody(BaseModel):
    private: bool = False
    fast: FastBody | None = None


def _fast_provider(name: str) -> str:
    if name not in settings_store.FAST_PROVIDERS:
        raise _unprocessable("provider must be openai, anthropic or mistral")
    return name


def _model_id(provider: str, model: str | None) -> str | None:
    if model is None or not model.strip():
        return None
    model = model.strip()
    if not MODEL_ID_RE.match(model) or model.split("/", 1)[0] != provider:
        raise _unprocessable(f"model must look like {provider}/<model name>")
    return model


@router.put("/api/admin/settings/models")
def put_models(
    body: ModelsBody,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Choose the models: "private" (the bundled Ollama, needs the `private`
    compose profile) and/or "fast" (an OpenAI, Anthropic or Mistral key). The
    fast model is external, may see documents up to `internal`, and prompts
    to it are redacted. With both, the fast model is preferred and the
    private one answers what the fast one may not see."""
    settings = _settings(request)
    base = settings_store.effective_policy(session, settings.policy)
    models: list[dict[str, Any]] = []
    keep_key: str | None = None
    if body.fast is not None:
        provider = _fast_provider(body.fast.provider)
        model = _model_id(provider, body.fast.model)
        if body.fast.api_key is not None and body.fast.api_key.strip():
            _require_secret_storage(settings)
            key = _check_secret(body.fast.api_key, "API key", MIN_KEY, MAX_KEY)
            settings_store.set_api_key(session, provider, key, settings.secret_key)
        elif provider not in settings_store.api_key_last4(session):
            raise _unprocessable("paste an API key for this provider")
        models.append(settings_store.fast_model(provider, base, model))
        keep_key = provider
    if body.private:
        models.append(settings_store.private_model(base))
    if not models:
        raise _unprocessable("choose at least one model")
    for provider in list(settings_store.api_key_last4(session)):
        if provider != keep_key:
            settings_store.remove_api_key(session, provider)
    return _save(request, session, "models", models)


class TestKeyBody(BaseModel):
    provider: str
    model: str | None = None
    api_key: str | None = None


@router.post("/api/admin/settings/models/test")
def check_key(
    body: TestKeyBody,
    request: Request,
    _admin: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """One tiny call to the provider ("Reply with OK.", one token back) with
    the pasted key, or the stored one. Nothing is stored; no document text is
    sent. `{"ok", "detail"}`; the detail never contains the key."""
    settings = _settings(request)
    provider = _fast_provider(body.provider)
    model = _model_id(provider, body.model)
    if body.api_key is not None and body.api_key.strip():
        key = _check_secret(body.api_key, "API key", MIN_KEY, MAX_KEY)
    else:
        try:
            key = settings_store.get_api_key(session, provider, settings.secret_key)
        except secret_box.SecretError as exc:
            return {"ok": False, "detail": str(exc)}
        if not key:
            raise _unprocessable("paste an API key to test")
    base = settings_store.effective_policy(session, settings.policy)
    spec = ModelConfig(**settings_store.fast_model(provider, base, model))
    try:
        llm.ping(spec, api_key=key)
    except Exception as exc:
        detail = secret_box.scrub(f"{type(exc).__name__}: {exc}", key)[:MAX_TEST_DETAIL]
        log.info("API key test for %s failed (%s)", provider, type(exc).__name__)
        return {"ok": False, "detail": detail}
    return {"ok": True, "detail": f"{settings_store.FAST_PROVIDERS[provider]['label']} answered."}
