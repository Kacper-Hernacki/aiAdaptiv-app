import type { Metadata, Viewport } from "next";
import { Suspense, type ReactNode } from "react";

import { HtmlLang } from "@/components/HtmlLang";
import { LocaleProvider } from "@/components/LocaleProvider";
import { APP_NAME, copyFor } from "@/lib/copy";
import { getLocale } from "@/lib/locale";

import "./globals.css";

// Static (shared by /_not-found); pages add a localized title and description.
export const metadata: Metadata = {
  title: { default: APP_NAME, template: `%s · ${APP_NAME}` },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  colorScheme: "dark",
  themeColor: "#1a1a1a",
};

/**
 * The locale comes from the request (cookie, Accept-Language), so everything
 * that depends on it renders inside <Suspense>. `<html lang>` cannot wait for
 * it: HtmlLang sets it (suppressHydrationWarning covers that change).
 */
export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <body className="flex min-h-full flex-col font-sans">
        <Suspense fallback={null}>
          <LocaleRoot>{children}</LocaleRoot>
        </Suspense>
      </body>
    </html>
  );
}

async function LocaleRoot({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  const t = copyFor(locale);
  return (
    <LocaleProvider locale={locale}>
      <HtmlLang locale={locale} />
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2"
      >
        {t.skipToContent}
      </a>
      {children}
    </LocaleProvider>
  );
}
