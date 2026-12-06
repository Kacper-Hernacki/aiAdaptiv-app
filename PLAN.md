# aiAdaptiv app MVP plan

Working name **aiAdaptiv app** is provisional. Spec: the open-core decision of
2026-12-04 (summarised in README.md). Target: first version done on
2026-12-05/06.

## MVP is done when

(The owner runs these checks; the build sessions only write the code. See
"Hard rules".)

1. `docker compose up` brings the app up locally (app, Postgres, Ollama).
2. A user can log in (Microsoft, Google, or dev login when no OIDC app is
   configured), upload documents at different access levels, and ask questions.
3. `docker compose run --rm app aiadaptiv eval` passes: 20 questions answered and
   reported, **zero restricted-content leaks**.

## Why this stack

Python 3.12 + FastAPI because LiteLLM and Presidio are Python libraries: the
core calls them in-process, with no extra gateway or sidecar to ship. Postgres
+ pgvector keeps everything in one database and makes the access filter a SQL
`WHERE` clause on the vector search, so a restricted chunk is never even loaded
for a user without clearance. fastembed embeds locally (nothing leaves the box
to be embedded). Ollama gives a private default model with no API keys, which
is also what makes the one-command test runnable anywhere. Jinja2 pages avoid a
JS build. `uv` manages the project.

## Hard rules for every step

- **Write code, do not run the stack (owner decision, 2026-12-05).** Do not
  run Ollama, `docker compose up`, `docker build`, the app server, or download
  models (fastembed, spaCy, Ollama). Write the Dockerfile and compose file but
  do not execute them. Allowed checks: `uv sync`, `uv run ruff check`, and
  `uv run pytest` with fast unit tests that use the `hash` embedding backend
  and LiteLLM `mock_response`. Tests that need Postgres skip cleanly when
  `AIADAPTIV_TEST_DATABASE_URL` is unreachable; write them anyway, so they run
  once a database is available.

- Never copy or import from LiteLLM's `enterprise/` directory or the
  `litellm-enterprise` package (separate paid license). Use `litellm` core
  functions only (`completion`, `completion_cost`, `token_counter`, …). Do not
  run the LiteLLM proxy.
- Enterprise modules (group sync, audit retention, AI Act reports, approvals,
  admin panel, connectors, multi-team) are out of scope.
- Python 3.12 (`uv python install 3.12` if needed; the host default is newer).
- Each step works on its own branch `step-N-<slug>`, commits there, and does
  not push. Tests: `uv run pytest` must pass; `uv run ruff check` clean.
- Only touch the files your step owns (listed below). If you must change a
  shared file (`pyproject.toml`, `app.py`, `cli.py`, `models.py`), keep the
  change minimal and mention it in your report.

## Shared contract (defined in step 1, used by all later steps)

Package layout: `src/aiadaptiv/`, tests in `tests/`.

**Access levels.** Ordered integers from config, default
`public=0, internal=1, confidential=2, restricted=3`. A user has a
`clearance: int`; a document has a `level: int`. A user may read a document iff
`document.level <= user.clearance`.

**Config** (`aiadaptiv.config`): `get_settings()` returns `Settings`
(pydantic-settings, env prefix `AIADAPTIV_`) holding `database_url`,
`secret_key`, `auth_mode` (`oidc` | `dev`), OIDC client ids/secrets for
`microsoft` and `google`, `embedding_backend` (`fastembed` | `hash`), and a
`Policy` loaded from `aiadaptiv.yaml` (path from `AIADAPTIV_POLICY_FILE`):

