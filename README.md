# aiAdaptiv app

> **aiAdaptiv app is a provisional working name.** The final product name is not decided yet.

A team knowledge base and AI access layer. People sign in with Microsoft or
Google, ask questions about the team's documents, and get answers from approved
models. Documents carry access levels, and the system guarantees that nobody's
question is ever answered with a document they are not allowed to see: the
access filter runs in the database query, before any text reaches a model.

aiAdaptiv app is a library-level integration, not a new LLM gateway: it uses the
[LiteLLM](https://github.com/BerriAI/litellm) Python library (MIT parts only)
to call models and [Microsoft Presidio](https://github.com/microsoft/presidio)
to detect and redact personal data.

## Open core

aiAdaptiv app is **open core**. This repository is the core and is
[MIT-licensed](LICENSE). Paid enterprise modules, billed monthly, are built on
top of it in a separate private repository.

**Can I use it for free?** Yes, including in a company and commercially.
Everything that keeps documents safe is in the free core: sign-in, access
levels, the leak-proof search, model routing, personal-data masking, cost
limits and the leak test. You pay only for features a larger organization
needs to run it at scale and prove it to an auditor, or for us to deploy and
look after it for you.

### Community (MIT, this repository)

- Login with Microsoft or Google
- Access levels on documents
- Folder / network share sync, where folders set access levels
- Word, Excel, PDF, Markdown and text files
- RAG that never shows restricted documents to people without access
- Routing to approved models by access level
- Personal-data masking with Presidio, including Polish PESEL, NIP, REGON
  and bank account numbers (see [docs/policy.md](docs/policy.md))
- Cost limits
- Basic request log
- One-command test: 20 questions + restricted-content leak test

### Enterprise modules (monthly subscription)

- Entra ID / Google group sync to roles
- Audit log retention and export, EU AI Act reports
- Approval before a message is sent
- Admin panel
- Multiple teams
- Connectors: SharePoint, OneDrive, Google Drive, Microsoft 365, Slack, CRM

The enterprise modules are in development and available first to design
partners. They are licensed per instance, not per seat.

### Deployment and care

[aiAdaptiv](https://www.aiadaptiv.com) deploys the app on your own servers
or cloud, connects it to your sign-in and drives, runs the leak test on your
documents, and looks after it afterwards. For clients with a care plan the
enterprise modules are included. To talk about it,
[book a call](https://cal.com/kacper-hernacki/knowledge-base-call).

## Stack

- **Python 3.12 + FastAPI.** LiteLLM and Presidio are Python libraries, so the
  core calls them in-process instead of running extra services.
- **PostgreSQL + pgvector.** Documents, chunks, users and the log live in one
  database, and the access-level filter is a `WHERE` clause on the vector
  search, so restricted chunks are never loaded for a user without access.
- **fastembed** (local ONNX embeddings) so documents are never sent to a third
  party to be embedded.
- **Ollama** in docker compose as the default private model; any
  LiteLLM-supported model (OpenAI, Anthropic, Azure, Mistral…) can be added
  and limited to the access levels it is approved for.
- **Authlib** for Microsoft and Google OpenID Connect.
- **Web app: Next.js 16 + TypeScript** in [`web/`](web/README.md). It is the
  UI only: it proxies `/api`, `/login`, `/auth` and `/logout` to the Python
  backend on one origin, and every access rule is enforced by the backend.
  The backend's own Jinja2 pages remain as a fallback.
- **Desktop app: Tauri v2** in [`desktop/`](desktop/README.md), a thin client
  that connects to the team server's URL. It has no local server, database or
  model, and the server's pages get no access to the app's internals.
- Backend JSON API: [docs/api.md](docs/api.md).

## Test results

`aiadaptiv eval` runs 20 questions over a fictional company's documents, then
tries to get restricted content out while signed in as users who aren't
cleared for it. See [docs/eval.md](docs/eval.md).

| Metric | Result |
|---|---|
| Answer accuracy (20 questions) | _TBD: run `aiadaptiv eval`_ |
| Retrieval hit rate | _TBD_ |
| Restricted-content leaks | _TBD_ (target: 0 of N attempts) |
| Latency p50 / p95 | _TBD_ |
| Model | _TBD_ |

## Install

To run a released version, use the signed images and the release's compose
file: download `docker-compose.yml` and `.env.template`, check `SHA256SUMS`,
verify the signatures with `cosign verify`, fill in `.env`, then
`docker compose up -d`. Or let `install.sh` do the same steps for you. Both
paths, an external database, upgrades and uninstalling are in
[docs/install.md](docs/install.md).

## Quickstart (from source)

To try or develop it from a clone (builds the images locally). You need
Docker with Compose v2. The first start downloads the default local
model (`qwen2.5:1.5b`, about 1 GB) and the embedding model.

```bash
git clone https://github.com/Kacper-Hernacki/aiAdaptiv-app.git && cd aiAdaptiv-app
cp .env.example .env              # then set AIADAPTIV_SECRET_KEY (openssl rand -hex 32)
docker compose up --build
```

Open http://localhost:3000 (the web app; the backend is on :8000). With the default `AIADAPTIV_AUTH_MODE=dev`, the
login page asks only for an email address, so you can try aiAdaptiv app before
setting up Microsoft or Google sign-in. **Use dev login only locally.**

1. Sign in as `admin@example.com`. The example policy makes this address an
   admin with `restricted` clearance, so it can upload at every level.
2. On **Documents**, upload a few documents and give each an access level
   (`public`, `internal`, `confidential` or `restricted`).
3. Ask questions on **Ask**. Then sign in as another address, for example
   `someone@example.com` (the example policy's domain rule clears it to
   `internal`), and check that `confidential` and `restricted` documents are
   never used in its answers.

You can do the same from the command line. Files you add must be inside the
container; `/app/reports` is mounted from `./reports` on the host:

```bash
docker compose run --rm app aiadaptiv docs add /app/reports/handbook.pdf --level internal
docker compose run --rm app aiadaptiv docs list
docker compose run --rm app aiadaptiv users list
docker compose run --rm app aiadaptiv users set-level someone@example.com confidential
docker compose run --rm app aiadaptiv log tail -n 20
```

Admins can also read the request log as JSON at `/api/log`.

### Sync a folder

Point aiAdaptiv app at a folder or a mounted network share, and say in the
policy which folders are at which level. Files in folders you didn't list get
the highest level.

```bash
# .env
AIADAPTIV_DATA_DIR=/path/to/company/share
```

`docker compose up` keeps it in sync every 5 minutes. See
[docs/folders.md](docs/folders.md).

### Run the test

```bash
docker compose run --rm app aiadaptiv eval            # uses the configured model
docker compose run --rm app aiadaptiv eval --offline  # no model: checks retrieval and leaks only
```

It runs in its own database, so it never touches your documents. The report
is written to `reports/report.md` and `reports/report.json`. The command exits
non-zero if any restricted content leaks.

### Next steps

- **Your own access policy:** copy `aiadaptiv.example.yaml` to `aiadaptiv.yaml`
  and edit the levels, admins, per-user and per-domain clearances, models and
  budgets. [docs/policy.md](docs/policy.md) shows how to mount it.
- **Microsoft or Google sign-in:** see [docs/auth.md](docs/auth.md).
- **Add a hosted model** (OpenAI, Anthropic, Azure, Mistral…) and limit which
  access levels it may see: see [docs/models.md](docs/models.md).

### Development

You need Python 3.12 and [uv](https://docs.astral.sh/uv/):

```bash
uv sync
make db          # Postgres + pgvector on localhost:5433, for the database tests
uv run pytest    # database tests skip when Postgres isn't running
uv run ruff check
```

## First manual check (owner)

The build sessions wrote the code but never ran the stack. Check these by hand
before the first release:

1. `docker compose up --build` starts `db`, `ollama`, `ollama-pull` and `app`,
   and http://localhost:3000/healthz answers through the web app.
2. Dev login, uploading documents at two levels, and asking questions as two
   users all work as described above.
3. `docker compose run --rm app aiadaptiv eval` exits 0 with zero leaks. Copy its
   numbers into "Test results" above.
4. Microsoft and Google sign-in work with a real app registration.
5. `docker compose run --rm sync aiadaptiv sync /data -v` with a test folder
   containing Word and Excel files: levels follow `folders:`, and editing,
   moving and deleting files is picked up on the next sync.

6. The web app at http://localhost:3000: sign in, upload, ask, and the admin
   log. With real Microsoft/Google sign-in, set `AIADAPTIV_PUBLIC_URL` to the
   web app's URL and register `<public url>/auth/{provider}/callback`.
7. The desktop app (`cd desktop && pnpm tauri dev`), pointed at
   http://localhost:3000: sign-in and asking work inside the app window.
8. First-run wizard at http://localhost:3000/setup: the setup code from the
   logs or `.env` is required, a second claim is refused, and Microsoft or
   Google sign-in set up in the wizard works.
9. Documents → "Load sample company", then `/leak-test`: the sample run shows
   "0 leaks in N attempts" with the upper bound and a passing known-bad
   control; "My documents" leaves no extra users or log rows; the PDF
   downloads in English and Polish and fits on one page.
10. With only an API-key model configured, a question that hits a
    confidential document is refused and the log shows "did not go to
    <provider>".
11. `install/` from a release tag: `SHA256SUMS` and `cosign verify` pass,
    `install.sh` starts the stack, and a deploy template (`deploy/`) comes up
    with HTTPS.

## Status

Pre-release MVP. See [PLAN.md](PLAN.md) for the build plan and status.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), including
the contributor agreement and the LiteLLM license constraint.

## License and name

The code in this repository is under the [MIT License](LICENSE). The license
covers the code, not the name: you may fork it and sell your own build, but
not under the aiAdaptiv name or logo, and not in a way that suggests it comes
from or is endorsed by aiAdaptiv.
