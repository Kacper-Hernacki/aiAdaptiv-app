/**
 * Validation and normalisation of the team server URL typed on the setup
 * screen. The Rust side repeats the same checks (src-tauri/src/server_url.rs)
 * and is the authority; this copy only gives instant feedback in the form.
 */

/** Hosts that may use plain http (a server on the same machine). */
export const LOCAL_HTTP_HOSTS: readonly string[] = ["localhost", "127.0.0.1"];

export type NormaliseResult =
  | { ok: true; url: string }
  | { ok: false; error: NormaliseError };

export type NormaliseError =
  | "empty"
  | "invalid"
  | "scheme"
  | "insecure"
  | "credentials";

export const ERROR_MESSAGES: Record<NormaliseError, string> = {
  empty: "Enter your team server address.",
  invalid: "That does not look like a web address.",
  scheme: "Only http:// and https:// addresses are supported.",
  insecure:
    "Use https://. Plain http:// is allowed only for localhost and 127.0.0.1.",
  credentials: "Remove the user name or password from the address.",
};

/**
 * Turn user input into a canonical server URL.
 *
 * - trims whitespace; adds `https://` when no scheme is given
 *   (`http://` for a bare `localhost` / `127.0.0.1`)
 * - lowercases scheme and host, drops default ports, query and fragment
 * - keeps a path prefix (for servers behind a reverse proxy) without the
 *   trailing slash
 * - requires https, except for http://localhost and http://127.0.0.1
 */
export function normaliseServerUrl(input: string): NormaliseResult {
  const raw = input.trim();
  if (raw === "") return { ok: false, error: "empty" };
  if (/\s/.test(raw)) return { ok: false, error: "invalid" };

  const hasScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(raw);
  if (!hasScheme && /^[a-z][a-z0-9+.-]*:(?!\d)/i.test(raw)) {
    // "mailto:x", "javascript:x" — a scheme without "//", not host:port.
    return { ok: false, error: "scheme" };
  }

  let candidate = raw;
  if (!hasScheme) {
    const host = raw.split(/[/:?#]/, 1)[0]!.toLowerCase();
    candidate = (LOCAL_HTTP_HOSTS.includes(host) ? "http://" : "https://") + raw;
  }

  let url: URL;
  try {
    url = new URL(candidate);
  } catch {
    return { ok: false, error: "invalid" };
  }

  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return { ok: false, error: "scheme" };
  }
  if (url.hostname === "") return { ok: false, error: "invalid" };
  if (url.username !== "" || url.password !== "") {
    return { ok: false, error: "credentials" };
  }
  if (url.protocol === "http:" && !LOCAL_HTTP_HOSTS.includes(url.hostname)) {
    return { ok: false, error: "insecure" };
  }

  // URL already lowercases scheme/host and drops default ports.
  const path = url.pathname.replace(/\/+$/, "");
  return { ok: true, url: `${url.protocol}//${url.host}${path}` };
}
