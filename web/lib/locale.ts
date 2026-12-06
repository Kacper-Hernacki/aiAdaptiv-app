/**
 * The UI language of a request: the `lang` cookie (set by the language
 * switch), then the browser's Accept-Language, then English.
 *
 * `resolveLocale` and `parseAcceptLanguage` are pure (tested in
 * tests/copy.test.ts). `getLocale` / `getCopy` read the request and are for
 * server components only. Client components get the same locale from
 * `<LocaleProvider>` (components/LocaleProvider.tsx) via `useCopy()`; they
 * must not import this module.
 */

import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { cache } from "react";

import { type Copy, copyFor, DEFAULT_LOCALE, isLocale, LANG_COOKIE, type Locale } from "./copy";

/**
 * Language tags from an Accept-Language header, most preferred first.
 * Tags with q=0 (not acceptable) and `*` are dropped; ties keep header order.
 */
export function parseAcceptLanguage(header: string | null | undefined): string[] {
  if (!header) return [];
  return header
    .split(",")
    .map((part, index) => {
      const [rawTag, ...params] = part.trim().split(";");
      let q = 1;
      for (const param of params) {
        const [key, value] = param.trim().split("=");
        if (key?.trim().toLowerCase() === "q") {
          const parsed = Number(value);
          q = Number.isFinite(parsed) ? parsed : 0;
        }
      }
      return { tag: rawTag.trim().toLowerCase(), q, index };
    })
    .filter((entry) => entry.tag && entry.tag !== "*" && entry.q > 0)
    .sort((a, b) => b.q - a.q || a.index - b.index)
    .map((entry) => entry.tag);
}

/** The first supported language in an Accept-Language header ("pl-PL" → "pl"), or null. */
export function localeFromAcceptLanguage(header: string | null | undefined): Locale | null {
  for (const tag of parseAcceptLanguage(header)) {
    const primary = tag.split("-")[0];
    if (isLocale(primary)) return primary;
  }
  return null;
}

/** Cookie wins (when it names a supported locale), then Accept-Language, then English. */
export function resolveLocale(input: { cookie?: string | null; acceptLanguage?: string | null }): Locale {
  const cookie = input.cookie?.trim().toLowerCase();
  if (isLocale(cookie)) return cookie;
  return localeFromAcceptLanguage(input.acceptLanguage) ?? DEFAULT_LOCALE;
}

/** The locale of the current request (once per request). Render inside <Suspense>. */
export const getLocale = cache(async (): Promise<Locale> => {
  const [cookieStore, headerList] = await Promise.all([cookies(), headers()]);
  return resolveLocale({
    cookie: cookieStore.get(LANG_COOKIE)?.value,
    acceptLanguage: headerList.get("accept-language"),
  });
});

/** The copy of the current request's locale, for server components. */
export async function getCopy(): Promise<Copy> {
  return copyFor(await getLocale());
}

/** Page metadata in the request's language: `generateMetadata = pageMetadata((t) => t.ask.title)`. */
export function pageMetadata(title: (t: Copy) => string): () => Promise<Metadata> {
  return async () => {
    const t = await getCopy();
    return { title: title(t), description: t.appTagline };
  };
}
