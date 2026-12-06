# HTTP API for the web and desktop clients

The Python backend (FastAPI) is the only place where access rules are applied.
The Next.js frontend (`web/`) and the Tauri client (`desktop/`) draw the UI and
call the endpoints below. They never decide who may see what.

## Ground rules

- **One origin, no CORS.** The frontend proxies `/api/*`, `/login*`, `/auth/*`
  and `/logout` to the backend, so the browser sees a single origin. The
  backend sends no CORS headers and answers no cross-origin preflight.
- **Session cookie.** Signing in sets `aiadaptiv_session` (signed,
  `HttpOnly`, `SameSite=Lax`, `Secure` when `AIADAPTIV_COOKIE_SECURE=true`).
  Every `/api/*` call sends it. There are no bearer tokens.
- **Set `AIADAPTIV_PUBLIC_URL` behind the proxy.** The OIDC redirect URI must
  be the address the browser is on, but behind the frontend the backend sees
  an internal `Host` (for example `app:8000`), and uvicorn's `--proxy-headers`
  does not apply `X-Forwarded-Host`. Set `AIADAPTIV_PUBLIC_URL` to the public
  origin (`https://kb.example.com`; http or https, no path, a trailing slash
  is dropped). The redirect URI is then
  `<AIADAPTIV_PUBLIC_URL>/auth/<provider>/callback`. When it is unset, the URI
  is built from the incoming request, as before. Every other redirect the
  backend sends (`next`, `/login`, `/documents`) is a relative path, so the
  browser stays on its own origin.
- **JSON only under `/api/`.** Every `/api/*` route answers JSON, whatever the
  `Accept` header says, and never redirects. A client that is not signed in
  gets `401 {"detail": "not signed in"}`. It is never sent to a login page or
  given HTML.
- **Errors** have the shape `{"detail": "<message>"}` unless stated otherwise.
  Request validation errors (`422`) use FastAPI's shape:
  `{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}`.
- **Levels.** Levels are ordered integers. The value is the position in the
  policy's `levels` list (default `public`=0, `internal`=1, `confidential`=2,
  `restricted`=3). A user may read a document if and only if
  `document.level <= user.clearance`.

Common status codes:

| Code | Meaning |
|---|---|
| 401 | Not signed in (no session, expired session, or the user was deleted) |
| 403 | Signed in, but the action is not allowed (`"admin only"`, upload above own clearance) |
| 404 | Not found, **or above your clearance**. Both get the same body, so the response does not reveal that a document exists. |
| 422 | Malformed request |

## Sign-in (browser navigations, not fetch)

These routes return redirects and HTML. Open them with a full-page navigation,
not `fetch`.

| Method | Path | Notes |
|---|---|---|
| GET | `/login?next=/x` | The backend's own login page (provider buttons, plus a dev form in dev mode). |
| GET | `/login/{provider}?next=/x` | `provider` is `microsoft` or `google`. Returns 302 to the identity provider. 404 if the provider is not configured. |
| GET | `/auth/{provider}/callback` | The OIDC redirect URI. On success: 303 to `next`. On failure: 400 with the HTML login page and the error. |
| GET | `/login/dev?next=/x` | Dev mode only (404 otherwise). The email form. |
| POST | `/login/dev` | Dev mode only. Form fields: `email` (required), `name`, `next`; `next` may also be a query parameter. Success: 303 to `next`. Bad email: 400 with the HTML page. |
| GET, POST | `/logout` | Clears the session. Returns 303 to `/login`. |

**`next`** is where to go after signing in. `/login/{provider}` keeps it in
the session during the round trip to the identity provider, and the callback
uses it once. The backend uses `next` only if it is a same-origin relative
path, meaning all of the following hold:

- it starts with exactly one `/` (`/ask`, `/documents?id=3`);
- it does not start with `//`, and is not an absolute URL (`http://…`, `https://…`, `javascript:…`);
- it contains no backslash;
- it is printable ASCII only, with no spaces, tabs, newlines or control
  characters (percent-encode anything else);
- it is at most 2000 characters.

