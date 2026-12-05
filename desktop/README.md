# aiAdaptiv desktop (provisional name)

A thin desktop client for a team's aiAdaptiv server, built with
[Tauri v2](https://v2.tauri.app). It is a locked-down window onto the server's
web app: no local server, database or model. Sign-in, access levels, the log
and cost limits all stay on the team server.

- First run: a small bundled setup screen asks for the team server address
  (for example `https://ai.company.com`), checks `<server>/healthz` and saves it.
- Later runs: the window opens the server directly.
- **Change server…** in the app menu (macOS) / first menu (Windows) returns to
  the setup screen.

## Layout

```
desktop/
├── index.html, src/          setup screen (TypeScript + Vite, no framework)
│   ├── serverUrl.ts          URL normalisation for instant form feedback (+ tests)
│   └── main.ts               form → `connect_server` command
└── src-tauri/                Rust shell
    ├── src/lib.rs            window, menu, commands, store
    ├── src/server_url.rs     URL normalisation (authoritative copy, + tests)
    ├── src/nav.rs            navigation allow-list (+ tests)
    ├── src/health.rs         /healthz check (+ tests)
    ├── capabilities/setup.json
    ├── tauri.conf.json
    └── rust-toolchain.toml   pins Rust 1.92 (Tauri 2.13's minimum)
```

## Requirements

- Node 24 and pnpm 10
- Rust via rustup (the pinned toolchain installs itself on the first `cargo` run)
- macOS: Xcode command line tools. Windows: Microsoft C++ Build Tools and
  WebView2 (preinstalled on Windows 10/11). See
  <https://v2.tauri.app/start/prerequisites/>.

## Develop

Start the aiAdaptiv server locally (it should answer `http://localhost:8000/healthz`),
then:

```bash
cd desktop
pnpm install
pnpm tauri dev        # starts Vite on :1420 and the app window
```

On the setup screen enter `localhost:8000` (or `http://localhost:8000`).

Checks:

```bash
pnpm typecheck && pnpm test                    # TypeScript + Vitest
cd src-tauri && cargo check && cargo test      # Rust
```

## Build

```bash
pnpm tauri build                   # all targets for the current OS
pnpm tauri build --bundles dmg     # macOS disk image only
```

Bundle targets: `app` + `dmg` on macOS, `nsis` + `msi` on Windows. Build each
OS on that OS (or in CI). Output goes to `src-tauri/target/release/bundle/`.
Builds are unsigned for now (see Next steps).

## How it connects

1. The setup page normalises the address: trims it, adds `https://` when no
   scheme is given, lowercases the host, drops default ports, query, fragment
   and trailing slash, and keeps a path prefix (`https://company.com/kb`).
   Plain `http://` is accepted only for `localhost` and `127.0.0.1`.
2. Rust repeats the same validation (the webview is not trusted), then calls
   `GET <server>/healthz` itself, so the server needs no CORS headers for the
   app. It expects HTTP 200 with JSON `{"status":"ok"}` (extra fields are
   fine). Redirects are not followed; the timeout is 10 s.
3. The address is saved with the store plugin (`settings.json` in the app data
   directory, key `serverUrl`) and the window navigates to the server.
4. On the next start the saved address is validated again and loaded directly.

## Security model

- **No IPC for the server's pages.** The only capability
  (`capabilities/setup.json`) is `local: true` with no `remote` URLs, and the
  two app commands are declared in `build.rs`, so Tauri enforces the ACL on
  them. Pages from the server cannot call any command or plugin. The
  `connect_server` command also checks that the caller is the bundled page.
- **Navigation allow-list** (`src-tauri/src/nav.rs`). The main window may load
  only:
  - the bundled setup page;
  - the configured server origin (same scheme, host and port);
  - `https://login.microsoftonline.com` and `https://accounts.google.com`
    (sign-in redirects);
  - `about:blank` / `about:srcdoc`, and `blob:` URLs created by the server.

  Other `http(s)`, `mailto:` and `tel:` links open in the system browser/app
  via the opener plugin; anything else (`file:`, `data:`, `javascript:`,
  custom schemes) is blocked. `window.open` / `target="_blank"` never creates a
  new app window; web links go to the system browser.
- **Setup page CSP**: `default-src 'self'`, IPC only. No global `__TAURI__`
  object. The app stores only the server address; session cookies live in the
  system webview's storage for the server origin.
- The plugins' own JavaScript APIs are not granted to any page; the store and
  opener are used only from Rust.

## What the server and web app must honour

- `GET /healthz` → HTTP 200, `{"status":"ok"}`, without auth or redirects.
- The whole web app lives on one origin (scheme + host + port). Links to
  other origins open in the user's browser, not in the app.
- Sign-in uses full-page redirects (not pop-ups) to Microsoft or Google and
  back to the same origin. Other identity hosts (for example federated ADFS,
  `login.live.com`, Okta) would open in the browser and break the flow; add
  them to `SIGN_IN_HOSTS` in `nav.rs` if needed.
- Session cookies must work in an embedded webview: HTTPS + `Secure` in
  production, first-party (`SameSite=Lax` is fine).
- Downloads and file previews should use same-origin URLs or `blob:` URLs.
- Don't rely on `window.open` for in-app flows; it opens the system browser.

## Next steps

- **Code signing and notarisation**: Apple Developer ID + notarytool for
  macOS; an Authenticode certificate (or Azure Trusted Signing) for Windows.
- **Auto-update** with `tauri-plugin-updater` (signed update manifests).
- CI builds for macOS (universal) and Windows.
- An offline / unreachable-server screen with a retry button, instead of the
  webview's error page.
- Managed deployment: preset the server address via MDM / Group Policy or an
  installer argument.
- Real icon and final product name.
- Optional: a configurable list of extra identity-provider hosts.
