"use client";

import { useEffect } from "react";

import type { Locale } from "@/lib/copy";

import { InlineScript } from "./InlineScript";

/**
 * Sets `<html lang>` to the request's locale. The root element cannot wait
 * for the cookie under Cache Components, so it is prerendered as "en"; the
 * inline script corrects it before paint on a full load, and the effect after
 * a language switch (router.refresh) or a client navigation.
 */
export function HtmlLang({ locale }: { locale: Locale }) {
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  return <InlineScript html={`document.documentElement.lang=${JSON.stringify(locale)};`} />;
}