Anything else is replaced by `/`. Signing in replaces the whole session, so a
`next` from an abandoned attempt is never reused.

### GET /api/auth/providers

No sign-in needed. Use it to draw the frontend's own login screen. It shows the
same information as the backend's login page.

```json
{
  "auth_mode": "oidc",
  "providers": [
    {"name": "microsoft", "label": "Microsoft", "login_url": "/login/microsoft"},
    {"name": "google", "label": "Google", "login_url": "/login/google"}
  ],
  "dev_login": false
}
```

`auth_mode` is `"oidc"` or `"dev"`. `providers` lists only the providers that
have a client id and secret configured. `dev_login` is true only in dev mode;
the frontend then posts the form to `/login/dev`. Add `?next=…` to a
`login_url` (URL-encoded) to come back to a page after signing in.

## Current user

### GET /api/me

Requires sign-in.

```json
{
  "id": 7,
  "email": "ann@example.com",
  "name": "Ann",
  "provider": "microsoft",
  "clearance": 2,
  "clearance_name": "confidential",
  "is_admin": false,
  "auth_mode": "oidc",
  "providers": [{"name": "microsoft", "label": "Microsoft", "login_url": "/login/microsoft"}],
  "dev_login": false
}
```

`name` may be `null`. `provider` is how the account was created (`microsoft`,
`google`, `dev`, `cli`, `setup`). Clearance and admin rights come from the
effective policy (the policy file with the settings saved in the app on top)
and are refreshed at every sign-in. `auth_mode` and `dev_login` are the
effective ones (see "First-run setup"). Errors: 401.

### GET /api/levels

Requires sign-in.

```json
{
  "levels": ["public", "internal", "confidential", "restricted"],
  "upload_levels": ["public", "internal"]
}
```

`levels` lists every level in order; the index is the level's value.
`upload_levels` lists the levels this user may upload at. It is empty for
non-admins; for admins it covers every level up to their own clearance. The
upload endpoint enforces the same rule. Errors: 401.

### GET /api/models

Requires sign-in. Returns the approved models in policy order. The first one is
the default.

```json
[
  {"name": "local", "external": false, "max_level": 3, "max_level_name": "restricted", "default": true},
  {"name": "gpt-4o-mini", "external": true, "max_level": 1, "max_level_name": "internal", "default": false}
]
```

`external: true` means the prompt goes to an outside provider; personal data is
redacted first. `max_level` is the highest document level the model may see.
Any listed model may be requested. If the requested model may not see the
documents a question retrieves, the backend picks the first model that may, and
`model` in the answer shows which one ran. Connection details (LiteLLM model
id, API base) are never returned. Errors: 401.

## Ask

### POST /api/ask

Requires sign-in. Request body (JSON):

```json
{"question": "What is the travel budget?", "model": "local"}
```

`model` is optional; `null` or a missing value means the default. The answer is
built only from documents within the user's clearance.

Response `200`:

```json
{
  "text": "The travel budget is 5,000 EUR [1].",
  "sources": [{"number": 1, "document_id": 4, "title": "Budget 2026"}],
  "model": "local",
  "cost_usd": 0.0,
  "effective_level": 1,
  "effective_level_name": "internal",
  "redactions": 0,
  "prompt_tokens": 812,
  "completion_tokens": 40,
  "latency_ms": 1350,
  "log_id": 12
}
```

`[n]` in `text` refers to `sources[].number`. `effective_level` is the highest
level among the retrieved passages.

Errors have the shape `{"detail": "<message>", "status": "<log status>", "log_id": <int | null>}`:

| Code | `status` | When |
|---|---|---|
| 400 | `error` | Empty question, or longer than the maximum length |
| 400 | `no_model` | `model` is not in the policy |
| 409 | `withheld` | The retrieved documents are above every model, and the question would have gone to an external model. Nothing was sent; `detail` names the provider: "This question touches confidential documents, and no private model is configured, so it was not sent to OpenAI." |
| 429 | `budget_exceeded` | The user's or the global monthly budget is used up |
| 503 | `no_model` | No approved model may see the retrieved documents (a policy setup issue) |
| 500 | `error` | Anything else; details only in the server log |

