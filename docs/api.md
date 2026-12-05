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
`google`, `dev`, `cli`). Clearance and admin rights come from the policy file
and are refreshed at every sign-in. Errors: 401.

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
requests, newest first:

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
    "latency_ms": 1350
  }
]
```

The question is stored with personal data redacted by Presidio. If redaction
could not run, the log holds a placeholder instead of the question. Document
text is never logged. `status` is `ok`, `budget_exceeded`, `no_model` or
`error`. Errors: 401, 403 (`"admin only"`), 422 (`limit` out of range).

## Other

- `GET /healthz` → `{"status": "ok"}` (no sign-in; liveness only).
- The backend's own HTML pages (`/ask`, `/documents`) still work. They are not
  part of this API.
