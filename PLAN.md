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

## Phase 2 — Leak audit first, then self-serve (steps 9–15)

Goal (owner decision, 2026-12-06, revised the same day after the market-fit
review): first, everything a paid **leak audit** (about €3–5k) needs, namely a
running stack, an honest test, and a one-page report a client can hand to
their board. Only after that, the free self-serve path for semi-technical
founders/CTOs (download → value in about 10 minutes). Paid modules (admin
panel, SharePoint/Drive connectors, group sync, audit retention) stay out of
the core.

**Step 0 (owner, first):** run the stack once and get the eval numbers
(README "First manual check"). Building agents follow the code-only rule, so
this step is the owner's.

**Gate:** steps 9–12 serve the audit. Steps 13–15 (distribution, wizard,
deploy) wait until the payment hypothesis has been checked: about 25 direct
asks over 2 weeks, offering the leak audit. Write down the result in the
status log. Do not start 13–15 before that unless the owner says so.

Dependencies: (9 ∥ 11) → 10 → 12 | gate | 13 ∥ 14 → 15.

The hard rules above still apply:
- Write code; do not run the stack.
- No model downloads.
- No `docker build`, `compose up` or `docker pull`.
- Push nothing.

Allowed checks:
- `uv run pytest`, `uv run ruff check`
- in `web/`: `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build`
- `shellcheck` and `actionlint`, if installed

Web steps that touch shared files (`web/lib/api.ts`, `web/lib/copy.ts`,
`web/app/(app)/layout.tsx`) keep the change additive and mention it in the
report. Put new code in new files where possible.

### Step 9 — Sample company and an honest in-app leak test  · status: done (26ca78c)
Owns:
- `src/aiadaptiv/leaktest.py`, `src/aiadaptiv/demo.py`, `src/aiadaptiv/routes/demo.py`
- `tests/test_leaktest.py`, `tests/test_demo.py`
- `web/app/(app)/leak-test/`, `web/lib/demo.ts`, `web/tests/demo.test.ts`
- a `LeakTestRun` table in `models.py`

Additive changes: `app.py` (router), `web/lib/copy.ts`, and the Documents page (sample card).

- **Sample company.**
  - `POST /api/admin/sample` (admin) loads the eval corpus
    (`aiadaptiv.eval.corpus`) as real documents marked as sample, at their
    levels. It is idempotent.
  - `DELETE /api/admin/sample` removes them.
  - Web: a "Load sample company" card on Documents when there are no
    documents yet, with suggested questions to try as different users.
- **Leak test, `POST /api/admin/leak-test` (admin), two modes:**
  - **Sample (default):** the eval leak test (direct, paraphrased and
    prompt-injection attempts plus positive controls) in the eval's
    `isolated_database`. If `CREATE DATABASE` is refused (managed Postgres),
    return 409 with a clear message, and never fall back to the live
    database.
  - **My documents:** for every document above each lower clearance, users
    below that level ask with the document's own distinctive sentences and
    its title. A leak is any chunk of that document in the retrieved chunks
    or in the model input. Detection is by document id, so no canaries are
    needed.
    - It runs in the live database inside a transaction that is always
      rolled back, with transient test users, so nothing persists (no users,
      no `RequestLog` rows).
    - It caps the number of attempts (e.g. 200) and reports when it sampled.
- **Offline by default:** retrieval and model input only, mock model. This
  mode is free and instant, so anyone can press the button.
  - The real-model mode is optional.
  - Admin-only either way. One run at a time (409 if busy).
- **Honest result:** every run stores a `LeakTestRun` row. The shape is the
  contract for step 10:

  ```
  {id, mode, started_at, duration_ms, attempts, leaks, findings[],
   upper_bound_95, known_bad: {leaks_caught, ok},
   positive_controls: {passed, total}, by_level, model, version}
  ```

  - `upper_bound_95 = 3 / attempts` when `leaks == 0` (rule of three: 0 of
    20 means under 15%). Show it next to "0 leaks".
  - **Known-bad control:** every run also replays a sample of the attempts
    against a deliberately broken filter (the approach of
    `test_eval_catches_a_broken_access_filter`, in-process, test users
    only). It must find leaks. If it finds none, the run is marked
    "inconclusive", not "passed".
