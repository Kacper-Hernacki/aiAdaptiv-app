# Install

aiAdaptiv app ships as two container images and a compose file:

- `ghcr.io/kacper-hernacki/aiadaptiv-app`: the backend (FastAPI).
- `ghcr.io/kacper-hernacki/aiadaptiv-web`: the web UI (Next.js), which
  proxies the backend so the browser sees one origin.

Both are built for `linux/amd64` and `linux/arm64`, signed keyless with
[cosign](https://docs.sigstore.dev/) from GitHub Actions, and carry an SBOM
and SLSA provenance. Every release on
[GitHub](https://github.com/Kacper-Hernacki/aiAdaptiv-app/releases) has
`docker-compose.yml`, `.env.template`, `install.sh`, `SHA256SUMS` and
`SHA256SUMS.cosign.bundle`. `:edge` images are built from `main` and are not
for production.

You need Docker with Compose v2.24 or newer (`docker compose version`). No
`sudo` is needed if your user can run `docker`.

The examples use version `0.1.0`; replace it with the release you install.

## Primary path: download, verify, start

For IT teams who want to see every step.

### 1. Download

```bash
VERSION=0.1.0
BASE=https://github.com/Kacper-Hernacki/aiAdaptiv-app/releases/download/v$VERSION
mkdir aiadaptiv && cd aiadaptiv
curl -fsSLO "$BASE/docker-compose.yml"
curl -fsSLO "$BASE/.env.template"
curl -fsSLO "$BASE/SHA256SUMS"
curl -fsSLO "$BASE/SHA256SUMS.cosign.bundle"
```

### 2. Check the checksums

```bash
sha256sum -c --ignore-missing SHA256SUMS      # Linux
shasum -a 256 -c --ignore-missing SHA256SUMS  # macOS
```

Both files must say `OK`.

### 3. Verify the signatures

Install [cosign](https://docs.sigstore.dev/cosign/system_config/installation/).
The checksum file was signed by the release workflow of this repository:

```bash
cosign verify-blob SHA256SUMS \
  --bundle SHA256SUMS.cosign.bundle \
  --certificate-identity "https://github.com/Kacper-Hernacki/aiAdaptiv-app/.github/workflows/images.yml@refs/tags/v$VERSION" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

And so were the images:

```bash
for image in aiadaptiv-app aiadaptiv-web; do
  cosign verify "ghcr.io/kacper-hernacki/$image:$VERSION" \
    --certificate-identity "https://github.com/Kacper-Hernacki/aiAdaptiv-app/.github/workflows/images.yml@refs/tags/v$VERSION" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com
done
```

`cosign verify` prints the verified signature payload, which includes the
image digest. To pin the exact images, you can use those digests in
`docker-compose.yml` (`image: ghcr.io/...@sha256:...`).

The SBOM and provenance are attached to the image index:

```bash
docker buildx imagetools inspect "ghcr.io/kacper-hernacki/aiadaptiv-app:$VERSION" --format '{{ json .SBOM }}'
docker buildx imagetools inspect "ghcr.io/kacper-hernacki/aiadaptiv-app:$VERSION" --format '{{ json .Provenance }}'
```

### 4. Fill in `.env`

```bash
cp .env.template .env && chmod 600 .env
mkdir -p config reports data
```

Set at least these (the template explains every variable):

```bash
AIADAPTIV_SECRET_KEY=$(openssl rand -hex 32)
AIADAPTIV_SETUP_TOKEN=$(openssl rand -hex 16)
POSTGRES_PASSWORD=$(openssl rand -hex 24)
```

- `COMPOSE_PROFILES`: `db,private` for the bundled database and a private
  local model (Ollama, about 1 GB on first start); `db` alone if you use a
  hosted model with an API key. Add `sync` for [folder sync](folders.md).
- `AIADAPTIV_SETUP_TOKEN` is the one-time setup code: whoever enters it in
  the first-run wizard becomes the first admin. Keep it private until setup
  is done.
- `AIADAPTIV_AUTH_MODE=dev` (email-only login, no password) is for a trial on
  `localhost` only. For any other address set `oidc` and configure
  [Microsoft or Google sign-in](auth.md), and set `AIADAPTIV_PUBLIC_URL` to
  the address users open.
- The web UI listens on `127.0.0.1:3000`. To serve it to your network, put a
  TLS reverse proxy in front of it (then set `AIADAPTIV_COOKIE_SECURE=true`),
  or set `AIADAPTIV_BIND=0.0.0.0`.
- Hosted model: put the provider key in `.env` (e.g. `OPENAI_API_KEY=...`)
  and a policy that lists the model in `config/aiadaptiv.yaml`, with
  `AIADAPTIV_POLICY_FILE_IN_CONTAINER=/app/config/aiadaptiv.yaml`. See
  [models.md](models.md) and [policy.md](policy.md).

### 5. Start

```bash
docker compose up -d
docker compose logs -f app
```

Open `AIADAPTIV_PUBLIC_URL` (by default http://localhost:3000) and enter
the setup code.

## Convenience path: `install.sh`

`install.sh` does the steps above and prints each command as it runs it.

```bash
VERSION=0.1.0
curl -fsSLO "https://github.com/Kacper-Hernacki/aiAdaptiv-app/releases/download/v$VERSION/install.sh"
curl -fsSLO "https://github.com/Kacper-Hernacki/aiAdaptiv-app/releases/download/v$VERSION/SHA256SUMS"
sha256sum -c --ignore-missing SHA256SUMS   # or: shasum -a 256 -c --ignore-missing SHA256SUMS
sh install.sh --print   # read what it would do; nothing is run
sh install.sh
```

It:

1. checks that Docker and Compose v2 are installed and usable without `sudo`;
2. downloads `docker-compose.yml`, `.env.template` and `SHA256SUMS` for its
   pinned version into `./aiadaptiv` and stops if a checksum does not match;
3. creates `.env` with a new secret key, setup code and database password,
   and asks whether to use a private local model or a hosted model with an
   API key (this sets `COMPOSE_PROFILES`). **An existing `.env` is never
   changed;**
4. runs `docker compose up -d` and prints the URL and the setup code.

Options: `--yes` (no questions; private model), `--print` (print the
commands, run nothing), `--private` / `--api-key`, `--dir DIR`,
`--version X.Y.Z`. It is POSIX `sh` and safe to run again.

## External database

Use your own Postgres (14 or newer) instead of the bundled one:

1. Install [pgvector](https://github.com/pgvector/pgvector) on that server
   and enable it in the database: `CREATE EXTENSION IF NOT EXISTS vector;`
   (the app tries to create it at start, which needs the right privilege).
2. In `.env`, remove `db` from `COMPOSE_PROFILES` and set
   `AIADAPTIV_DATABASE_URL=postgresql+psycopg://user:password@host:5432/aiadaptiv`
   (URL-encode special characters in the password).
3. `docker compose up -d`. The app creates its tables on start.

## Upgrade

Read the release notes first. Then, in the install directory:

```bash
docker compose exec db pg_dump -U aiadaptiv aiadaptiv > backup-$(date +%F).sql   # bundled DB
```

Download the new release's `docker-compose.yml` and `SHA256SUMS`, check and
verify them as in steps 2 and 3, and start the new version:

```bash
docker compose pull
docker compose up -d
```

With `install.sh`, run the new release's script: it replaces
`docker-compose.yml` (keeping a `.bak` of a changed one) and keeps your
`.env`. Compare your `.env` with the new `.env.template` for new variables.

To pin or roll back without a new compose file, set `AIADAPTIV_VERSION=X.Y.Z`
in `.env` and run `docker compose up -d`.

## Uninstall

```bash
docker compose down        # stops and removes the containers; keeps the data
docker compose down -v     # also deletes the data volumes: database, models, Ollama
```

`down -v` permanently deletes every document, user and log entry in the
bundled database. Take a `pg_dump` first if you may need them. Then delete
the install directory (it holds `.env` with your secrets) and, if you like,
the images: `docker image rm ghcr.io/kacper-hernacki/aiadaptiv-app:$VERSION
ghcr.io/kacper-hernacki/aiadaptiv-web:$VERSION`.
