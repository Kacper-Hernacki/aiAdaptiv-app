import Link from "next/link";
import { Suspense } from "react";

import type { Copy } from "@/lib/copy";
import { getCopy } from "@/lib/locale";
import { getMeOrNull } from "@/lib/server-api";

import { LanguageSwitch } from "./LanguageSwitch";
import { LevelBadge } from "./LevelBadge";
import { NavLinks } from "./NavLinks";
import { NavList, type NavItem } from "./NavList";
import { SignOutButton } from "./SignOutButton";

function baseNav(t: Copy): NavItem[] {
  return [
    { href: "/", label: t.nav.ask },
    { href: "/documents", label: t.nav.documents },
  ];
}

export function Header() {
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex min-h-14 w-full max-w-5xl flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-6">
        <Suspense fallback={null}>
          <HeaderBody />
        </Suspense>
      </div>
    </header>
  );
}

async function HeaderBody() {
  const t = await getCopy();
  return (
    <>
      <Link href="/" className="text-base font-semibold tracking-tight">
        {t.appName}
      </Link>
      <Suspense fallback={<NavList label={t.nav.label} items={baseNav(t)} />}>
        <HeaderUser t={t} />
      </Suspense>
    </>
  );
}

/** Nav (log and settings links only for admins), the signed-in user and the language switch. */
async function HeaderUser({ t }: { t: Copy }) {
  // A missing session is handled by each page (it knows its own `next`).
  // A backend outage is shown by the page too; the header just stays minimal.
  const me = await getMeOrNull().catch(() => null);
  const items = me?.is_admin
    ? [...baseNav(t), { href: "/log", label: t.nav.log }, { href: "/settings", label: t.nav.settings }]
    : baseNav(t);
  return (
    <>
      <NavLinks items={items} />
      <div className="ml-auto flex flex-wrap items-center gap-3 text-sm">
        <LanguageSwitch />
        {me ? (
          <>
            <p className="flex flex-wrap items-center gap-2">
              <span className="sr-only">{t.header.signedInAs}</span>
              <span className="font-medium" title={me.email}>
                {me.name || me.email}
              </span>
              <span className="sr-only">{t.header.clearance}:</span>
              <LevelBadge level={me.clearance} name={me.clearance_name} />
              {me.is_admin ? (
                <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted">
                  {t.header.admin}
                </span>
              ) : null}
            </p>
            <SignOutButton />
          </>
        ) : null}
      </div>
    </>
  );
}
