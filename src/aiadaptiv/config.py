"""Settings (environment) and Policy (aiadaptiv.yaml).

`get_settings()` is the single entry point. Settings come from environment
variables prefixed `AIADAPTIV_` (and an optional `.env` file); the access policy
comes from the YAML file named by `AIADAPTIV_POLICY_FILE`.

Access levels are ordered integers: the position of the name in
`policy.levels` (default public=0, internal=1, confidential=2, restricted=3).
Everywhere outside this module levels are plain ints; the YAML may use names
or ints and they are converted here.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)

DEFAULT_LEVELS = ["public", "internal", "confidential", "restricted"]


class PolicyError(ValueError):
    """The policy file is missing required structure or names an unknown level."""


class ModelConfig(BaseModel):
    """One approved model. `max_level` is the highest document level it may see."""

    model_config = ConfigDict(extra="forbid")

    name: str
    litellm_model: str
    api_base: str | None = None
    external: bool = False  # external=True => Presidio redaction before the call
    max_level: int
    # Prices per 1k tokens. None means "ask litellm.completion_cost, else 0".
    input_cost_per_1k: float | None = None
    output_cost_per_1k: float | None = None
    # Which stored API key to pass (a provider name, e.g. "openai"; step 14).
    # The key itself lives encrypted in the database (`aiadaptiv.secrets`),
    # never in the policy.
    api_key_ref: str | None = None


class Budgets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_user_monthly_usd: float = 5.0
    global_monthly_usd: float = 100.0


class Redaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled_for_external: bool = True
    enabled_for_internal: bool = False
    entities: list[str] = Field(
        default_factory=lambda: [
            "PERSON",
            "EMAIL_ADDRESS",
            "PHONE_NUMBER",
            "IBAN_CODE",
            "CREDIT_CARD",
        ]
    )
    # spaCy model Presidio loads (step 5). Not in the PLAN.md YAML; optional.
    spacy_model: str = "en_core_web_sm"


def _default_models() -> list[dict[str, Any]]:
    return [
        {
            "name": "local",
            "litellm_model": "ollama/qwen2.5:1.5b",
            "api_base": "http://ollama:11434",
            "external": False,
            "max_level": len(DEFAULT_LEVELS) - 1,
            "input_cost_per_1k": 0,
            "output_cost_per_1k": 0,
        }
    ]


class Policy(BaseModel):
    """Parsed aiadaptiv.yaml. All level fields are ints after validation."""

    model_config = ConfigDict(extra="forbid")

    levels: list[str] = Field(default_factory=lambda: list(DEFAULT_LEVELS))
    default_clearance: int = 1
    admins: list[str] = Field(default_factory=list)
    users: dict[str, int] = Field(default_factory=dict)  # email -> clearance
    domains: dict[str, int] = Field(default_factory=dict)  # domain -> clearance
    # `aiadaptiv sync`: folder (relative to the synced root, "" = the root
    # itself) -> level. The longest matching folder wins; a file no rule
    # covers gets the highest level, so a forgotten folder is never exposed.
    folders: dict[str, int] = Field(default_factory=dict)
    models: list[ModelConfig] = Field(
        default_factory=lambda: [ModelConfig(**m) for m in _default_models()]
    )
    budgets: Budgets = Field(default_factory=Budgets)
    redaction: Redaction = Field(default_factory=Redaction)

    @model_validator(mode="before")
    @classmethod
    def _levels_to_ints(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        levels = data.get("levels") or list(DEFAULT_LEVELS)
        if len(set(levels)) != len(levels):
            raise PolicyError(f"duplicate level names in {levels}")
        data["levels"] = levels

        def conv(value: Any, where: str) -> int:
            return _level_to_int(levels, value, where)

        if "default_clearance" in data:
            data["default_clearance"] = conv(data["default_clearance"], "default_clearance")
        data["admins"] = [str(a).strip().lower() for a in data.get("admins") or []]
        data["users"] = {
            str(k).strip().lower(): conv(v, f"users.{k}")
            for k, v in (data.get("users") or {}).items()
        }
        data["domains"] = {
            str(k).strip().lower(): conv(v, f"domains.{k}")
            for k, v in (data.get("domains") or {}).items()
        }
        data["folders"] = {
            _folder_key(k): conv(v, f"folders.{k}") for k, v in (data.get("folders") or {}).items()
        }
        if data.get("models") is not None:
            models = []
            for m in data["models"]:
                if isinstance(m, dict):
                    m = dict(m)
                    # A model with no max_level may only see public documents.
                    m["max_level"] = conv(
                        m.get("max_level", 0), f"models.{m.get('name')}.max_level"
                    )
                models.append(m)
            data["models"] = models
        return data

    @model_validator(mode="after")
    def _check(self) -> Policy:
        if not self.models:
            raise PolicyError("policy must list at least one model")
        names = [m.name for m in self.models]
        if len(set(names)) != len(names):
            raise PolicyError(f"duplicate model names in {names}")
        return self

    # ---- helpers -------------------------------------------------------
    @property
    def max_level(self) -> int:
        return len(self.levels) - 1

    def level_value(self, level: str | int) -> int:
        """Level name or int -> validated int. Raises PolicyError if unknown."""
        return _level_to_int(self.levels, level, "level")

    def level_name(self, value: int) -> str:
        if not 0 <= value < len(self.levels):
            raise PolicyError(f"level {value} out of range 0..{self.max_level}")
        return self.levels[value]

    def model(self, name: str) -> ModelConfig | None:
        return next((m for m in self.models if m.name == name), None)

    def folder_level(self, relative_path: str) -> int:
        """Level of a synced file from its path relative to the synced root.

        Matches whole folder names, case-insensitively; the longest matching
        folder in `folders` wins. No match: the highest level (fail closed).
        """
        parts = _folder_key(relative_path).split("/")[:-1]  # drop the file name
        for depth in range(len(parts), -1, -1):
            key = "/".join(parts[:depth])
            if key in self.folders:
                return self.folders[key]
        return self.max_level


def _level_to_int(levels: list[str], value: Any, where: str) -> int:
    if isinstance(value, bool):
        raise PolicyError(f"{where}: invalid level {value!r}")
    if isinstance(value, int):
        if 0 <= value < len(levels):
            return value
        raise PolicyError(f"{where}: level {value} out of range 0..{len(levels) - 1}")
    if isinstance(value, str):
        name = value.strip().lower()
        if name in levels:
            return levels.index(name)
        if name.isdigit():
            return _level_to_int(levels, int(name), where)
    raise PolicyError(f"{where}: unknown level {value!r}; known: {levels}")


def _folder_key(path: Any) -> str:
    """Normalise a folder or file path for matching: "/", lower case, no ends."""
    text = str(path).replace("\\", "/").strip().strip("/").lower()
    parts = [p for p in text.split("/") if p not in ("", ".")]
    return "/".join(parts)


# Policy fields an admin may change in the app (stored as `AppSetting` rows
# "policy.<field>"; see `aiadaptiv.settings_store`). Level names are not among
# them: they are shown in the app, never edited there.
OVERRIDABLE_FIELDS = ("admins", "domains", "budgets", "models")


def layer_policy(base: Policy, overrides: dict[str, Any]) -> Policy:
    """`base` (the YAML policy) with the database settings on top: DB wins.

    - `domains`, `budgets`, `models`: a field set in the database replaces the
      YAML field as a whole (so an admin can also remove a YAML domain).
    - `admins`: the union of both. An admin listed in the YAML file stays one;
      the file is the owner's, the app cannot demote them.
    - When the database model list has an external model, redaction for
      external models is forced on (the wizard's "redaction on" default).

    The result is validated like the YAML file (unknown levels, duplicate
    model names and an empty model list raise `PolicyError`), so a bad
    database value fails closed instead of being ignored.
    """
    unknown = set(overrides) - set(OVERRIDABLE_FIELDS)
    if unknown:
        raise PolicyError(f"not overridable from the app: {sorted(unknown)}")
    if not overrides:
        return base
    data = base.model_dump()
    if "admins" in overrides:
        extra = [str(a).strip().lower() for a in overrides["admins"] or []]
        data["admins"] = sorted(set(base.admins) | set(extra))
    for name in ("domains", "budgets", "models"):
        if name in overrides:
            data[name] = overrides[name]
    if "models" in overrides and any(
        isinstance(m, dict) and m.get("external", False) for m in overrides["models"] or []
    ):
        data["redaction"]["enabled_for_external"] = True
    try:
        return Policy.model_validate(data)
    except ValidationError as exc:
        raise PolicyError(f"invalid settings saved in the app: {exc}") from exc


def is_loopback_origin(origin: str | None) -> bool:
    """True for an http(s) origin on this machine (localhost, 127.x, ::1)."""
    if not origin:
        return False
    host = (urlsplit(origin).hostname or "").lower()
    return (
        host == "localhost"
        or host.endswith(".localhost")
        or host == "::1"
        or host.startswith("127.")
    )


def load_policy(path: str | Path) -> Policy:
    """Read and validate a policy YAML file."""
    path = Path(path)
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise PolicyError(f"{path}: top level must be a mapping")
    return Policy.model_validate(raw)


def parse_public_url(value: str) -> str | None:
    """An http(s) origin ("https://host[:port]") without trailing slash.

    Empty means unset (None). Anything with a path, query, fragment or
    credentials is refused: the value is only ever an origin.
    """
    text = value.strip().rstrip("/")
    if not text:
        return None
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018  (raises ValueError on a bad port)
    except ValueError as exc:
        raise ValueError(f"public_url {value!r} is not a valid URL") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError(f"public_url must be an http(s) origin, got {value!r}")
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError(f"public_url must be an origin with no path, got {value!r}")
    if "\\" in text or parts.netloc.endswith(":") or any(c.isspace() for c in text):
        raise ValueError(f"public_url {value!r} is not a valid URL")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AIADAPTIV_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://aiadaptiv:aiadaptiv@localhost:5433/aiadaptiv"
    secret_key: str = "dev-insecure-change-me"
    auth_mode: Literal["oidc", "dev"] = "dev"
    # Mark the session cookie Secure (set true behind HTTPS).
    cookie_secure: bool = False
    # The origin users reach the app at ("https://kb.example.com"), e.g. when
    # a frontend proxy sends requests with an internal Host. When set, the
    # OIDC redirect URI is built from it instead of from the request.
    public_url: str | None = None

    microsoft_client_id: str | None = None
    microsoft_client_secret: str | None = None
    microsoft_tenant: str = "common"  # multi-tenant Entra ID endpoint
    google_client_id: str | None = None
    google_client_secret: str | None = None

    # First-run setup code (step 14). Unset: the app generates one at startup
    # while setup is pending, stores only its hash and logs it once.
    setup_token: str | None = None
    # Run that startup check (tests switch it off).
    setup_announce: bool = True

    embedding_backend: Literal["fastembed", "hash"] = "fastembed"
    fastembed_cache_dir: str | None = None

    policy_file: Path = Path("aiadaptiv.yaml")

    # Contact link in the footer of the leak-test PDF (`report_pdf`).
    audit_cta_url: str = "https://aiadaptiv.com"

    @field_validator("public_url", mode="before")
    @classmethod
    def _check_public_url(cls, value: Any) -> str | None:
        if value is None:
            return None
        return parse_public_url(str(value))

    @field_validator("database_url", mode="before")
    @classmethod
    def _psycopg_driver(cls, value: Any) -> Any:
        # Hosted Postgres (e.g. Render) hands out postgres:// or postgresql://
        # URLs; SQLAlchemy would pick psycopg2, which is not installed.
        if isinstance(value, str):
            for prefix in ("postgres://", "postgresql://"):
                if value.startswith(prefix):
                    return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    _policy: Policy | None = PrivateAttr(default=None)

    @property
    def policy(self) -> Policy:
        if self._policy is None:
            if self.policy_file.exists():
                self._policy = load_policy(self.policy_file)
            else:
                log.warning(
                    "policy file %s not found; using built-in defaults (no admins)",
                    self.policy_file,
                )
                self._policy = Policy()
        return self._policy


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings. Tests call `get_settings.cache_clear()` after changing env."""
    return Settings()
