/**
 * The `next` parameter: where to send the user after signing in.
 *
 * Only same-origin paths are accepted. Anything else (absolute URLs,
 * protocol-relative `//host`, backslash tricks, control characters, or paths
 * that would loop back to the sign-in page) falls back to `/`.
 */

export const DEFAULT_NEXT = "/";

const SIGNIN_PATH = "/signin";

export function safeNext(value: unknown): string {
  const raw = Array.isArray(value) ? value[0] : value;
  if (typeof raw !== "string" || raw.length === 0 || raw.length > 2048) {
    return DEFAULT_NEXT;
  }
  // Must be a path on this origin: one leading slash, not `//` or `/\`.
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) {
    return DEFAULT_NEXT;
  }
  // Browsers strip tabs/newlines and treat `\` like `/`, so `/\t/evil.com`
  // can become `//evil.com`. Reject control characters and backslashes.
  if (/[\u0000-\u001f\u007f\\]/.test(raw)) {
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

/** Backend URL that starts a provider sign-in and returns to `next`. */
export function providerLoginPath(provider: string, next?: unknown): string {
  return `/login/${encodeURIComponent(provider)}?next=${encodeURIComponent(safeNext(next))}`;
}
