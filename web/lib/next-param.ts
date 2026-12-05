/**
 * The `next` parameter: where to send the user after signing in.
 *
 * Only same-origin paths are accepted, using the same rules as the backend
 * (docs/api.md): one leading `/`, not `//`, no backslash, printable ASCII
 * without spaces, at most 2000 characters. Paths that would loop back to the
 * sign-in page are dropped too. Anything else falls back to `/`.
 */

export const DEFAULT_NEXT = "/";

const SIGNIN_PATH = "/signin";
const MAX_LENGTH = 2000;

export function safeNext(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value;
  if (typeof raw !== "string" || raw.length === 0 || raw.length > MAX_LENGTH) {
    return DEFAULT_NEXT;
  }
  // Must be a path on this origin: one leading slash, not `//`.
  if (!raw.startsWith("/") || raw.startsWith("//")) {
    return DEFAULT_NEXT;
  }
  // Printable ASCII, no space and no backslash. Browsers strip tabs/newlines
  // and treat `\` like `/`, so `/\t/evil.com` could become `//evil.com`.
  if (!/^[\x21-\x7e]+$/.test(raw) || raw.includes("\\")) {
    return DEFAULT_NEXT;
  }
  let url: URL;
  try {
    url = new URL(raw, "http://placeholder.invalid");
  } catch {
    return DEFAULT_NEXT;
  }
  if (url.origin !== "http://placeholder.invalid") {
    return DEFAULT_NEXT;
  }
  if (url.pathname === SIGNIN_PATH || url.pathname.startsWith(`${SIGNIN_PATH}/`)) {
    return DEFAULT_NEXT;
  }
  return `${url.pathname}${url.search}${url.hash}`;
}

/** `/signin?next=...`, or plain `/signin` when going back to the default. */
export function signinPath(next?: unknown): string {
  const target = safeNext(next);
  return target === DEFAULT_NEXT
    ? SIGNIN_PATH
    : `${SIGNIN_PATH}?next=${encodeURIComponent(target)}`;
}

/**
 * A provider's `login_url` (from /api/auth/providers) with `next` added.
 * Returns null for a URL that is not a path on this origin.
 */
export function providerLoginHref(loginUrl: string, next?: unknown): string | null {
  if (!loginUrl.startsWith("/") || loginUrl.startsWith("//") || loginUrl.includes("\\")) {
    return null;
  }
  const separator = loginUrl.includes("?") ? "&" : "?";
  return `${loginUrl}${separator}next=${encodeURIComponent(safeNext(next))}`;
}
