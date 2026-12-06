"""Static checks of the deployment templates (PLAN.md step 15).

Nothing here runs Docker, cloud-init or a server: the files are parsed and
inspected, and compared with the step 13 release files (install/).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from aiadaptiv.config import Settings

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
ENV_TEMPLATE = ROOT / "install" / ".env.template"
CADDYFILE = DEPLOY / "caddy" / "Caddyfile"
CADDY_OVERRIDE = DEPLOY / "caddy" / "docker-compose.caddy.yml"
CLOUD_INITS = {
    "hetzner": DEPLOY / "hetzner" / "cloud-init.yaml",
    "digitalocean": DEPLOY / "digitalocean" / "cloud-init.yaml",
}
RENDER = DEPLOY / "render" / "render.yaml"
DEPLOY_DOC = ROOT / "docs" / "deploy.md"

# Names a template may use that are not in .env.template, and why.
EXTRA_NAMES = {
    # Compose's own variable: adds docker-compose.caddy.yml to every command.
    "COMPOSE_FILE",
}
RENDER_EXTRA_NAMES = {
    # Backend address for the web service, built from source on Render.
    "API_URL",
}


def template_names() -> set[str]:
    """Every variable named in .env.template, set or commented out."""
    names = set()
    for line in ENV_TEMPLATE.read_text().splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=", line)
        if match:
            names.add(match.group(1))
    return names


@pytest.fixture(scope="module")
def names() -> set[str]:
    found = template_names()
    # Sanity: the template is the step 13 one.
    assert {"AIADAPTIV_AUTH_MODE", "AIADAPTIV_PUBLIC_URL", "AIADAPTIV_SETUP_TOKEN"} <= found
    return found


def write_file(doc: dict, path: str) -> dict:
    matches = [f for f in doc["write_files"] if f["path"] == path]
    assert len(matches) == 1, path
    return matches[0]


def bootstrap_script(doc: dict) -> str:
    return write_file(doc, "/usr/local/sbin/aiadaptiv-bootstrap")["content"]


@pytest.fixture(scope="module", params=sorted(CLOUD_INITS))
def cloud_init(request: pytest.FixtureRequest) -> tuple[str, str, dict]:
    path = CLOUD_INITS[request.param]
    text = path.read_text()
    return request.param, text, yaml.safe_load(text)


# --- cloud-init -------------------------------------------------------------


def test_cloud_init_parses(cloud_init: tuple[str, str, dict]) -> None:
    _, text, doc = cloud_init
    assert text.startswith("#cloud-config\n")
    assert isinstance(doc, dict)
    for key in ("packages", "write_files", "runcmd"):
        assert key in doc
    assert "docker-compose-plugin" in doc["packages"]
    assert doc["runcmd"][-1] == ["/usr/local/sbin/aiadaptiv-bootstrap"]


def test_cloud_inits_differ_only_in_comments() -> None:
    docs = [yaml.safe_load(p.read_text()) for p in CLOUD_INITS.values()]
    assert docs[0] == docs[1]


def test_cloud_init_eu_region_in_header() -> None:
    assert "--location fsn1" in CLOUD_INITS["hetzner"].read_text()
    assert "nbg1" in CLOUD_INITS["hetzner"].read_text()
    assert "--region fra1" in CLOUD_INITS["digitalocean"].read_text()


def test_cloud_init_embeds_the_caddy_files(cloud_init: tuple[str, str, dict]) -> None:
    _, _, doc = cloud_init
    assert write_file(doc, "/opt/aiadaptiv/Caddyfile")["content"] == CADDYFILE.read_text()
    assert (
        write_file(doc, "/opt/aiadaptiv/docker-compose.caddy.yml")["content"]
        == CADDY_OVERRIDE.read_text()
    )


def test_cloud_init_settings_have_no_secrets(cloud_init: tuple[str, str, dict]) -> None:
    _, _, doc = cloud_init
    settings = write_file(doc, "/etc/aiadaptiv/deploy.env")["content"]
    keys = re.findall(r"^([A-Z_]+)=", settings, re.MULTILINE)
    assert keys == ["AIADAPTIV_DOMAIN", "AIADAPTIV_VERSION", "COMPOSE_PROFILES"]
    assert not re.search(r"SECRET|TOKEN|PASSWORD|API_KEY", settings)


def test_bootstrap_downloads_and_verifies_the_release(cloud_init: tuple[str, str, dict]) -> None:
    _, _, doc = cloud_init
    script = bootstrap_script(doc)
    assert "https://github.com/$REPO/releases/download/v$AIADAPTIV_VERSION" in script
    assert "REPO=Kacper-Hernacki/aiAdaptiv-app" in script
    assert "for f in SHA256SUMS docker-compose.yml .env.template" in script
    # Same check as install.sh: both files listed, then sha256sum -c.
    assert r"(docker-compose\.yml|\.env\.template)$" in script
    assert "-eq 2" in script
    assert "sha256sum -c SHA256SUMS.needed" in script
    # Verification happens before anything is installed.
    assert script.index("sha256sum -c") < script.index("install -m 644")
    assert script.index("sha256sum -c") < script.index("docker compose up -d")


def test_bootstrap_writes_env(cloud_init: tuple[str, str, dict], names: set[str]) -> None:
    _, _, doc = cloud_init
    script = bootstrap_script(doc)
    written = dict(re.findall(r'set_env "\$ENV_FILE\.new" ([A-Z_]+) (.+)', script))
    assert set(written) <= names | EXTRA_NAMES, set(written) - names - EXTRA_NAMES
    assert written["AIADAPTIV_AUTH_MODE"] == "oidc"
    assert written["AIADAPTIV_PUBLIC_URL"] == '"https://$AIADAPTIV_DOMAIN"'
    assert written["AIADAPTIV_COOKIE_SECURE"] == "true"
    assert written["AIADAPTIV_BIND"] == "127.0.0.1"
    assert written["COMPOSE_FILE"] == '"docker-compose.yml:docker-compose.caddy.yml"'
    for secret in ("AIADAPTIV_SECRET_KEY", "AIADAPTIV_SETUP_TOKEN", "POSTGRES_PASSWORD"):
        assert "openssl rand -hex" in written[secret]
    # An existing .env is never replaced.
    assert 'if [ -e "$ENV_FILE" ]; then' in script


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh")
def test_bootstrap_is_valid_sh(cloud_init: tuple[str, str, dict], tmp_path: Path) -> None:
    _, _, doc = cloud_init
    script = tmp_path / "bootstrap.sh"
    script.write_text(bootstrap_script(doc))
    subprocess.run(["sh", "-n", str(script)], check=True)


# --- Caddy ----------------------------------------------------------------------


def test_caddy_override(names: set[str]) -> None:
    doc = yaml.safe_load(CADDY_OVERRIDE.read_text())
    assert set(doc["services"]) == {"caddy"}, "must not change the release services"
    caddy = doc["services"]["caddy"]
    assert caddy["image"].startswith("caddy:2")
    assert "80:80" in caddy["ports"] and "443:443" in caddy["ports"]
    used = set(re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", CADDY_OVERRIDE.read_text()))
    assert used and used <= names


def test_caddyfile_proxies_web_at_public_url(names: set[str]) -> None:
    text = CADDYFILE.read_text()
    used = set(re.findall(r"\{\$([A-Z_][A-Z0-9_]*)", text))
    assert used == {"AIADAPTIV_PUBLIC_URL"} and used <= names
    assert "reverse_proxy web:3000" in text


# --- Render -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def render() -> dict:
    return yaml.safe_load(RENDER.read_text())


def test_render_parses_and_is_in_frankfurt(render: dict) -> None:
    assert render["services"] and render["databases"]
    for item in [*render["services"], *render["databases"]]:
        assert item["region"] == "frankfurt", item["name"]


def test_render_env_names(render: dict, names: set[str]) -> None:
    for service in render["services"]:
        keys = {env["key"] for env in service.get("envVars", [])}
        assert keys <= names | RENDER_EXTRA_NAMES, keys - names - RENDER_EXTRA_NAMES
    app = next(s for s in render["services"] if s["name"] == "aiadaptiv-app")
    env = {e["key"]: e for e in app["envVars"]}
    assert env["AIADAPTIV_AUTH_MODE"]["value"] == "oidc"
    assert env["AIADAPTIV_PUBLIC_URL"].get("sync") is False
    assert env["AIADAPTIV_SECRET_KEY"].get("generateValue") is True
    assert env["AIADAPTIV_SETUP_TOKEN"].get("generateValue") is True
    assert env["AIADAPTIV_DATABASE_URL"]["fromDatabase"]["name"] == render["databases"][0]["name"]


def test_render_uses_the_released_app_image(render: dict) -> None:
    app = next(s for s in render["services"] if s["name"] == "aiadaptiv-app")
    assert app["type"] == "pserv", "the backend must not be public"
    assert app["runtime"] == "image"
    assert re.fullmatch(
        r"ghcr\.io/kacper-hernacki/aiadaptiv-app:[0-9][0-9A-Za-z.+-]*", app["image"]["url"]
    )


def test_render_database_url_works_with_psycopg(monkeypatch: pytest.MonkeyPatch) -> None:
    for given in ("postgresql://u:p@h:5432/d", "postgres://u:p@h:5432/d"):
        monkeypatch.setenv("AIADAPTIV_DATABASE_URL", given)
        assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@h:5432/d"
    monkeypatch.setenv("AIADAPTIV_DATABASE_URL", "postgresql+psycopg://u:p@h/d")
    assert Settings(_env_file=None).database_url == "postgresql+psycopg://u:p@h/d"


# --- docs/deploy.md ---------------------------------------------------------------


@pytest.fixture(scope="module")
def doc() -> str:
    return DEPLOY_DOC.read_text()


def test_doc_has_gdpr_section(doc: str) -> None:
    assert re.search(r"^## Data in the EU \(GDPR\)$", doc, re.MULTILINE)


def test_doc_names_eu_regions(doc: str) -> None:
    for region in ("fsn1", "nbg1", "fra1", "frankfurt"):
        assert region in doc


def test_doc_covers_redirect_uri_and_setup_code(doc: str) -> None:
    assert "<public url>/auth/{provider}/callback" in doc
    assert "AIADAPTIV_SETUP_TOKEN" in doc


RESIDENCY = re.compile(
    r"resid|hosting|hosted|host\b|region|locat|data cent|in the eu|within the eu|localis|localiz",
    re.IGNORECASE,
)


def test_doc_does_not_tie_the_ai_act_to_data_residency(doc: str) -> None:
    # Paragraph by paragraph: "AI Act" must never sit next to hosting or
    # residency wording (the AI Act does not require EU hosting).
    for paragraph in re.split(r"\n\s*\n", doc):
        if re.search(r"AI[\s-]+Act", paragraph, re.IGNORECASE):
            assert not RESIDENCY.search(paragraph), paragraph


def test_doc_mentions_every_template(doc: str) -> None:
    for path in (*CLOUD_INITS.values(), RENDER, CADDYFILE, CADDY_OVERRIDE):
        rel = path.relative_to(ROOT).as_posix()
        assert rel in doc or rel.rsplit("/", 1)[0] + "/" in doc, rel