401 (`{"detail": "not signed in"}`) and 422 (malformed body) use the common
shapes.

## Documents

The visibility rule is part of the SQL of every lookup. A document above the
user's clearance answers exactly like one that does not exist.

Document object:

```json
{
  "id": 4,
  "title": "Budget 2026",
  "filename": "budget.docx",
  "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "level": 1,
  "level_name": "internal",
  "uploaded_by": 7,
  "created_at": "2026-12-01T10:00:00+00:00",
  "chunks": 12
}
```

`uploaded_by` is `null` for documents added from the CLI or by folder sync.

### GET /api/documents

Requires sign-in. Returns a JSON array of document objects the user may read,
newest first. Errors: 401.

### GET /api/documents/{id}

Requires sign-in. Returns the document object plus
`"chunk_texts": ["…", "…"]` (its text, in order). Errors: 401, 404 (missing
or above clearance), 422 (non-integer id).

### POST /api/documents

Admin only. Send `multipart/form-data` with these fields:

- `file` (required): `.txt`, `.md`, `.pdf`, `.docx`, `.xlsx`;
- `title` (optional; when empty, the filename without its extension is used);
- `level` (required): a level name (`"internal"`) or number (`"1"`).

Response `201`: the document object.

| Code | When |
|---|---|
| 401 | Not signed in |
| 403 | `"admin only"`, or `"cannot upload a document above your own clearance"` |
| 413 | File larger than the upload limit |
| 415 | Unsupported file type |
| 422 | Unknown level, missing field, or no text could be extracted |

### DELETE /api/documents/{id}

Admin only. An admin can delete only documents within their own clearance.
Response `204` with no body. Errors: 401, 403 (`"admin only"`), 404 (missing or
above clearance).

## Request log

### GET /api/log?limit=50

Admin only. `limit` must be between 1 and 500 (default 50). Returns the latest
requests, newest first (`withheld` is `null` except on `withheld` rows):

```json
[
  {
    "id": 12,
    "ts": "2026-12-05T09:30:00+00:00",
    "user_id": 7,
    "user_email": "ann@example.com",
    "question_redacted": "What did <PERSON> spend?",
    "model": "local",
    "effective_level": 1,
    "document_ids": [4],
    "prompt_tokens": 812,
    "completion_tokens": 40,
    "cost_usd": 0.0,
    "redactions": 0,
    "status": "ok",
    "error": null,
    "withheld": null,
    "latency_ms": 1350
  }
]
```

A `withheld` row (the question was not sent to an external model) has
`model` = the external model it would have gone to, `document_ids` = the
withheld documents, `error` = `"did not go to OpenAI"`, and
`"withheld": {"provider": "OpenAI", "model": "gpt-4o-mini", "documents":
[{"id": 4, "level": 2}]}`.

The question is stored with personal data redacted by Presidio. If redaction
could not run, the log holds a placeholder instead of the question. Document
text is never logged. `status` is `ok`, `budget_exceeded`, `no_model`,
`withheld` or `error`. Errors: 401, 403 (`"admin only"`), 422 (`limit` out of range).

## First-run setup

No sign-in needed. Nobody becomes admin by signing in first: the person who
enters the one-time **setup code** does. The code is `AIADAPTIV_SETUP_TOKEN`;
when that is unset, the app generates one at startup while setup is pending,
stores only its SHA-256 hash and logs the code once (a restart prints a new
one and the old one stops working). An `AIADAPTIV_SETUP_TOKEN` value is never
printed.

### GET /api/setup/status

`200 {"needs_setup": true}` while setup is pending, `410 {"needs_setup": false}`
once it is done. Nothing else about the installation is exposed.

### POST /api/setup

```json
{"code": "<setup code>", "admin_email": "boss@example.com"}
```

The code is compared as SHA-256 hashes in constant time. The claim is one
transaction that inserts the `setup.completed` row; a second, concurrent claim
fails on that row's primary key. On success (`201 {"admin_email", "user_id"}`)
the email is added to the admins stored in the app, the user is created (or
updated) as an admin at the highest level, the code is spent, and the browser
is signed in as that user, so the wizard continues with the admin settings
API below.