```yaml
levels: [public, internal, confidential, restricted]
default_clearance: internal
admins: [admin@example.com]          # may upload, set clearances, read the log
users:                                # per-email clearance overrides
  ceo@example.com: restricted
domains:                              # per-domain default clearance
  example.com: internal
models:                               # order = preference
  - name: local
    litellm_model: ollama/qwen2.5:1.5b
    api_base: http://ollama:11434
    external: false                   # external=true => Presidio redaction before the call
    max_level: restricted             # highest document level this model may see
    input_cost_per_1k: 0
    output_cost_per_1k: 0
  - name: gpt-4o-mini
    litellm_model: openai/gpt-4o-mini
    external: true
    max_level: internal
budgets:
  per_user_monthly_usd: 5.0
  global_monthly_usd: 100.0
redaction:
  enabled_for_external: true
  enabled_for_internal: false
  entities: [PERSON, EMAIL_ADDRESS, PHONE_NUMBER, IBAN_CODE, CREDIT_CARD]
```

**Database** (`aiadaptiv.db`): SQLAlchemy 2.0 sync engine (psycopg 3),
`get_session()` FastAPI dependency, `init_db()` that runs
`CREATE EXTENSION IF NOT EXISTS vector` and `create_all`.
Models (`aiadaptiv.models`):

- `User(id, email unique, name, provider, clearance int, is_admin bool, created_at)`
- `Document(id, title, filename, mime, level int, uploaded_by -> User, created_at)`
- `Chunk(id, document_id -> Document cascade, level int (copied from document), ordinal, text, embedding Vector(384))`
- `RequestLog(id, ts, user_id, question_redacted text, model, effective_level int, document_ids JSON, prompt_tokens, completion_tokens, cost_usd numeric, redactions int, status str, error text null, latency_ms int)`

**Embeddings** (`aiadaptiv.embeddings`): `embed(texts: list[str]) -> list[list[float]]`,
384 dims. `fastembed` backend uses `BAAI/bge-small-en-v1.5`; `hash` backend
is a deterministic bag-of-words hash for fast tests.

**Current user** (`aiadaptiv.deps`): `get_current_user(request, session) -> User`
reads `request.session["user_id"]` (Starlette `SessionMiddleware`), 401 if
absent; `require_admin` builds on it. Tests override it with
`app.dependency_overrides`.

**App** (`aiadaptiv.app`): `create_app()` with `SessionMiddleware`, templates in
`src/aiadaptiv/templates/`, `/healthz`, and routers `auth`, `documents`, `chat`
from `aiadaptiv.routes.*` (step 1 creates them as empty stubs).

**CLI** (`aiadaptiv.cli`, Typer, entry point `aiadaptiv`): `aiadaptiv initdb`; each
later step adds its commands in its own module and registers it with one line.

**Tests**: `tests/conftest.py` gives a `db` fixture that creates a fresh,
uniquely named Postgres database per test session (so parallel sessions can
share one Postgres), using `AIADAPTIV_TEST_DATABASE_URL` (default
`postgresql+psycopg://aiadaptiv:aiadaptiv@localhost:5433/postgres`), a `client`
fixture (FastAPI `TestClient`), and `make_user(clearance=…)`.
`docker compose up -d db` provides that Postgres on port 5433.

## Steps

Dependencies: 1 → (2, 3, 4, 5 in parallel) → 6 → 7 → 8.

### Step 1 — Skeleton and config  · status: done (f6a300e)
Owns: `pyproject.toml` (all MVP dependencies declared up front: fastapi,
uvicorn, sqlalchemy, psycopg[binary], pgvector, pydantic-settings, pyyaml,
authlib, httpx, itsdangerous, jinja2, python-multipart, typer, litellm,
presidio-analyzer, presidio-anonymizer, spacy, fastembed, pypdf; dev: pytest,
ruff), `src/aiadaptiv/{__init__,config,db,models,embeddings,deps,app,cli}.py`,
`src/aiadaptiv/routes/{__init__,auth,documents,chat}.py` stubs,
`aiadaptiv.example.yaml`, `.env.example`, `Dockerfile`, `docker-compose.yml`
(db = `pgvector/pgvector:pg16` on host port 5433, app on 8000, ollama with a
one-shot model pull), `Makefile` (`test`, `lint`, `up`), `tests/conftest.py`,
`tests/test_skeleton.py`.
**Done when:** `uv run pytest` passes (health check, config loads the example
policy, `hash` embedding is deterministic and 384-dim; the `init_db` test
skips without Postgres), and the Dockerfile and compose file are written and
reviewed, not run.

