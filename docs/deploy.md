# Deploy to a server

Templates for running aiAdaptiv app on a cloud server with HTTPS. They use
the release files from [install.md](install.md) (`docker-compose.yml`,
`.env.template`, `SHA256SUMS`) and the same variable names, so everything in
install.md about upgrades, backups and the external database still applies.

| Template | Where | Default region |
|---|---|---|
| `deploy/hetzner/cloud-init.yaml` | Hetzner Cloud server | `fsn1` (Falkenstein) or `nbg1` (Nuremberg), Germany |
| `deploy/digitalocean/cloud-init.yaml` | DigitalOcean Droplet | `fra1` (Frankfurt), Germany |
| `deploy/render/render.yaml` | Render Blueprint | `frankfurt`, Germany |
| `deploy/caddy/` | any server: Caddy for HTTPS | n/a |

All templates set `AIADAPTIV_AUTH_MODE=oidc` (Microsoft or Google sign-in;
the email-only dev login is never exposed) and `AIADAPTIV_PUBLIC_URL` to the
`https://` address users open.

## Hetzner Cloud or DigitalOcean (cloud-init)

The two files are the same apart from their header comments. On the first
boot of an Ubuntu 24.04 server they:

1. install Docker Engine and the Compose v2 plugin from Docker's signed apt
   repository, and allow only SSH, 80 and 443 in `ufw`;
2. download `docker-compose.yml`, `.env.template` and `SHA256SUMS` for the
   pinned release and stop if a checksum does not match (the same check as
   `install.sh`);
3. write `/opt/aiadaptiv/.env` (mode 600) from the template with a new
   `AIADAPTIV_SECRET_KEY`, `AIADAPTIV_SETUP_TOKEN` and `POSTGRES_PASSWORD`,
   and `AIADAPTIV_AUTH_MODE=oidc`,
   `AIADAPTIV_PUBLIC_URL=https://<your domain>`,
   `AIADAPTIV_COOKIE_SECURE=true`, `AIADAPTIV_BIND=127.0.0.1`,
   `AIADAPTIV_VERSION` and `COMPOSE_PROFILES`. An existing `.env` is never
   changed;
4. add Caddy (`docker-compose.caddy.yml` and `Caddyfile`, also in
   `deploy/caddy/`) through `COMPOSE_FILE` in `.env`, and run
   `docker compose up -d`.

Caddy is the only service listening on ports 80 and 443 and gets the TLS
certificate itself. The web UI stays bound to `127.0.0.1:3000`; Caddy reaches
it over the compose network.

### Steps

1. **Pick the domain**, e.g. `kb.example.com`.
2. **Edit the template.** In `/etc/aiadaptiv/deploy.env` inside the file set
   `AIADAPTIV_DOMAIN`, the release in `AIADAPTIV_VERSION`, and
   `COMPOSE_PROFILES` (`db,private` for a private local model, which needs
   about 8 GB of RAM; `db` for a hosted model with an API key). Do not put
   passwords or API keys in the template: user data can be read from inside
   the server.
3. **Create the server** in an EU location with the file as user data.
   - Hetzner: Cloud Console, *Add server*, location Falkenstein or Nuremberg,
     image Ubuntu 24.04, paste the file under *Cloud config*. Or
     `hcloud server create --name aiadaptiv --image ubuntu-24.04 --location fsn1 --type <type> --ssh-key <key> --user-data-from-file deploy/hetzner/cloud-init.yaml`.
   - DigitalOcean: *Create Droplet*, region Frankfurt, image Ubuntu 24.04,
     paste the file under *Advanced options, Add initialization scripts*. Or
     `doctl compute droplet create aiadaptiv --image ubuntu-24-04-x64 --region fra1 --size <size> --ssh-keys <key id> --user-data-file deploy/digitalocean/cloud-init.yaml`.
   - Size: 4 GB of RAM for a hosted model, 8 GB with the private model.
     Server type names change; pick a current one.
4. **Point DNS** (an `A`, and `AAAA` if you use IPv6) for the domain at the
   server's address. Caddy retries until the record resolves, then gets the
   certificate. If you use the provider's cloud firewall, allow 22, 80 and
   443 there too.
5. **Check progress** over SSH: `sudo tail -f /var/log/cloud-init-output.log`,
   then `cd /opt/aiadaptiv && sudo docker compose ps`. If the domain was left
   at `kb.example.com`, the bootstrap stops: edit
   `/etc/aiadaptiv/deploy.env` and run `sudo /usr/local/sbin/aiadaptiv-bootstrap`.
6. **Register the redirect URIs** and **enter the setup code** (below).

Hosted model: put the provider key in `/opt/aiadaptiv/.env` (e.g.
`OPENAI_API_KEY=...`) and a policy that lists the model, as in
[install.md](install.md), then `sudo docker compose up -d`.

Upgrade: as in [install.md](install.md), in `/opt/aiadaptiv`. To change the
domain later, set `AIADAPTIV_PUBLIC_URL` in `.env` and run
`sudo docker compose up -d`.

### Caddy on your own server

