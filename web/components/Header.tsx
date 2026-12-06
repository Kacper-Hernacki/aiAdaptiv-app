import Link from "next/link";
import { Suspense } from "react";

import { t } from "@/lib/copy";
import { getMeOrNull } from "@/lib/server-api";

import { LevelBadge } from "./LevelBadge";
import { NavLinks } from "./NavLinks";
import { NavList, type NavItem } from "./NavList";
import { SignOutButton } from "./SignOutButton";

const baseNav: NavItem[] = [
  { href: "/", label: t.nav.ask },
  { href: "/documents", label: t.nav.documents },
];

export function Header() {
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-6">
        <Link href="/" className="text-base font-semibold tracking-tight">
          {t.appName}
        </Link>
        <Suspense fallback={<NavList items={baseNav} />}>
          <HeaderUser />
        </Suspense>
      </div>
    </header>
  );
}

/** Nav (log and settings links only for admins) and the signed-in user. */
async function HeaderUser() {
  // A missing session is handled by each page (it knows its own `next`).
  // A backend outage is shown by the page too; the header just stays minimal.
  const me = await getMeOrNull().catch(() => null);
  const items = me?.is_admin
    ? [...baseNav, { href: "/log", label: t.nav.log }, { href: "/settings", label: t.nav.settings }]
    : baseNav;
  return (
    <>
      <NavLinks items={items} />
      {me ? (
        <div className="ml-auto flex flex-wrap items-center gap-3 text-sm">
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
        </div>
      ) : null}
    </>
  );
}