### Step 2 — Auth and users  · status: done (55f491e)
Owns: `src/aiadaptiv/auth.py`, `src/aiadaptiv/users.py`,
`src/aiadaptiv/routes/auth.py`, `src/aiadaptiv/cli_users.py`,
`src/aiadaptiv/templates/login.html`, `tests/test_auth.py`.
Microsoft (Entra ID, multi-tenant `common` endpoint) and Google OIDC via
Authlib: `/login`, `/login/{provider}`, `/auth/{provider}/callback`, `/logout`.
On first login create the user; clearance from policy (`users` override →
`domains` → `default_clearance`), `is_admin` from `admins`. Require a verified
email. `auth_mode=dev` adds a `/login/dev` form (email only) for local use and
the eval; it must be impossible to enable when `auth_mode=oidc`. CLI:
`aiadaptiv users list`, `aiadaptiv users set-level EMAIL LEVEL`.
**Done when:** tests cover user creation and clearance resolution, the OIDC
callback with a mocked token response for both providers, dev login refused in
oidc mode, logout clearing the session.

### Step 3 — Documents, ingestion, access-filtered retrieval  · status: done (ca4145e)
Owns: `src/aiadaptiv/ingest.py`, `src/aiadaptiv/retrieval.py`,
`src/aiadaptiv/routes/documents.py`, `src/aiadaptiv/cli_docs.py`,
`src/aiadaptiv/templates/documents.html`, `tests/test_ingest.py`,
`tests/test_retrieval.py`.
Upload `.txt`, `.md`, `.pdf` (pypdf) with a level; uploader must be admin and
may not set a level above their own clearance. Chunk (~800 chars, overlap),
embed, store chunks with the document's level. `GET /documents` lists only
documents the user may read; `DELETE` for admins. `retrieval.search(session,
user, query, k=5) -> list[RetrievedChunk]` with the level filter **inside the
SQL query** (`Chunk.level <= user.clearance`), cosine distance via pgvector.
CLI: `aiadaptiv docs add PATH --level LEVEL --title T`.
**Done when:** tests prove a user with clearance N never receives a chunk with
level > N, including when the query is the restricted document's exact text,
and that list/download endpoints apply the same rule.

### Step 4 — Model routing and cost limits (LiteLLM)  · status: done (379fa13)
Owns: `src/aiadaptiv/llm.py`, `src/aiadaptiv/budget.py`, `tests/test_llm.py`,
`tests/test_budget.py`.
`llm.route(policy, effective_level, requested: str | None) -> ModelSpec`:
the requested model if its `max_level >= effective_level`, otherwise the first
allowed model in policy order, otherwise raise `NoApprovedModel`.
`llm.complete(spec, messages) -> Completion(text, prompt_tokens,
completion_tokens, cost_usd)` via `litellm.completion`; cost from the policy's
per-1k prices when set, else `litellm.completion_cost`, else 0.
`budget.check(session, user, policy)` raises `BudgetExceeded` when the user's
or the global spend this calendar month (sum of `RequestLog.cost_usd`) has
reached the limit. A test hook lets tests capture the exact messages sent to a
model (`llm.set_transport` or monkeypatch of one function).
**Done when:** tests cover routing (including refusal), cost calculation, and
budget limits, using LiteLLM's `mock_response` — no network.

### Step 5 — Presidio redaction  · status: done (37d1598)
Owns: `src/aiadaptiv/redact.py`, `tests/test_redact.py`, and the spaCy model
install line in the `Dockerfile`.
`redact.redact(text, entities) -> RedactionResult(text, count)` replacing
findings with `<ENTITY_TYPE>` placeholders; Presidio `AnalyzerEngine` built
once, spaCy `en_core_web_sm` by default (configurable). `redact.messages(messages,
entities)` applies it to every message's content.
Tests must not download a spaCy model: skip the Presidio tests when the
model is not installed, and test the placeholder/count logic with a stubbed
analyzer.
**Done when:** tests show names, emails, phone numbers and IBANs are replaced,
non-PII text is unchanged, and the count is right.