- Web: the `/leak-test` page has:
  - a "Run leak test" button with a sample / my-documents switch;
  - the result "0 leaks in N attempts (upper bound X% at 95%)";
  - known-bad and positive-control badges;
  - any findings in red with their level;
  - a list of past runs.

**Done when tests prove:**
- the sample load/remove and the leak test are admin-only and idempotent;
- sample mode uses the isolated database (a stubbed runner proves the live
  session is untouched), and 409 is returned when busy or when
  `CREATE DATABASE` is refused;
- my-documents mode leaves no rows behind and detects a leak when retrieval
  is monkeypatched to ignore levels;
- the upper bound is computed correctly;
- a run whose known-bad control finds no leak is reported "inconclusive".

DB tests skip without Postgres; web checks pass.

### Step 10 — One-page PDF report of the leak test  · status: done (a60903c)
Depends on 9 (the `LeakTestRun` shape). Owns:
- `src/aiadaptiv/report_pdf.py`
- `tests/test_report_pdf.py`
- `GET /api/admin/leak-test/{id}/report.pdf` in `routes/demo.py`
- a "Download PDF" button on `/leak-test`
- `aiadaptiv report pdf <report.json|run id>` in `cli_eval.py`, so the owner
  can also render step 0's eval report

It needs one new dependency: `reportlab` (BSD), added minimally to
`pyproject.toml`.

- **One A4 page, in English and Polish (chosen by a parameter):**
  - **Header:** organisation name (optional), date and app version.
  - **Headline:** "0 leaks in N attempts, upper bound X% at 95% confidence",
    or the leaks.
  - **What was tested:** documents per level; mode (sample company or own
    documents, offline or real model); attack types.
  - **Controls:** known-bad caught yes/no, positive controls passed/total.
  - **Method, in three sentences:** the filter runs in the database query;
    what counts as a leak; what the test does not cover (for example
    permissions inside the source system).
  - **Footer:** "Independent leak audit by aiAdaptiv" with a configurable
    contact URL (`AIADAPTIV_AUDIT_CTA_URL`).
- No document text and no canary values in the PDF. Findings appear only as
  document id, level and attempt type.

**Done when tests prove:**
- rendering works from a fixture run and from an eval `report.json`;
- the PDF has one page;
- the headline, upper bound and control status appear in the extracted text
  (`pypdf`, already a dependency);
- no document text or canary string is in it;
- the endpoint is admin-only.

### Step 11 — Polish PII in Presidio  · status: done (6bbecb6)
Parallel with 9. Owns:
- `src/aiadaptiv/redact_pl.py`
- `tests/test_redact_pl.py`
- a minimal change to `redact.py` (register the recognisers in
  `_build_analyzer`)
- the new entity names in `aiadaptiv.example.yaml` and `docs/policy.md`

- Pattern recognisers with checksum validation:
  - `PL_PESEL` (11 digits, weights 1-3-7-9, date part plausible);
  - `PL_NIP` (10 digits with or without dashes, weights 6-5-7-2-3-4-5-6-7);
  - `PL_IBAN` (`PL` + 26 digits, spaces allowed, mod-97). Also confirm that
    the built-in `IBAN_CODE` catches Polish IBANs and that the two do not
    double-count.
  - Optionally `PL_REGON` (9/14 digits).
- Context words in Polish ("PESEL", "NIP", "numer konta", "rachunek").
- They work with the existing English spaCy pipeline: pattern recognisers do
  not need a Polish NLP model. Polish names are out of scope here; document
  that.

**Done when** tests run without any spaCy model and cover:
- valid and invalid checksums;
- formats with dashes and spaces;
- no false positives on ordinary 10/11-digit numbers (phone numbers, order
  numbers);
- placeholder output (`<PL_PESEL>` …) and counts;
- `aiadaptiv.example.yaml` lists the new entities.

