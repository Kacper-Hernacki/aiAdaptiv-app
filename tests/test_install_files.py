"""Static checks of the distribution files (PLAN.md step 13).

Nothing here runs Docker or touches the network: the compose file, the
installer and the release workflow are only parsed and inspected.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "install"
COMPOSE = INSTALL / "docker-compose.yml"
ENV_TEMPLATE = INSTALL / ".env.template"
INSTALL_SH = INSTALL / "install.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "images.yml"

OUR_IMAGE = re.compile(
    r"^ghcr\.io/kacper-hernacki/aiadaptiv-(app|web):\$\{AIADAPTIV_VERSION:-[0-9][0-9A-Za-z.+-]*\}$"
)


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text())


@pytest.fixture(scope="module")
def services(compose: dict) -> dict:
    return compose["services"]


@pytest.fixture(scope="module")
def install_sh() -> str:
    return INSTALL_SH.read_text()


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _keys(node: object) -> list[str]:
    """Every mapping key anywhere in a parsed YAML document."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            found.append(str(key))
            found.extend(_keys(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_keys(item))
    return found


def _depends_on(service: dict) -> set[str]:
    deps = service.get("depends_on") or []
    return set(deps) if isinstance(deps, (list, dict)) else set()


# --- compose -------------------------------------------------------------------


def test_compose_has_no_build_keys(compose: dict) -> None:
    assert "build" not in _keys(compose)
    assert not re.search(r"^\s*build\s*:", COMPOSE.read_text(), re.MULTILINE)


def test_every_service_has_an_image(services: dict) -> None:
    for name, service in services.items():
        assert service.get("image"), f"{name} has no image"


def test_our_images_are_pinned_to_the_version_variable(services: dict) -> None:
    ours = {name: s["image"] for name, s in services.items() if "aiadaptiv-" in s["image"]}
    assert {"app", "web"} <= set(ours)
    for name, image in ours.items():
        assert OUR_IMAGE.match(image), f"{name}: {image} is not pinned to AIADAPTIV_VERSION"


def test_no_image_uses_latest(services: dict) -> None:
    for name, service in services.items():
        image = service["image"]
        assert ":" in image.rsplit("/", 1)[-1], f"{name}: {image} has no tag"
        assert not image.endswith(":latest"), f"{name}: {image} uses :latest"


def test_ollama_only_in_private_profile(services: dict) -> None:
    ollama = {name for name, s in services.items() if "ollama" in name or "ollama" in s["image"]}
    assert ollama == {"ollama", "ollama-pull"}
    for name in ollama:
        assert services[name].get("profiles") == ["private"], name
    for name, service in services.items():
        if name not in ollama:
            assert "private" not in (service.get("profiles") or []), name


def test_app_does_not_wait_for_ollama(services: dict) -> None:
    for name in ("app", "web"):
        deps = _depends_on(services[name])
        assert "ollama-pull" not in deps, name
        assert "ollama" not in deps, name
    assert not services["app"].get("profiles"), "app must always run"
    assert not services["web"].get("profiles"), "web must always run"


def test_bundled_postgres_with_named_volume(compose: dict, services: dict) -> None:
    db = services["db"]
    assert db["image"].startswith("pgvector/pgvector:")
    assert "pgdata:/var/lib/postgresql/data" in db["volumes"]
    assert "pgdata" in compose["volumes"]
    # Optional dependency, so the `db` profile can be switched off for an external DB.
    assert services["app"]["depends_on"]["db"]["required"] is False


def test_database_url_is_overridable(services: dict) -> None:
    url = services["app"]["environment"]["AIADAPTIV_DATABASE_URL"]
    assert url.startswith("${AIADAPTIV_DATABASE_URL:-postgresql+psycopg://")
    assert "@db:5432/" in url


def test_web_keeps_the_internal_api_url(services: dict) -> None:
    assert services["web"]["environment"]["API_URL"] == "http://app:8000"


def test_sync_is_optional(services: dict) -> None:
    assert services["sync"].get("profiles") == ["sync"]


# --- .env.template -------------------------------------------------------------


def _template_vars() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_TEMPLATE.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key] = value
    return values


def test_env_template_covers_compose_variables() -> None:
    used = set(re.findall(r"\$\{([A-Z0-9_]+)", COMPOSE.read_text()))
    defined = set(_template_vars())
    optional_image_tags = {"PGVECTOR_TAG", "OLLAMA_TAG"}
    assert used - optional_image_tags <= defined, used - optional_image_tags - defined


def test_env_template_secrets_are_empty() -> None:
    values = _template_vars()
    for key in ("AIADAPTIV_SECRET_KEY", "AIADAPTIV_SETUP_TOKEN", "POSTGRES_PASSWORD"):
        assert values[key] == "", f"{key} must not ship with a value"


def test_env_template_says_dev_login_is_localhost_only() -> None:
    text = ENV_TEMPLATE.read_text()
    assert re.search(r"dev\b.*localhost", text)
    assert re.search(r"oidc\b.*any other address", text)