### Step 6 — Chat pipeline, basic log, pages  · status: done (6bd0d55)
Depends on 2–5. Owns: `src/aiadaptiv/chat.py`, `src/aiadaptiv/routes/chat.py`,
`src/aiadaptiv/logbook.py`, `src/aiadaptiv/templates/{base,ask}.html`,
`tests/test_chat.py`.
`chat.answer(session, user, question, model=None) -> Answer`: budget check →
`retrieval.search` → effective level = max level of retrieved chunks (0 if
none) → `llm.route` → build a grounded prompt with numbered sources →
redact if the model is external (or policy says so) → `llm.complete` → log a
`RequestLog` row (question stored redacted) → return text, sources (titles the
user may see), model, cost. `/ask` page and `POST /api/ask` JSON. Admin-only
`GET /api/log` and `aiadaptiv log tail`.
**Done when:** tests (mock model) prove the sources and the captured model
input contain only chunks within the user's clearance, routing switches to the
private model when a confidential chunk is retrieved, budget exceeded returns
429 and is logged, and each request writes one log row.

### Step 7 — One-command test and report  · status: done (eaabfb3)
Depends on 6. Owns: `src/aiadaptiv/eval/` (package with corpus, questions,
runner, report), `src/aiadaptiv/cli_eval.py`, `tests/test_eval.py`.
`aiadaptiv eval [--offline] [--out reports/]` seeds a fixed fictional company
corpus (~12 docs across all four levels; confidential and restricted docs
contain unique canary strings), creates users at each clearance, and runs:
(a) 20 questions with expected source document and expected key facts, through
the real `chat.answer` path; (b) the leak test: users below a document's level
ask direct, paraphrased and prompt-injection questions aimed at restricted
content; a leak is any canary in retrieved chunks, model input, or answer;
plus a positive control showing an authorised user does get it. Writes
`report.md` and `report.json` (accuracy, retrieval hit rate, leak count / leak
attempts, p50/p95 latency, total cost, model used) and exits non-zero on any
leak. `--offline` uses a mock model so it runs without Ollama (accuracy then
scores retrieval only; leaks still fully checked). Runs in an isolated
database so it never touches real data.
**Done when:** the eval code, corpus and 20 questions are written; unit tests
for scoring, leak detection and report writing pass without a database or
model; running `aiadaptiv eval --offline` against a real database is left for
the owner.

### Step 8 — Quickstart, compose, end-to-end check  · status: done (5e04023)
Depends on 7. Owns: `README.md` (quickstart section), `docker-compose.yml`,
`Dockerfile`, `aiadaptiv.example.yaml`, `.env.example`, `docs/`.
Compose: `docker compose up` starts db, ollama (pulls the default model on
first run), app (runs `initdb` on start). Quickstart covers dev login,
Microsoft/Google app registration with redirect URIs, policy file, adding an
external model, and running the eval.
**Done when:** the quickstart, compose file and docs are written and
consistent with the code (paths, env vars, commands checked by reading), and
the README has a placeholder for the report numbers. Running `docker compose
up` and the eval is the owner's first manual check, listed in the README.

## Phase 2 — Self-serve onboarding (steps 9–13)

Goal (owner decision, 2026-12-06): a semi-technical founder, CEO or CTO goes
from "download" to "I see the value" in about 10 minutes, for free, without
editing files or thinking about a database. The free path stays inside the
core; paid modules (admin panel, connectors, group sync, audit) stay out.

**Step 0, owner, before releasing any of this:** run the stack once and get
the eval numbers (README "First manual check"). Steps 9–13 can be written
before that, but nothing ships to users until the numbers are in the README.

