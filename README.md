# kbguard

> **kbguard is a provisional working name.** The final product name is not decided yet.

A team knowledge base and AI access layer. People sign in with Microsoft or
Google, ask questions about the team's documents, and get answers from approved
models. Documents carry access levels, and the system guarantees that nobody's
question is ever answered with a document they are not allowed to see: the
access filter runs in the database query, before any text reaches a model.

kbguard is a library-level integration, not a new LLM gateway: it uses the
[LiteLLM](https://github.com/BerriAI/litellm) Python library (MIT parts only)
to call models and [Microsoft Presidio](https://github.com/microsoft/presidio)
to detect and redact personal data.

## Open core

kbguard is **open core**. This repository is the core and is
[MIT-licensed](LICENSE). Paid enterprise modules, billed monthly, are built on
top of it and are not in this repository.

| Core (MIT, this repo) | Enterprise modules (monthly subscription) |
|---|---|
| Login with Microsoft or Google | Entra ID / Google group sync to roles |
| Access levels on documents | Audit log retention and export, EU AI Act reports |
| RAG that never shows restricted documents to people without access | Approval before a message is sent |
| Routing to approved models by access level | Admin panel |
| Cost limits | Connectors: CRM, Slack, Microsoft 365 |
| Basic request log | Multiple teams |
| One-command test: 20 questions + restricted-content leak test | |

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
- Server-rendered pages (Jinja2), no JavaScript build step.

## Status

Pre-release MVP. See [PLAN.md](PLAN.md) for the build plan and status.
Quickstart instructions arrive with step 8.

## License constraint for contributors

Never copy or import code from LiteLLM's `enterprise/` directory or the
`litellm-enterprise` package. They are under a separate, paid license. Use only
the MIT-licensed `litellm` library.