# --- install.sh ----------------------------------------------------------------


def test_install_sh_is_strict_posix_sh(install_sh: str) -> None:
    assert install_sh.startswith("#!/bin/sh\n")
    assert re.search(r"^set -eu$", install_sh, re.MULTILINE)
    assert "[[" not in install_sh, "bash-only test syntax"


def test_install_sh_parses() -> None:
    subprocess.run(["sh", "-n", str(INSTALL_SH)], check=True)


def test_install_sh_never_uses_sudo(install_sh: str) -> None:
    code = "\n".join(line for line in install_sh.splitlines() if not line.lstrip().startswith("#"))
    # The only mention allowed is the error message saying it never uses sudo.
    assert not re.search(r"\bsudo\b", code.replace("never uses sudo", ""))


def test_install_sh_never_overwrites_env(install_sh: str) -> None:
    # No redirect, copy or move writes straight into .env ...
    assert not re.search(r">\s*\"?\$ENV_FILE\"?(\s|$)", install_sh)
    assert not re.search(r">\s*\S*\.env\"?(\s|$)", install_sh)
    assert not re.search(r"^\s*(cp|mv)\b.*\"\$ENV_FILE\"\s*$", install_sh, re.MULTILINE)
    # ... it is only created through a hard link, which fails if .env exists,
    # and only after checking that it does not exist.
    assert 'if [ -e "$ENV_FILE" ]; then' in install_sh
    assert 'ln "$ENV_FILE.new" "$ENV_FILE"' in install_sh
    assert "ln -f" not in install_sh


def test_install_sh_verifies_checksums(install_sh: str) -> None:
    assert "SHA256SUMS" in install_sh
    assert "sha256sum -c" in install_sh
    assert "shasum -a 256 -c" in install_sh
    assert "checksum mismatch" in install_sh


def test_install_sh_pins_a_version(install_sh: str) -> None:
    assert re.search(r'^AIADAPTIV_VERSION="\$\{AIADAPTIV_VERSION:-[0-9.]+\}"$', install_sh, re.M)
    assert "releases/download/v$AIADAPTIV_VERSION" in install_sh


def test_install_sh_options_and_profiles(install_sh: str) -> None:
    for option in ("--yes", "--print", "--private", "--api-key"):
        assert option in install_sh
    assert "COMPOSE_PROFILES" in install_sh
    assert "db,private" in install_sh
    assert "AIADAPTIV_SETUP_TOKEN" in install_sh
    assert "docker compose version" in install_sh
    assert re.search(r"docker compose .* up -d", install_sh)


def test_install_sh_print_mode_runs_nothing(tmp_path: Path) -> None:
    """--print only prints: no files are created, no docker or downloads."""
    target = tmp_path / "aiadaptiv"
    result = subprocess.run(
        ["sh", str(INSTALL_SH), "--print", "--yes", "--dir", str(target)],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": "/usr/bin:/bin", "AIADAPTIV_RELEASE_URL": "https://invalid.example"},
    )
    assert not target.exists()
    assert "docker compose" in result.stdout
    assert "SHA256SUMS" in result.stdout


# --- workflow ------------------------------------------------------------------


def test_workflow_builds_both_images_multi_arch(workflow: dict) -> None:
    text = WORKFLOW.read_text()
    assert "ghcr.io/kacper-hernacki/aiadaptiv" in text
    names = {m["name"] for m in workflow["jobs"]["images"]["strategy"]["matrix"]["include"]}
    assert names == {"app", "web"}
    assert "linux/amd64,linux/arm64" in text
    assert "type=edge,branch=main" in text
    # PyYAML reads the bare `on:` key as True.
    triggers = workflow.get("on") or workflow.get(True)
    assert triggers["push"]["tags"] == ["v*"]
    assert triggers["push"]["branches"] == ["main"]


def test_workflow_signs_with_cosign_and_attests(workflow: dict) -> None:
    job = workflow["jobs"]["images"]
    assert job["permissions"]["id-token"] == "write"
    assert job["permissions"]["packages"] == "write"
    build = next(
        s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action@")
    )
    assert build["with"]["sbom"] is True
    assert str(build["with"]["provenance"]).startswith("mode=")
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert "cosign sign --yes" in runs


def test_workflow_publishes_sha256sums(workflow: dict) -> None:
    release = workflow["jobs"]["release"]
    assert release["needs"] == "images"
    runs = "\n".join(s.get("run", "") for s in release["steps"])
    assert "sha256sum docker-compose.yml .env.template install.sh > SHA256SUMS" in runs
    files = next(s for s in release["steps"] if "files" in s.get("with", {}))["with"]["files"]
    for name in ("docker-compose.yml", ".env.template", "install.sh", "SHA256SUMS"):
        assert f"dist/{name}\n" in files


def test_workflow_actions_are_pinned(workflow: dict) -> None:
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert re.search(r"@v\d+\.\d+\.\d+$", uses), f"{uses} is not pinned"