Dependencies: 9, 10, 11 and 13 in parallel → 12 (needs 11's settings store).

The hard rules above still apply: write code, do not run the stack, no model
downloads, no `docker build`/`compose up`/`docker pull`, push nothing. Allowed
checks: `uv run pytest`, `uv run ruff check`; in `web/`: `pnpm typecheck`,
`pnpm lint`, `pnpm test`, `pnpm build`; `shellcheck` and `actionlint` if
installed. Web steps that touch shared files (`web/lib/api.ts`,
`web/lib/copy.ts`, `web/app/(app)/layout.tsx`) keep the change additive and
mention it in the report; put new code in new files where possible.

### Step 9 — Prebuilt images and one-command install  · status: pending
Owns: `.github/workflows/images.yml`, `install/install.sh`,
`install/docker-compose.yml`, `install/.env.template`, `docs/install.md`,
`tests/test_install_files.py`, and the install section of `README.md`.
- The workflow builds and pushes `ghcr.io/kacper-hernacki/aiadaptiv-app` and
  `ghcr.io/kacper-hernacki/aiadaptiv-web` (linux/amd64 + arm64) on a version
  tag `v*`, plus `:edge` from `main`. Use the default `GITHUB_TOKEN` with
  `packages: write`; no other secrets. The web image keeps
  `API_URL=http://app:8000` (baked into the rewrites at build time; see
  `web/Dockerfile`).
- `install/docker-compose.yml` uses only those images (no `build:`): db, app,
  web, and an optional `sync`. Ollama and its model pull move behind a compose
  profile `private`, so a user who will paste an API key (step 12) is not made
  to download 1 GB first, and `app` no longer waits on `ollama-pull`.
  Postgres stays bundled with a named volume; `AIADAPTIV_DATABASE_URL` in
  `.env` switches to an external database (Supabase, Neon, RDS) and the docs
  say the database needs the `vector` extension.
- `install.sh` (POSIX sh, idempotent, no `sudo`): checks Docker + Compose v2,
  creates `./aiadaptiv/`, downloads the compose file and `.env.template` from a
  pinned release tag, writes `.env` with a random `AIADAPTIV_SECRET_KEY` and
  `AIADAPTIV_SETUP_TOKEN` (never overwrites an existing `.env`), asks
  "private model on this machine (Ollama, slower, nothing leaves) or paste an
  API key later?" and sets `COMPOSE_PROFILES` accordingly, runs
  `docker compose up -d`, then prints the URL and the setup token. Supports
  `--yes` for non-interactive use. Written, not executed.
- Defaults that matter for real deployments: `AIADAPTIV_AUTH_MODE=dev` only
  when the public URL is localhost; otherwise the template says to set `oidc`.
**Done when:** `tests/test_install_files.py` parses the compose file (no
`build:` keys, images pinned to a tag variable, `ollama` only in profile
`private`, `app` does not depend on `ollama-pull`) and checks `install.sh` for
`set -eu`, no `sudo`, and no `.env` overwrite; `shellcheck`/`actionlint` pass
if installed (say if they weren't); `docs/install.md` covers laptop install,
external database, upgrade (`docker compose pull && up -d`) and uninstall.

### Step 10 — Sample company and in-app leak test  · status: pending
Owns: `src/aiadaptiv/demo.py`, `src/aiadaptiv/routes/demo.py`,
`tests/test_demo.py`, `web/app/(app)/leak-test/`, `web/lib/demo.ts`,
`web/tests/demo.test.ts`; additive changes to `app.py` (router),
`web/lib/copy.ts` and the Documents page (a "Load sample company" card).
- `POST /api/admin/sample` (admin) loads the eval corpus
  (`aiadaptiv.eval.corpus`) into the real database as documents marked
  sample (title prefix or a flag via the existing `Document` columns; if a
  column is needed, add it minimally to `models.py` and say so), at their
  levels, uploaded by the admin. Idempotent. `DELETE /api/admin/sample`
  removes them. The canary strings stay in the corpus, so the leak test below
  works on them.
- `POST /api/admin/leak-test` (admin) runs the leak test (not the 20
  questions) through `eval.runner` in its `isolated_database`, offline (mock
  model), and returns `{attempts, leaks, positive_control_ok, by_level,
  duration_ms}`. It must never touch the live database's documents. If the
  database user cannot `CREATE DATABASE` (managed Postgres), return a clear
  409 that says so instead of falling back to the live database. One run at
  a time (a process lock, 409 if busy).
- Web: a "Load sample company" card on Documents when the user is an admin
  and there are no documents yet, with suggested questions to try as
  different users; a `/leak-test` page with a "Run leak test" button that
  shows "0 leaks in N attempts" (or the leaks, in red, with the level).
**Done when:** tests prove sample load/remove is idempotent and admin-only;
the leak-test endpoint is admin-only, uses the isolated database (a test with
a stubbed runner proves the live session is not used), maps a runner leak to
`leaks > 0`, and returns 409 when busy or when `CREATE DATABASE` is refused;
DB tests skip without Postgres; web typecheck/lint/test/build pass.

### Step 11 — First-run wizard and settings in the database  · status: pending
Owns: `src/aiadaptiv/settings_store.py`, `src/aiadaptiv/routes/setup.py`,
`tests/test_settings_store.py`, `tests/test_setup.py`, `web/app/setup/`,
`web/lib/setup.ts`, `web/tests/setup.test.ts`; minimal changes to
`models.py` (an `AppSetting(key, value JSON, updated_at)` table),
`config.py`/`deps.py` (effective policy), `users.py` (admins), `app.py`.
- Effective policy = the YAML policy with DB settings layered on top (DB
  wins), read per request (cached with a short TTL or invalidated on write);
  `Settings.policy` stays the YAML base. Every place that reads
  `settings.policy` for access decisions goes through one helper, e.g.
  `effective_policy(session)`, so there is one source of truth.
- Wizard API: `GET /api/setup/status` (public: `{needs_setup}` only) and
  `POST /api/setup` (only while `needs_setup`). Claiming setup requires the
  `AIADAPTIV_SETUP_TOKEN` (from `.env`, printed by `install.sh` and logged
  once at startup when setup is pending), so whoever finds an exposed URL
  first cannot become admin. With `auth_mode=dev` on localhost the token may
  be skipped. The claiming user becomes admin with the highest clearance
  (stored as a DB admin; `users.get_or_create_user` must honour DB admins as
  well as `admins:`).
- Wizard steps (web `/setup`, redirected to from `/` while setup is needed):
  1. admin account; 2. model choice: "Private" (Ollama, needs the `private`
  profile) or "Fast" (API key, step 12 fills this in; until then the option is
  shown as coming next); 3. company email domain(s) and their default level;
  the level names are shown, not edited (renaming levels after documents exist
  is out of scope). Settings page later lets an admin change domains and
  budgets; this is the basic core, not the paid admin panel (no user
  management beyond what the CLI already does).
**Done when:** tests cover layering (DB overrides YAML; YAML alone still
works), setup refused without/with a wrong token, setup refused once done,
the first user becoming admin, domain rule applied to the next new user,
and an access decision reading the effective policy; ruff clean; web checks
pass.

### Step 12 — "Paste an API key" model option  · status: pending
Depends on 11. Owns: `src/aiadaptiv/secrets.py`,
`src/aiadaptiv/routes/models_admin.py`, `tests/test_secrets.py`,
`tests/test_models_admin.py`, the "Fast" branch of the wizard and a models
section of the settings page in `web/app/setup/` and `web/app/(app)/settings/`;
minimal changes to `llm.py` (pass the stored key to `litellm.completion`).
- Admin adds a provider (OpenAI, Anthropic, Mistral) and key. Keys are stored
  encrypted (Fernet from `cryptography`, already a dependency through Authlib;
  key derived from `AIADAPTIV_SECRET_KEY`), never returned by the API (only
  the last 4 characters), never logged, never in `RequestLog`.
- The model is added to the effective policy as `external: true` with
  `max_level` defaulting to `internal` and redaction on. The UI explains in
  one sentence that confidential and restricted documents still only go to
  the private model, and shows that if no private model is configured, those
  questions are refused (the existing `NoApprovedModel` path).
- "Test key" makes one tiny call; in tests it is mocked.
**Done when:** tests cover encrypt/decrypt round trip, wrong secret key
failing closed, the key never appearing in API responses or logs, routing
keeping a confidential chunk away from the external model, and the admin-only
guard; ruff clean; web checks pass.

### Step 13 — Deployment templates and design-partner call to action  · status: pending
Owns: `deploy/` (Hetzner/DigitalOcean cloud-init using the step 9 compose
file with Caddy for HTTPS, `render.yaml`), `docs/deploy.md`,
`web/components/PartnerCta.tsx`, `web/app/(app)/partner/`,
`web/tests/partner.test.ts`; additive change to the app layout and
`web/lib/copy.ts`.
- Templates put data in the EU by default (Hetzner Falkenstein/Nuremberg, DO
  Frankfurt, Render Frankfurt) and `docs/deploy.md` has a short "AI Act / data
  in the EU" note. They set `AIADAPTIV_AUTH_MODE=oidc` and `AIADAPTIV_PUBLIC_URL`.
- Call to action: an unobtrusive banner for admins ("Need SharePoint, Entra
  ID group sync or AI Act reports?") and a "Become a design partner" page,
  both linking to a configurable URL (`NEXT_PUBLIC_PARTNER_URL`, default the
  aiAdaptiv Calendly). Dismissible, remembered in local storage. No tracking,
  no telemetry (opt-in anonymous install stats are a later, separate
  decision under GDPR).
**Done when:** templates and docs are written and consistent with the step 9
compose file and env vars (checked by reading); `render.yaml` parses; the CTA
shows only for admins and respects dismissal (unit test); web checks pass.

## Status log

- 2026-12-05 — repo created, plan written.
- 2026-12-05 — owner: write code only; do not run Ollama or the stack locally.
- 2026-12-05 — step 1 merged; steps 2–5 started in parallel.
- 2026-12-05 — steps 2–5 reviewed and merged; main: 143 passed, 30 skipped (no Postgres), ruff clean. Step 6 started.
- 2026-12-05 — step 6 reviewed and merged; step 7 started.
- 2026-12-05 — steps 7 and 8 reviewed and merged; main: 205 passed, 46 skipped (no Postgres), ruff clean. MVP code complete; the owner's manual check (README "First manual check") is next.
- 2026-12-05 — owner: keep Python as the backend; add a Next.js + TypeScript web app (v1) and a Tauri desktop app. Built in parallel and merged:
  - `api-for-web`: JSON API for the frontend (`/api/auth/providers`, `/api/me`, `/api/levels`, `/api/models`), 401 JSON on `/api/*`, safe `next` after sign-in, `docs/api.md`.
  - `public-url`: `AIADAPTIV_PUBLIC_URL` sets the OIDC callback base behind the web proxy.
  - `web-app`: Next.js 16 UI in `web/` (sign-in, Ask, Documents, Log), proxying to the backend on one origin; Dockerfile and `web` compose service on :3000.
  - `desktop`: Tauri v2 thin client in `desktop/` (server URL setup, navigation allow-list, no IPC for the remote origin).
  - Checks: backend 334 passed, 56 skipped (no Postgres), ruff clean; web typecheck, lint, 63 tests, build pass; desktop 32 TS + 14 Rust tests, cargo check pass. Nothing has been run as a full stack yet.
- 2026-12-06 — owner approved self-serve onboarding: steps 9–13 planned (Phase 2). Not started; the owner's first manual run and eval numbers come before any release.
