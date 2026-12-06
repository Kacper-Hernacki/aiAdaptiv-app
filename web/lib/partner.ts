/**
 * Design-partner call to action (PLAN.md step 15): pure logic, so it can be
 * unit tested without a browser.
 *
 * No tracking and no telemetry: the banner only reads and writes one
 * localStorage key in the admin's own browser, and the link is a plain link.
 */

/** The aiAdaptiv booking page (same link as the aiAdaptiv website's CTAs). */
export const DEFAULT_PARTNER_URL = "https://cal.com/kacper-hernacki/knowledge-base-call";

/** localStorage key that remembers the dismissal (in this browser only). */
export const PARTNER_CTA_DISMISSED_KEY = "aiadaptiv.partnerCta.dismissed";

/** Stored value meaning "dismissed". */
export const DISMISSED = "1";

/**
 * The partner link: `NEXT_PUBLIC_PARTNER_URL` when it is an http(s) URL,
 * otherwise the default. `NEXT_PUBLIC_*` is inlined when `next build` runs,
 * so for the released image it is fixed at build time.
 */
export function partnerUrl(value: string | undefined = process.env.NEXT_PUBLIC_PARTNER_URL): string {
  const candidate = value?.trim();
  if (!candidate) return DEFAULT_PARTNER_URL;
  try {
    const url = new URL(candidate);
    if (url.protocol === "https:" || url.protocol === "http:") return url.toString();
  } catch {
    // fall through to the default
  }
  return DEFAULT_PARTNER_URL;
}

/** Minimal storage interface (window.localStorage satisfies it). */
export type KeyValueStorage = Pick<Storage, "getItem" | "setItem">;

/** Whether the banner was dismissed. Storage that throws counts as "not dismissed". */
export function isDismissed(storage: KeyValueStorage | null | undefined): boolean {
  if (!storage) return false;
  try {
    return storage.getItem(PARTNER_CTA_DISMISSED_KEY) === DISMISSED;
  } catch {
    return false;
  }
}

/** Remember the dismissal. Returns false when storage is unavailable or full. */
export function dismiss(storage: KeyValueStorage | null | undefined): boolean {
  if (!storage) return false;
  try {
    storage.setItem(PARTNER_CTA_DISMISSED_KEY, DISMISSED);
    return true;
  } catch {
    return false;
  }
}

/**
 * Show the banner only to signed-in admins who have not dismissed it.
 * `user` is the /api/me result (null when signed out).
 */
export function shouldShowPartnerCta(
  user: { is_admin: boolean } | null | undefined,
  dismissed: boolean,
): boolean {
  return Boolean(user?.is_admin) && !dismissed;
}
