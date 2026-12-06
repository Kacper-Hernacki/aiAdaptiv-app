"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { LANG_COOKIE, type Locale, LOCALES } from "@/lib/copy";

import { useCopy, useLocale } from "./LocaleProvider";

const ONE_YEAR = 60 * 60 * 24 * 365;

function writeLangCookie(locale: Locale): void {
  document.cookie = `${LANG_COOKIE}=${locale}; Path=/; Max-Age=${ONE_YEAR}; SameSite=Lax`;
}

/**
 * EN / PL. Sets the `lang` cookie (read by lib/locale.ts on the server) and
 * re-renders the current page in the new language. No backend call.
 */
export function LanguageSwitch({ className }: { className?: string }) {
  const t = useCopy();
  const current = useLocale();
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  function choose(locale: Locale) {
    if (locale === current) return;
    writeLangCookie(locale);
    startTransition(() => router.refresh());
  }

  return (
    <div role="group" aria-label={t.language.label} aria-busy={pending} className={`flex items-center gap-1 text-xs ${className ?? ""}`}>
      {LOCALES.map((locale) => {
        const active = locale === current;
        return (
          <button
            key={locale}
            type="button"
            lang={locale}
            aria-pressed={active}
            aria-label={t.language.names[locale]}
            title={t.language.names[locale]}
            disabled={pending}
            onClick={() => choose(locale)}
            className={`rounded-md px-2 py-1 ${
              active ? "bg-background font-semibold text-foreground" : "text-muted hover:text-foreground"
            }`}
          >
            {t.language.short[locale]}
          </button>
        );
      })}
    </div>
  );
}
