"use client";

import { createContext, useContext, type ReactNode } from "react";

import { type Copy, copyFor, DEFAULT_LOCALE, type Locale } from "@/lib/copy";

/**
 * Hands the request's locale (resolved on the server by lib/locale.ts) to
 * client components. Only the locale string crosses the server/client
 * boundary; the copy objects hold functions, so each side looks them up in
 * lib/copy.ts itself.
 */
const LocaleContext = createContext<Locale>(DEFAULT_LOCALE);

export function LocaleProvider({ locale, children }: { locale: Locale; children: ReactNode }) {
  return <LocaleContext value={locale}>{children}</LocaleContext>;
}

export function useLocale(): Locale {
  return useContext(LocaleContext);
}

/** The copy of the current locale, for client components. */
export function useCopy(): Copy {
  return copyFor(useContext(LocaleContext));
}
