# Sign-in: Microsoft and Google

aiAdaptiv app has two login modes, set by `AIADAPTIV_AUTH_MODE` in `.env`:

- `dev` (default): a form that asks only for an email address. Use it only on
  your own machine and for the eval. Anyone who can reach the page can sign in
  as anyone.
- `oidc`: sign-in only through Microsoft and/or Google. The login page shows a
  button for each provider that has a client id and secret configured.

## First-run setup and the sign-in step of the wizard

On a new installation, open `/setup` and enter the one-time setup code (the
value of `AIADAPTIV_SETUP_TOKEN`, or the code the app logged at startup) and
your email. You become the first admin; signing in first does not make anyone
admin. The wizard's sign-in step stores a Microsoft Entra ID or Google client
id and secret in the database (the secret encrypted with a key derived from
`AIADAPTIV_SECRET_KEY`) and shows the redirect URI to register, built from
`AIADAPTIV_PUBLIC_URL`. "Test sign-in" runs a real sign-in with it. A client
saved in the app wins over the one in `.env`; the settings page (`/settings`)
changes it later.

After setup, `auth_mode` becomes `oidc`. The dev form stays only when
`AIADAPTIV_AUTH_MODE=dev` and `AIADAPTIV_PUBLIC_URL` is a localhost origin, so
a server that kept `dev` in `.env` stops offering it once set up. See
[api.md](api.md#first-run-setup).

## Clearance and admin rights

Your clearance comes from the policy file (see [policy.md](policy.md)), not
from the identity provider. Every sign-in checks the email against `users:`,
then `domains:`, then `default_clearance`. Admin rights follow `admins:` on
every login. Domains and admins saved in the app (wizard or `/settings`) are
layered over the file: saved domains replace the file's `domains:`, and admins
are the union of the file's `admins:` and the first admin from setup.

## Redirect URIs

The callback URL is `<your base URL>/auth/<provider>/callback`:

| Provider | Local | Production |
|---|---|---|
| Microsoft | `http://localhost:8000/auth/microsoft/callback` | `https://kb.example.com/auth/microsoft/callback` |
| Google | `http://localhost:8000/auth/google/callback` | `https://kb.example.com/auth/google/callback` |

Set `AIADAPTIV_PUBLIC_URL` in `.env` to the address users open in the browser
(for example `https://kb.example.com`: http or https, no path). The callback
URL is then `<AIADAPTIV_PUBLIC_URL>/auth/<provider>/callback`, whatever host
name the request arrived under. You need this when a proxy, such as the web
frontend, reaches the backend under an internal name like `app:8000`. uvicorn's
`--proxy-headers` does not apply `X-Forwarded-Host`, so the request alone
would give the wrong URL.

Without `AIADAPTIV_PUBLIC_URL`, aiAdaptiv app builds the callback URL from the
incoming request. Behind a TLS proxy, make sure the app sees `https`: uvicorn
trusts `X-Forwarded-Proto` only from the addresses in `FORWARDED_ALLOW_IPS`,
so set that variable (for example to your proxy's address) in `.env`. Either
way, set `AIADAPTIV_COOKIE_SECURE=true` when serving over HTTPS.

## Microsoft Entra ID

1. In the Azure portal, open **Microsoft Entra ID → App registrations → New
   registration**.
2. **Supported account types:** pick "Accounts in this organizational directory
   only" for a single company.
3. **Redirect URI:** platform **Web**, value from the table above.
4. After creating it, copy the **Application (client) ID** and the **Directory
   (tenant) ID**.
5. **Certificates & secrets → New client secret**, and copy the value.
6. Recommended: **Token configuration → Add optional claim → ID → `xms_edov`**.
   aiAdaptiv app refuses sign-ins where Microsoft says the email domain isn't verified.

In `.env`:

```bash
AIADAPTIV_AUTH_MODE=oidc
AIADAPTIV_MICROSOFT_CLIENT_ID=<application id>
AIADAPTIV_MICROSOFT_CLIENT_SECRET=<secret value>
AIADAPTIV_MICROSOFT_TENANT=<directory (tenant) id>
```

**Set the tenant id in production.** The default, `common`, lets accounts from
any Microsoft tenant sign in. Entra ID doesn't guarantee that the `email` claim
is verified, so another tenant could present one of your users' addresses and
get their clearance.

## Google

1. In Google Cloud Console, open **APIs & Services → OAuth consent screen**.
   Configure it as **Internal** for a Google Workspace organization, or as
   External with test users.
2. **Credentials → Create credentials → OAuth client ID**, type **Web
   application**.
3. **Authorized redirect URIs:** the value from the table above.
4. Copy the client id and secret.

In `.env`:

```bash
AIADAPTIV_AUTH_MODE=oidc
AIADAPTIV_GOOGLE_CLIENT_ID=<client id>
AIADAPTIV_GOOGLE_CLIENT_SECRET=<client secret>
```

aiAdaptiv app refuses Google sign-ins whose email isn't verified.

After editing `.env`, restart the app with `docker compose up -d app`.