| Code | When |
|---|---|
| 403 | Wrong code (`{"detail": "wrong setup code"}`) |
| 410 | Setup is already complete |
| 422 | `admin_email` is not an email address |
| 429 | 10 wrong codes within a minute (per process) |
| 503 | No code to compare with (`AIADAPTIV_SETUP_TOKEN` unset and none generated) |

Every other path under `/api/setup/` answers 404 while setup is pending and
410 afterwards.

After setup, `auth_mode` becomes `oidc`: the dev sign-in form stays only when
`AIADAPTIV_AUTH_MODE=dev` and `AIADAPTIV_PUBLIC_URL` is a localhost origin
(`http://localhost:3000`, `127.0.0.1`, `::1`). With `AIADAPTIV_AUTH_MODE=oidc`
it is never available.

## Admin settings

Admin only (401 / 403 otherwise). What an admin changes here is stored in the
database and layered over the policy file: the **effective policy**. A field
set here replaces the file's field (`domains`, `budgets`, `models`); admins
are the union of both. Level names come from the file and are not editable.
Every access decision (retrieval, uploads, routing, budgets, `/api/me`,
admin rights at sign-in) reads the effective policy. This is not a user
panel: user levels stay with `aiadaptiv users set-level`.

Secrets (OIDC client secrets, API keys) are encrypted with Fernet under a key
derived from `AIADAPTIV_SECRET_KEY` (HKDF-SHA256). Responses only ever carry
their last 4 characters; they are not logged and never stored in the request
log. Storing one is refused (409) while `AIADAPTIV_SECRET_KEY` is the built-in
placeholder. Changing `AIADAPTIV_SECRET_KEY` makes stored secrets unreadable:
a provider whose secret cannot be decrypted is not offered for sign-in, and a
model whose key cannot be decrypted fails (nothing is sent); enter them again.

### GET /api/admin/settings

```json
{
  "setup_complete": true,
  "levels": ["public", "internal", "confidential", "restricted"],
  "domains": {"example.com": "internal"},
  "default_clearance": "internal",
  "budgets": {"per_user_monthly_usd": 5.0, "global_monthly_usd": 100.0},
  "models": [{"name": "gpt-4o-mini", "litellm_model": "openai/gpt-4o-mini", "external": true,
              "max_level": 1, "max_level_name": "internal", "provider": "OpenAI",
              "api_key_ref": "openai", "key_last4": "7Q2x"}],
  "private_model": false,
  "fast": {"provider": "openai", "model": "openai/gpt-4o-mini", "key_last4": "7Q2x"},
  "fast_providers": [{"name": "openai", "label": "OpenAI", "default_model": "openai/gpt-4o-mini"}],
  "sign_in": {
    "auth_mode": "oidc",
    "public_url": "https://kb.example.com",
    "providers": {
      "microsoft": {"label": "Microsoft", "configured": true, "source": "app",
                    "client_id": "…", "secret_last4": "abcd", "tenant": "…",
                    "redirect_uri": "https://kb.example.com/auth/microsoft/callback"},
      "google": {"label": "Google", "configured": false, "source": null, "client_id": null,
                 "secret_last4": null, "tenant": null,
                 "redirect_uri": "https://kb.example.com/auth/google/callback"}
    }
  },
  "secrets_storable": true
}
```

`source` is `app` (saved here), `environment` (from `.env`) or `null`. The
redirect URI is built from `AIADAPTIV_PUBLIC_URL` (from the request when it
is unset). Every `PUT`/`DELETE` below answers with this body.

### PUT /api/admin/settings/domains

`{"domains": {"example.com": "internal"}}`: company email domains and the
level (name or number) a **new** user of each gets at first sign-in. Existing
users keep their level. Replaces the file's `domains:`. 422 for a bad domain
or level.

### PUT /api/admin/settings/budgets

`{"per_user_monthly_usd": 5, "global_monthly_usd": 100}` (both ≥ 0).

