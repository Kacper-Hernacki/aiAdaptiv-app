# Contributing

Thanks for helping. Bug reports, fixes, docs and new tests are all welcome.
For a larger change, open an issue first so we can agree on the approach
before you write the code.

## Development

You need Python 3.12 and [uv](https://docs.astral.sh/uv/):

```bash
uv sync
make db          # Postgres + pgvector on localhost:5433, for the database tests
uv run pytest    # database tests skip when Postgres isn't running
uv run ruff check
```

The web app is in [`web/`](web/README.md) and the desktop app in
[`desktop/`](desktop/README.md); each has its own README.

A pull request should:

- keep `uv run pytest` and `uv run ruff check` passing,
- add a test for a fix or a new feature,
- never weaken the access filter: no question may be answered with a document
  the asking user is not cleared for. `aiadaptiv eval --offline` must still
  report zero leaks.

## LiteLLM license constraint

Never copy or import code from LiteLLM's `enterprise/` directory or the
`litellm-enterprise` package. They are under a separate, paid license. Use only
the MIT-licensed `litellm` library.

## Contributor agreement

aiAdaptiv app is open core: this repository is MIT-licensed, and aiAdaptiv
also sells enterprise modules built on top of it. So that a contribution can
be used in both, every contribution is made under this agreement:

1. You keep the copyright in your contribution.
2. You license it under the MIT License, like the rest of this repository.
3. You also grant aiAdaptiv a perpetual, worldwide, non-exclusive,
   royalty-free, irrevocable license to use, copy, modify, distribute,
   sublicense and relicense your contribution, including as part of
   commercial and closed-source products.
4. You confirm that the contribution is your own work, or that you have the
   right to submit it under these terms, and that it does not include code
   under a license that conflicts with them (for example LiteLLM's
   `enterprise/` code).
5. If your employer has rights to what you write, you confirm that it has
   allowed you to make the contribution.

You accept the agreement by signing off each commit:

```bash
git commit -s
```

This adds a `Signed-off-by: Your Name <you@example.com>` line, which states
that you agree to the terms above.