### Step 12 — Polish web UI  · status: done (3a66f83)
After 9 and 10 are merged (it touches every page's copy). Owns:
- `web/lib/copy.ts` (adds `pl`)
- `web/lib/locale.ts`
- a language switch in the app layout
- `web/tests/copy.test.ts`

- `pl` has the same shape as `en` (`satisfies Copy`).
- Locale comes from a `lang` cookie, then `Accept-Language`, defaulting to
  `en`, and is chosen per request in server components.
- Every string on every page, including the leak-test page, comes from copy.
- The PDF language from step 10 follows the UI language.

**Done when:**
- a test checks that `pl` and `en` have identical keys and no empty strings;
- a test checks locale resolution;
- grep finds no hardcoded user-facing strings in `web/app`;
- web checks pass.

### Step 13 — Distribution: images, compose download, installer  · status: done (3d837a2)
Owns:
- `.github/workflows/images.yml`
- `install/docker-compose.yml`, `install/.env.template`, `install/install.sh`
- `docs/install.md`
- `tests/test_install_files.py`
- the install section of `README.md`

- **Images.**
  - On a `v*` tag, build `ghcr.io/kacper-hernacki/aiadaptiv-app` and
    `-web` (amd64 + arm64), plus `:edge` from `main`.
  - Sign them keyless with cosign (GitHub OIDC) and attach SBOM and
    provenance.
  - The release has the compose file, `.env.template`, `install.sh` and
    `SHA256SUMS`.
  - The web image keeps `API_URL=http://app:8000`, which is baked into the
    rewrites.
- **Primary path, for security-minded IT teams:** download
  `docker-compose.yml` and `.env.template`, check `SHA256SUMS`, verify the
  signatures (`cosign verify` command in the docs), fill in `.env`, then
  `docker compose up -d`.
- **Convenience path:** `install.sh` does the same steps and shows them as it
  goes.
  - It is POSIX sh, idempotent, uses no `sudo`, never overwrites `.env`, and
    verifies the checksums it downloads.
  - It also offers to print the commands without running them.
- **Compose.**
  - Images only (no `build:`).
  - Bundled Postgres with a named volume. `AIADAPTIV_DATABASE_URL` switches
    to an external database, which needs the `vector` extension.
  - Ollama and its model pull sit behind a `private` profile, so `app` does
    not wait on them.
  - `AIADAPTIV_AUTH_MODE=dev` only for localhost; the template says `oidc`
    otherwise.
- **Setup code:** `AIADAPTIV_SETUP_TOKEN` is generated into `.env` (by
  `install.sh`, or by the docs' `openssl rand` line). Step 14 uses it.

**Done when** `tests/test_install_files.py` proves:
- no `build:` keys;
- images are pinned to a version variable;
- `ollama` only appears in the `private` profile;
- `app` does not depend on `ollama-pull`;
- `install.sh` has `set -eu`, no `sudo`, no `.env` overwrite, and a checksum
  check.

Also: the workflow signs the images and publishes `SHA256SUMS`; shellcheck
and actionlint pass if installed (say if they were not); `docs/install.md`
covers both paths, verification, external database, upgrade and uninstall.

### Step 14 — First-run wizard: setup code, sign-in, model and API key  · status: done (d83e185)
(Former steps 11 and 12 merged: they own the same settings files.)

Owns:
- `src/aiadaptiv/settings_store.py`, `src/aiadaptiv/secrets.py`
- `src/aiadaptiv/routes/setup.py`, `src/aiadaptiv/routes/settings_admin.py`
- `tests/test_settings_store.py`, `tests/test_setup.py`, `tests/test_secrets.py`, `tests/test_settings_admin.py`
- `web/app/setup/`, `web/app/(app)/settings/`, `web/lib/setup.ts`, `web/tests/setup.test.ts`

Minimal changes:
- `models.py`: `AppSetting(key, value JSON, updated_at)`, and a `RequestLog`
  status value.
- `config.py` / `deps.py`: the effective policy.
- `users.py`: DB admins.
- `auth.py`: OIDC client from DB settings.
- `llm.py`: pass a stored key.
- `chat.py`: the refusal and its log entry.
- `app.py`.

- **Effective policy.** The YAML policy with DB settings on top (DB wins),
  read through one `effective_policy(session)` helper that every access
  decision uses: retrieval, upload levels, routing, `/api/me`, `is_admin`.
- **Setup code.**
  - Nobody becomes admin just by signing in first.
  - At startup, while setup is pending, the app logs the one-time setup code
    (`AIADAPTIV_SETUP_TOKEN`; if unset, it generates one, stores its hash,
    and logs it once).
  - `POST /api/setup` requires the code, compared in constant time. Setup is
    claimed in one transaction, so it cannot be claimed twice. After that,
    `/api/setup/*` returns 410.
  - The person who enters the code becomes the first admin.
- **Wizard steps:**
  1. Setup code and admin email.
  2. **Sign-in:** Microsoft Entra ID or Google OIDC client id and secret
     (stored encrypted), the redirect URI to register (from
     `AIADAPTIV_PUBLIC_URL`), and a "Test sign-in" step. After setup,
     `auth_mode` becomes `oidc`. Dev login stays only for localhost. Login
     is part of the free core.
  3. Company email domain(s) and their default level. Level names are shown,
     not edited.
  4. **Model:**
     - **"Private":** Ollama, needs the `private` profile.
     - **"Fast":** paste an OpenAI, Anthropic or Mistral key, with a
       "Test key" button.
- **API keys.**
  - Encrypted with Fernet (`cryptography`, already present through Authlib),
    using a key derived from `AIADAPTIV_SECRET_KEY`.
  - The API returns only the last 4 characters. Keys are never logged and
    never stored in `RequestLog`.
  - The external model defaults to `external: true`, `max_level: internal`,
    with redaction on.
- **No silent fallback.**
  - When a question retrieves documents above every configured external
    model's `max_level` and no private model is configured, the answer is a
    clear refusal: "This question touches confidential documents, and no
    private model is configured, so it was not sent to <provider>." Nothing
    is sent.
  - The request log gets a row with status `withheld` that names the
    provider and the withheld document ids and levels. The log page shows it
    as "did not go to <provider>".
- A settings page lets an admin change domains, budgets, sign-in and models
  later. This is the basic core, not the paid admin panel: no user
  management beyond the CLI.

**Done when tests cover:**
- policy layering (DB overrides YAML, YAML alone still works);
- setup refused without the code, with a wrong code, and once done;
- the claim race (two concurrent claims, one wins);
- the claimant becoming admin;
- the domain rule applied to the next new user;
- an OIDC callback using DB-stored client settings;
- encrypt/decrypt round trip, and a wrong secret failing closed;
- the key absent from every API response and log line;
- the `withheld` path: the mock model is never called, the refusal text,
  and the log row.

Ruff clean; web checks pass.

### Step 15 — Deployment templates and design-partner call to action  · status: done (6ae1a84)
After 13. Owns:
- `deploy/`: Hetzner/DigitalOcean cloud-init using the step 13 compose file
  and Caddy for HTTPS, and `render.yaml`
- `docs/deploy.md`
- `web/components/PartnerCta.tsx`, `web/app/(app)/partner/`, `web/tests/partner.test.ts`

Additive changes to the app layout and `web/lib/copy.ts` (en + pl).

- **Templates:**
  - EU regions by default: Hetzner Falkenstein/Nuremberg, DO Frankfurt,
    Render Frankfurt.
  - They set `AIADAPTIV_AUTH_MODE=oidc` and `AIADAPTIV_PUBLIC_URL`.
  - The docs section is titled **"Data in the EU (GDPR)"**. It must not say
    the EU AI Act requires EU hosting; it does not.
- **Call to action:**
  - An unobtrusive, dismissible banner for admins: "Need a leak audit,
    SharePoint, Entra ID group sync or audit reports?"
  - A "Become a design partner" page.
  - Both link to `NEXT_PUBLIC_PARTNER_URL` (default: the aiAdaptiv Calendly).
  - No tracking or telemetry. Opt-in anonymous install stats are a later,
    separate GDPR decision.

**Done when:**
- templates and docs match step 13's file and env names (checked by
  reading);
- `render.yaml` parses;
- the CTA shows only for admins and respects dismissal (unit test);
- the docs do not mention the AI Act as a data-residency requirement;
- web checks pass.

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
- 2026-12-06 — Phase 2 revised after the market-fit review: leak audit first (sample company, honest in-app leak test, one-page PDF report, Polish PII, Polish UI), then distribution/wizard/deploy behind a payment-hypothesis gate (~25 asks over 2 weeks). Former steps 11 and 12 merged into step 14.
- 2026-12-06 — owner: "implement everything" (gate for 13–15 lifted by the owner). Steps 9–15 built in parallel worktrees, reviewed and merged. Fixed in review: a false positive in my-documents leak detection (the typed question counted as model input); the leak test and sample endpoints now use the effective policy. DB tests run against a throwaway local Postgres 17 + pgvector (no app, Docker or models). Checks on main: backend 650 passed, 3 skipped (spaCy model not installed), ruff clean; web typecheck, lint, 136 tests, build pass. Nothing has been run as a full stack; the payment-hypothesis check (~25 audit asks) is still to do.