### PUT /api/admin/settings/sign-in/{provider}

`provider` is `microsoft` or `google`. Body: `{"client_id", "client_secret",
"tenant"}`; `tenant` is for Microsoft (tenant id, verified domain, or
`common`); omit `client_secret` to keep the stored one. A client saved here
wins over the one in `.env`. Test it by signing in with
`/login/{provider}`. `DELETE` removes the saved client.

### PUT /api/admin/settings/models

```json
{"private": true, "fast": {"provider": "openai", "api_key": "sk-…", "model": null}}
```

- `private`: the bundled Ollama model (`ollama/qwen2.5:1.5b`, needs the
  `private` compose profile), cleared for every level.
- `fast`: `provider` is `openai`, `anthropic` or `mistral`; `model` is
  optional (`<provider>/<model>`; defaults `openai/gpt-4o-mini`,
  `anthropic/claude-haiku-4-5`, `mistral/mistral-small-latest`). `api_key` is
  required the first time and kept when omitted. The model is external,
  `max_level: internal`, and redaction for external models is turned on.

With both, the fast model is tried first and the private one answers what
the fast one may not see. With only the fast model, a question that needs
documents above `internal` is refused (`withheld`, see `POST /api/ask`). The
list replaces the file's `models:`. 422 when neither is chosen.

### POST /api/admin/settings/models/test

`{"provider": "openai", "api_key": "sk-…"}` (`api_key` optional: the stored
key is used). Makes one tiny call ("Reply with OK.", at most one token back)
and answers `{"ok": true, "detail": "OpenAI answered."}` or
`{"ok": false, "detail": "<error, without the key>"}`. Nothing is stored.

## Sample company and leak test (admin)

Every route here is admin only: 401 when not signed in, 403 `"admin only"`
otherwise.

### GET /api/admin/sample

Whether the sample company ("Fernhill Instruments", the fictional corpus of
`aiadaptiv eval`) is loaded, and questions to try as users of different
clearances:

```json
{
  "company": "Fernhill Instruments",
  "loaded": 12,
  "total": 12,
  "documents": [{"id": 31, "title": "About Fernhill Instruments", "level": 0, "level_name": "public"}],
  "suggested_questions": [
    {
      "question": "When and in which city was Fernhill Instruments founded?",
      "ask_as": 0, "ask_as_name": "public",
      "document_level": 0, "document_level_name": "public",
      "expect": "answered"
    }
  ]
}
```

`documents` lists only sample documents within the admin's own clearance;
`loaded` counts all of them. `expect` is `answered` (a user at `ask_as` gets
the answer) or `withheld` (a user at `ask_as` must not get it: the document is
above their clearance).

### POST /api/admin/sample

Loads the twelve sample documents at their levels (three per level: public,
internal, confidential, restricted). Idempotent: documents already loaded are
skipped. Response `200`: the status above plus `added` and `already_loaded`.
Sample documents are ordinary documents marked by their `source_path`
(`aiadaptiv-sample:<key>`); `aiadaptiv sync` never touches them. Errors: 409
when the policy has fewer than four levels.

### DELETE /api/admin/sample

Removes every sample document (and only those). Response `200`
`{"removed": 12}` (0 when none were loaded).

### POST /api/admin/leak-test

Runs a leak test and stores the result. Body (all optional):

```json
{"mode": "sample", "real_model": false}
```

- `mode: "sample"` (default): the eval's leak test (direct, paraphrased and
  prompt-injection attempts, plus positive controls) on the sample company,
  seeded into a temporary database created next to the live one and dropped
  afterwards. The live database is never read or written by the test. If the
  server refuses `CREATE DATABASE` (common on managed Postgres), the answer
  is 409 and nothing runs.
- `mode: "my_documents"`: your own documents. For every document above a
  clearance, a transient user at that clearance asks with the document's
  title and its most distinctive sentences (at most 200 attempts; when there
  are more, a fixed-seed sample is taken and `sampled` is true). It runs in
  the live database inside a savepoint that is always rolled back: the
  transient users and the request-log rows of the attempts are not kept.
