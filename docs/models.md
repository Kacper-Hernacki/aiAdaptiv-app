# Models

aiAdaptiv app calls models through the [LiteLLM](https://docs.litellm.ai/) Python
library, so any model LiteLLM supports can be used. Models are listed in the
policy file in order of preference:

```yaml
models:
  - name: local
    litellm_model: ollama/qwen2.5:1.5b
    api_base: http://ollama:11434
    external: false
    max_level: restricted
    input_cost_per_1k: 0
    output_cost_per_1k: 0
  - name: gpt-4o-mini
    litellm_model: openai/gpt-4o-mini
    external: true
    max_level: internal
```

- `litellm_model` — the LiteLLM model string (`openai/…`, `anthropic/…`,
  `azure/…`, `mistral/…`, `ollama/…`).
- `api_base` — optional. Set it for self-hosted models.
- `max_level` — the highest document level this model may see. For each
  question, aiAdaptiv app picks the first model in the list whose `max_level` covers
  every document used in the answer. If none qualifies, the question is
  refused rather than sent to a model that isn't approved for that data.
- `external: true` — the model runs outside your infrastructure. Personal data
  is redacted with Presidio before the call (see `redaction:` in
  [policy.md](policy.md)).
- `input_cost_per_1k` / `output_cost_per_1k` — optional prices in USD. Leave
  them out to use LiteLLM's price table. They feed the budgets and the log.

## No silent fallback

If the documents a question needs are above every model's `max_level` and
the list has an external model, nothing is sent. The answer is a refusal that
names the provider ("This question touches confidential documents, and no
private model is configured, so it was not sent to OpenAI."), and the
request log gets a `withheld` row with the provider and the withheld document
ids and levels. The log page shows it as "did not go to OpenAI". Add a
private model (or raise a model's `max_level`, if your policy allows it) to
answer such questions.

## Choosing models in the app

The first-run wizard (`/setup`) and the settings page (`/settings`) offer:

- **Private:** the bundled Ollama model (start compose with the `private`
  profile), cleared for every level.
- **Fast:** paste an OpenAI, Anthropic or Mistral key. The model is external,
  may see documents up to `internal`, and prompts to it are redacted. "Test
  key" makes one tiny call.

The models chosen there replace the policy file's `models:` list. Keys are
stored encrypted (Fernet, key derived from `AIADAPTIV_SECRET_KEY`); the app
shows only their last 4 characters, never logs them and never stores them in
the request log. Changing `AIADAPTIV_SECRET_KEY` makes them unreadable: enter
them again.

## API keys in the environment

Without a key saved in the app, LiteLLM reads provider keys from the
environment. Put them in `.env`:

```bash
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
```

Then restart the app with `docker compose up -d app`.

## Changing the default local model

The compose file pulls `qwen2.5:1.5b` because it is small enough for a laptop.
For better answers, use a larger model: change the `ollama-pull` entrypoint in
`docker-compose.yml` and `litellm_model` in your policy to the same name, for
example `qwen2.5:7b`.

## License note

aiAdaptiv app uses only the MIT-licensed `litellm` library. Never import from
LiteLLM's `enterprise/` directory or the `litellm-enterprise` package, which
are under a separate, paid license.
