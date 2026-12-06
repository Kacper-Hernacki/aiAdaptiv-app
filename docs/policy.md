# Access policy (`aiadaptiv.yaml`)

The policy file decides who can read what, which models may see which
documents, and how much may be spent. Start from the example:

```bash
cp aiadaptiv.example.yaml aiadaptiv.yaml
```

## Using your own file with docker compose

The image includes `aiadaptiv.example.yaml`, and that's what the app uses by
default. To use your own file, add it to the `app` service in
`docker-compose.yml`:

```yaml
  app:
    volumes:
      - ./aiadaptiv.yaml:/app/aiadaptiv.yaml:ro
```

and in `.env`:

```bash
AIADAPTIV_POLICY_FILE_IN_CONTAINER=/app/aiadaptiv.yaml
```

When you run aiAdaptiv app outside Docker, it reads the file named by
`AIADAPTIV_POLICY_FILE` (default `aiadaptiv.yaml` in the current directory). If
that file doesn't exist, aiAdaptiv app starts with built-in defaults and no admins.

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

`aiadaptiv users set-level <email> <level>` changes a user's stored clearance.
The policy is applied again at the next sign-in, so keep `users:` in step with
it for permanent changes.

## Admins

```yaml
admins: [admin@example.com]
```

Admins can upload and delete documents, and read the request log
(`/api/log`, `aiadaptiv log tail`). They can only upload at or below their own
clearance, so give admins a matching entry in `users:`.

## Models, budgets, redaction

- `models:` — see [models.md](models.md).
- `budgets:` — `per_user_monthly_usd` and `global_monthly_usd`. A question is
  refused once the limit for the current month is reached. The cost of each
  request is stored in the log.
- `redaction:` — Presidio removes the listed `entities` from the prompt before
  it reaches a model marked `external: true` (when `enabled_for_external`), and
  optionally before local models (`enabled_for_internal`).

### Polish identifiers

Besides Presidio's built-in entities (`PERSON`, `EMAIL_ADDRESS`,
`PHONE_NUMBER`, `IBAN_CODE`, `CREDIT_CARD`, …), `redaction.entities` can list
Polish identifiers. Each is a pattern with a checksum, so a number that only
looks like one (a phone or order number) is left alone, and no Polish language
model is needed:

| Entity     | Matches                                                              |
| ---------- | -------------------------------------------------------------------- |
| `PL_PESEL` | 11-digit PESEL with a valid check digit and a real, past birth date   |
| `PL_NIP`   | 10-digit NIP, plain or with dashes/spaces (`123-456-32-18`), optional `PL` |
| `PL_IBAN`  | `PL` + 26 digits, or the bare 26-digit account number, spaces allowed (mod-97) |
| `PL_REGON` | 9- or 14-digit REGON, only right after the word "REGON"               |

Presidio's `IBAN_CODE` also catches `PL…` IBANs. When both are listed they are
merged into one placeholder and counted once; `PL_IBAN` adds the account
numbers written without `PL`.

A checksum still lets roughly one random number in ten through (one in 97 for
account numbers), so an occasional order number may be redacted; that errs on
the safe side.

Polish personal names are not covered: `PERSON` comes from the English spaCy
model, which misses many Polish names. Detecting them needs a Polish NER model
and is out of scope for now.