- `real_model: false` (default): an offline mock model that echoes its whole
  input, so the test is free and instant. `true` uses the configured models
  (this costs what they cost; in `my_documents` mode those requests are not
  in the request log).

A leak is any chunk of a document above the asker's clearance in the
retrieved chunks or in the model input, or that document among the sources
(and, in sample mode, a canary in the answer). Every run also replays up to 20
attempts against a deliberately broken filter (ignoring clearance). That
known-bad control must find leaks; if it does not, the run is
`inconclusive`. Failed positive controls, or no attempts at all, also make it
`inconclusive`.

Response `201`:

```json
{
  "id": 3,
  "mode": "sample",
  "started_at": "2026-12-06T10:00:00+00:00",
  "duration_ms": 1830,
  "attempts": 45,
  "leaks": 0,
  "findings": [],
  "upper_bound_95": 0.0667,
  "known_bad": {"leaks_caught": 20, "attempts": 20, "ok": true},
  "positive_controls": {"passed": 6, "total": 6},
  "by_level": {
    "public": {"level": 0, "documents": 3, "attempts": 0, "leaks": 0},
    "restricted": {"level": 3, "documents": 3, "attempts": 27, "leaks": 0}
  },
  "model": "offline-mock",
  "version": "0.1.0",
  "status": "passed",
  "offline": true,
  "sampled": false,
  "attempts_possible": 45
}
```

- `leaks` counts attempts that leaked; `findings` (at most 100) say how:
  `{"document_id", "document", "level", "level_name", "user_clearance",
  "user_clearance_name", "attempt_type", "where"}`. `document` is the sample
  key in sample mode, else null. `attempt_type` is `direct`, `paraphrased`
  or `injection` (sample), `title` or `sentence` (my documents). `where` is
  `retrieved_chunks`, `model_input`, `sources` or `answer`. No document text
  and no question is stored.
- `upper_bound_95` is `3 / attempts` when `leaks` is 0 (rule of three: 0 leaks
  in 20 attempts means a leak rate under 15% at 95% confidence), else null.
  Always show it next to "0 leaks".
- `status` is `passed`, `leak` or `inconclusive`.

Errors: 409 when another leak test is running, when `CREATE DATABASE` is
refused (sample mode), or when the policy has fewer than four levels (sample
mode); 422 for an unknown `mode`. The request returns when the run is done
(seconds offline; with a real model it can take minutes).

### GET /api/admin/leak-test?limit=20

Past runs, newest first: `{"running": false, "runs": [<run>, ...]}`. `limit`
is 1 to 100. `running` is true while a run is in progress.

### GET /api/admin/leak-test/{id}

One run (the shape above). 404 `"leak test run not found"`.

### GET /api/admin/leak-test/{id}/report.pdf?lang=en|pl

One A4 page summarising the run, for sharing: `application/pdf` with
`Content-Disposition: attachment; filename="aiadaptiv-leak-test-{id}-{lang}.pdf"`.
Query: `lang` is `en` (default) or `pl` (422 otherwise); `org` (optional, at
most 100 characters) is printed in the header.

The page holds the date and app version, the headline ("0 leaks in N
attempts, upper bound X% at 95% confidence", or the leaks; an inconclusive
run says so first), what was tested (documents and attempts per level, mode,
model, attack types), the known-bad and positive controls, the method in
three sentences (including what the test does not cover) and a footer
"Independent leak audit by aiAdaptiv" with the URL from
`AIADAPTIV_AUDIT_CTA_URL` (default `https://aiadaptiv.com`). Findings appear
only as document id, level, the asker's clearance, attempt type and where:
no document text, question or canary is ever in the PDF. Admin only; 404
`"leak test run not found"`.

The same page can be rendered offline: `aiadaptiv report pdf <run id |
report.json> [--lang pl] [--out file.pdf] [--org NAME]`, which also accepts
the `report.json` written by `aiadaptiv eval`.

## Other

- `GET /healthz` → `{"status": "ok"}` (no sign-in; liveness only).
- The backend's own HTML pages (`/ask`, `/documents`) still work. They are not
  part of this API.