On a server you set up yourself (after [install.md](install.md)): copy
`deploy/caddy/Caddyfile` and `deploy/caddy/docker-compose.caddy.yml` next to
`docker-compose.yml`, set in `.env`:

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.caddy.yml
AIADAPTIV_PUBLIC_URL=https://kb.example.com
AIADAPTIV_COOKIE_SECURE=true
AIADAPTIV_AUTH_MODE=oidc
```

and run `docker compose up -d`.

## Render (Blueprint)

`deploy/render/render.yaml` creates, all in Frankfurt:

- `aiadaptiv-db`: Render Postgres 16, reachable only from your services;
- `aiadaptiv-app`: the backend from the released image, as a private service;
- `aiadaptiv-web`: the public web UI.

Steps:

1. Fork the repository and create a Blueprint from it (copy
   `deploy/render/render.yaml` to `render.yaml` at the root, or give the
   Blueprint that path).
2. When asked for `AIADAPTIV_PUBLIC_URL`, enter the address users will open:
   `https://aiadaptiv-web.onrender.com` (the name Render gives the web
   service; check it in the dashboard) or your custom domain.
3. After the first deploy, copy the internal address of `aiadaptiv-app`
   (*Connect*, *Internal*) and set `API_URL=http://<that address>` on
   `aiadaptiv-web`, then redeploy `aiadaptiv-web`.
4. Add a hosted model's API key (e.g. `OPENAI_API_KEY`) to `aiadaptiv-app`.
   Render has no private local model.
5. Register the redirect URIs and enter the setup code (below). The setup
   code is `AIADAPTIV_SETUP_TOKEN` in the *Environment* tab of
   `aiadaptiv-app`.

Limits and what has not been checked on Render yet:

- **The web UI is built from source**, not pulled as the released image:
  that image has its backend address (`http://app:8000`) fixed at build
  time, and a Render private service gets a generated host name. The backend
  uses the released image. This relies on Render passing `API_URL` to the
  Docker build as a build argument.
- **pgvector:** to our knowledge Render Postgres supports the `vector`
  extension (not verified for this template), and the app runs
  `CREATE EXTENSION IF NOT EXISTS vector` at start. If that fails with a permission error, run it once yourself in a
  `psql` session on the database.
- Render's `postgresql://` connection string is used as it is; the app
  switches it to the psycopg 3 driver.
- The embedding model is downloaded again after each deploy (no disk is
  attached). Add a Render disk at `/app/cache` to keep it.
- Plan names (`basic-256mb`, `standard`, `starter`) follow Render's current
  naming; adjust them in the file or the dashboard.

## Sign-in: register the redirect URIs

Sign-in uses OpenID Connect with Microsoft Entra ID or Google. In the
provider's app registration, add the redirect URI

```
<public url>/auth/{provider}/callback
```

that is, with `AIADAPTIV_PUBLIC_URL=https://kb.example.com`:

- Microsoft: `https://kb.example.com/auth/microsoft/callback`
- Google: `https://kb.example.com/auth/google/callback`

It must match exactly (`https`, no trailing slash). [auth.md](auth.md) walks
through both registrations. Put the client id and secret into the first-run
wizard, or into `.env` (`AIADAPTIV_MICROSOFT_CLIENT_ID`,
`AIADAPTIV_MICROSOFT_CLIENT_SECRET`, `AIADAPTIV_MICROSOFT_TENANT`,
`AIADAPTIV_GOOGLE_CLIENT_ID`, `AIADAPTIV_GOOGLE_CLIENT_SECRET`) and run
`docker compose up -d`.

## First run: the setup code

Nobody becomes admin just by signing in first. The setup code
(`AIADAPTIV_SETUP_TOKEN`) was generated on the server and is not in the
template:

```bash
sudo grep '^AIADAPTIV_SETUP_TOKEN=' /opt/aiadaptiv/.env
```

Open your `https://` address, enter the code in the first-run wizard, and you
become the first admin. Keep the code private until setup is done; it works
only once.

## Data in the EU (GDPR)

The templates default to data centres in Germany: Hetzner Falkenstein or
Nuremberg, DigitalOcean Frankfurt and Render Frankfurt. The database, the
documents, the embeddings and the request log stay on that server or in that
region. With the private model (`COMPOSE_PROFILES=db,private`) questions and
answers do not leave it either.

What still matters under the GDPR:

- **The hosting provider is your processor.** Sign its data processing
  agreement (Hetzner, DigitalOcean and Render each offer one) and list it in
  your records of processing. DigitalOcean and Render are US companies; even
  with an EU region, check their transfer terms (for example the EU-US Data
  Privacy Framework and standard contractual clauses) with your data
  protection officer.
- **A hosted model is a transfer.** With an API key (OpenAI, Anthropic,
  Mistral, ...) the question and the retrieved excerpts go to that provider,
  possibly outside the EU. The policy decides which models may read which
  access level, and redaction removes personal data it recognises before
  sending; neither replaces a data processing agreement with the model
  provider.
- **Sign-in** goes through Microsoft or Google, which process the sign-in
  data under your existing agreement with them.
- **Backups** you take (`pg_dump`) contain everything; keep them in the EU
  too if that is your policy.
- **No telemetry.** The app sends no usage data to aiAdaptiv. The
  design-partner banner shown to admins is a plain link and records nothing.

Choosing an EU region is a GDPR and contract decision: it keeps the data
where your agreements and your customers expect it.
