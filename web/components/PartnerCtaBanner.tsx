"use client";

import Link from "next/link";
import { useCallback, useSyncExternalStore } from "react";

import type { Copy } from "@/lib/copy";
import { dismiss, isDismissed, PARTNER_CTA_DISMISSED_KEY } from "@/lib/partner";

// Same-tab updates (the storage event only fires in other tabs).
const listeners = new Set<() => void>();

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key === PARTNER_CTA_DISMISSED_KEY) onChange();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(onChange);
    window.removeEventListener("storage", onStorage);
  };
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

const getSnapshot = () => isDismissed(storage());
// On the server and during hydration, treat it as dismissed so a dismissed
// banner never flashes; it appears after hydration if it was not dismissed.
const getServerSnapshot = () => true;

/** The banner itself. Only rendered for admins (see PartnerCta). */
export function PartnerCtaBanner({ href, copy }: { href: string; copy: Copy["partner"] }) {
  const dismissed = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const onDismiss = useCallback(() => {
    dismiss(storage());
    listeners.forEach((listener) => listener());
  }, []);

  if (dismissed) return null;
  return (
    <aside
      aria-label={copy.ctaLabel}
      className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-border-strong bg-surface px-4 py-2.5 text-sm"
    >
      <p className="flex-1 text-muted">{copy.cta}</p>
      <Link href="/partner" className="font-medium underline underline-offset-2">
        {copy.ctaMore}
      </Link>
      <a href={href} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
        {copy.ctaBook}
      </a>
      <button type="button" onClick={onDismiss} aria-label={copy.dismissLabel} className="text-muted hover:text-foreground">
        {copy.dismiss}
      </button>
    </aside>
  );
}
