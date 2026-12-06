# aiAdaptiv web UI

Next.js 16 (App Router) + TypeScript + Tailwind v4. A UI only: the Python
backend (see `../docs/api.md`) applies every access rule.

## Run

```bash
pnpm install
API_URL=http://localhost:8000 pnpm dev   # backend on :8000, UI on :3000
pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

`next.config.ts` proxies `/api/*`, `/login*`, `/auth/*`, `/logout` and
`/healthz` to `API_URL`, so the browser sees one origin and the backend session
cookie works unchanged. `API_URL` is read at build time (rewrites) and at run
time (server-side fetches). With Docker Compose the `web` service runs on
http://localhost:3000.

## Sign-in redirect URIs

Users reach the app through the web UI, so set `AIADAPTIV_PUBLIC_URL` on the
backend to the UI's URL (Compose default: `http://localhost:3000`). The
Microsoft and Google redirect URIs are then
`<public url>/auth/{provider}/callback`, for example
`http://localhost:3000/auth/microsoft/callback` or
`https://kb.example.com/auth/google/callback`. See `../docs/auth.md` for the
provider setup.

## Layout

- `lib/api.ts`: API types, errors and browser calls (change here when the
  contract changes). `lib/server-api.ts`: server-side calls with the cookie
  forwarded. `lib/next-param.ts`: the `next` redirect helper.
- `lib/copy.ts`: all user-facing copy, `en` and `pl` (same shape, checked by
  `tests/copy.test.ts`, which also fails on hardcoded strings in `app/` and
  `components/`). `lib/locale.ts`: the request's language (`lang` cookie, then
  `Accept-Language`, then English) and `getCopy()` for server components.
  Client components call `useCopy()` (`components/LocaleProvider.tsx`); only
  the locale string is passed from the server. The EN / PL switch
  (`components/LanguageSwitch.tsx`) sets the `lang` cookie and refreshes; the
  leak-test PDF follows the UI language.
- `app/`: `/signin`, `/` (ask), `/documents`, `/documents/[id]`, `/log`.
