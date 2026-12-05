# Access policy (`kbguard.yaml`)

The policy file decides who can read what, which models may see which
documents, and how much may be spent. Start from the example:

```bash
cp kbguard.example.yaml kbguard.yaml
```

## Using your own file with docker compose

The image includes `kbguard.example.yaml`, and that's what the app uses by
default. To use your own file, add it to the `app` service in
`docker-compose.yml`:

```yaml
  app:
    volumes:
      - ./kbguard.yaml:/app/kbguard.yaml:ro
```

and in `.env`:

```bash
KBGUARD_POLICY_FILE_IN_CONTAINER=/app/kbguard.yaml
```

When you run kbguard outside Docker, it reads the file named by
`KBGUARD_POLICY_FILE` (default `kbguard.yaml` in the current directory). If
that file doesn't exist, kbguard starts with built-in defaults and no admins.

## Levels and clearance

```yaml
levels: [public, internal, confidential, restricted]
```

Levels are ordered from lowest to highest. A user may read a document only if
the document's level is at or below the user's clearance. This filter is part
of the database query, so chunks above a user's clearance are never loaded,
retrieved or sent to a model.

A user's clearance is set at every sign-in, by the first match of:

1. `users:` — per email, for example `ceo@example.com: restricted`
2. `domains:` — per email domain, for example `example.com: internal`
3. `default_clearance:` for everyone else

`kbguard users set-level <email> <level>` changes a user's stored clearance.
The policy is applied again at the next sign-in, so keep `users:` in step with
it for permanent changes.

## Admins

```yaml
admins: [admin@example.com]
```

Admins can upload and delete documents, and read the request log
(`/api/log`, `kbguard log tail`). They can only upload at or below their own
clearance, so give admins a matching entry in `users:`.

## Models, budgets, redaction

- `models:` — see [models.md](models.md).
- `budgets:` — `per_user_monthly_usd` and `global_monthly_usd`. A question is
  refused once the limit for the current month is reached. The cost of each
  request is stored in the log.
- `redaction:` — Presidio removes the listed `entities` from the prompt before
  it reaches a model marked `external: true` (when `enabled_for_external`), and
  optionally before local models (`enabled_for_internal`).
