"""Users: clearance from policy, creation on first login.

Clearance rule (who decides a user's level, and when):

1. **Policy-pinned emails** (`users:` in aiadaptiv.yaml) get the pinned level on
   every login. The policy file is authoritative for them: editing the file
   raises or lowers them at their next login, and `aiadaptiv users set-level`
   refuses to change them (it would be overwritten).
2. **Everyone else** gets a level once, at first login: `domains:` (exact
   match on the part after the last "@", no subdomain matching), else
   `default_clearance`. After that the stored level is kept as is; only an
   admin changes it, with `aiadaptiv users set-level`. A later login never lowers
   (or raises) a level an admin set, and editing `domains:` or
   `default_clearance` does not touch existing users: use `set-level` for them.

`is_admin` always follows `admins:` in the policy, on every login, so removing
an email from `admins:` revokes admin rights at that user's next login.

The `policy` passed in by the sign-in routes is the effective one
(`settings_store.effective_policy`): the YAML file with the settings saved in
the app on top. Its `admins` are the file's plus the ones stored in the app
(the first admin from the setup claim); its `domains` may come from the app.

Emails are compared lower-cased and stripped. One user per email: signing in
with Google and with Microsoft under the same address is the same user.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiadaptiv.config import Policy
from aiadaptiv.models import User


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_domain(email: str) -> str:
    return normalize_email(email).rpartition("@")[2]


def resolve_clearance(policy: Policy, email: str) -> int:
    """Level for `email` per policy: `users` override → `domains` → `default_clearance`."""
    email = normalize_email(email)
    if email in policy.users:
        return policy.users[email]
    domain = email_domain(email)
    if domain and domain in policy.domains:
        return policy.domains[domain]
    return policy.default_clearance


def is_policy_pinned(policy: Policy, email: str) -> bool:
    """True when the policy file fixes this email's clearance (`users:`)."""
    return normalize_email(email) in policy.users


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == normalize_email(email))).first()


def get_or_create_user(
    session: Session,
    email: str,
    name: str | None,
    provider: str,
    policy: Policy,
) -> User:
    """Return the user for `email`, creating it on first login (see module doc).

    Flushes but does not commit; the caller commits.
    """
    email = normalize_email(email)
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise ValueError(f"not an email address: {email!r}")

    user = get_user_by_email(session, email)
    if user is None:
        user = User(
            email=email,
            name=name or None,
            provider=provider,
            clearance=resolve_clearance(policy, email),
            is_admin=email in policy.admins,
        )
        session.add(user)
    else:
        if name:
            user.name = name
        user.provider = provider
        user.is_admin = email in policy.admins
        if is_policy_pinned(policy, email):
            user.clearance = policy.users[email]
        # A level above the policy's highest level (levels removed from the
        # file) is clamped, so no user holds a level that no longer exists.
        user.clearance = min(user.clearance, policy.max_level)
    session.flush()
    return user


def set_clearance(session: Session, email: str, level: int, policy: Policy) -> User:
    """Admin change of a user's level (CLI). Raises LookupError / PermissionError."""
    user = get_user_by_email(session, email)
    if user is None:
        raise LookupError(f"no user with email {normalize_email(email)!r}")
    if is_policy_pinned(policy, email):
        raise PermissionError(
            f"{user.email} is pinned in the policy file (users:) at "
            f"{policy.level_name(policy.users[user.email])}; edit the policy file instead"
        )
    user.clearance = policy.level_value(level)
    session.flush()
    return user
