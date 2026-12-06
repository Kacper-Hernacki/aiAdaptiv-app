import Link from "next/link";
import { Suspense } from "react";

import type { Me } from "@/lib/api";
import type { Copy } from "@/lib/copy";
import { getCopy } from "@/lib/locale";
import { getMeOrNull } from "@/lib/server-api";

import { BrandMark, ProviderIcon } from "./icons";
import { LanguageSwitch } from "./LanguageSwitch";
import { LevelBadge } from "./LevelBadge";
import { NavLinks } from "./NavLinks";
import { NavList, type NavItem } from "./NavList";
import { SignOutButton } from "./SignOutButton";

function baseNav(t: Copy): NavItem[] {
  return [
    { href: "/", label: t.nav.ask, icon: "ask" },
    { href: "/documents", label: t.nav.documents, icon: "documents" },
  ];
}

function adminNav(t: Copy): NavItem[] {
  return [
    ...baseNav(t),
    { href: "/leak-test", label: t.leakTest.title, icon: "leakTest" },
    { href: "/log", label: t.nav.log, icon: "log" },
    { href: "/settings", label: t.nav.settings, icon: "settings" },
  ];
}

/**
 * The signed-in app's sidebar, in the look of the landing page demo: brand,
 * who is signed in with their clearance chip, the nav, then the language
 * switch and sign-out at the bottom. Below `md` it narrows to an icon rail.
 */
export function Header() {
  return (
    <header className="sticky top-0 flex h-dvh w-16 flex-none flex-col gap-4 border-r border-border bg-[var(--sidebar)] px-2 py-4 md:w-60 md:px-3">
      <Suspense fallback={null}>
        <HeaderBody />
      </Suspense>
    </header>
  );
}

async function HeaderBody() {
  const t = await getCopy();
  return (
    <>
      <Link href="/" className="flex items-center gap-2 px-2 font-medium max-md:justify-center" title={t.appName}>
        <BrandMark className="size-5 flex-none text-accent" />
        <span className="max-md:sr-only">{t.appName}</span>
      </Link>
      <Suspense fallback={<NavList label={t.nav.label} items={baseNav(t)} />}>
        <HeaderUser t={t} />
      </Suspense>
    </>
  );
}

const avatarTones = ["bg-[#9aa4b2]", "bg-[#7cc4ff]", "bg-[#c7a6ff]", "bg-[#ffaa6e]"];

function initials(me: Me): string {
  const source = (me.name || me.email.split("@")[0] || "?").trim();
  const parts = source.split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : source.slice(0, 2);
  return letters.toUpperCase();
}

/** Who is signed in, the nav (leak test, log and settings only for admins), language and sign-out. */
async function HeaderUser({ t }: { t: Copy }) {
  // A missing session is handled by each page (it knows its own `next`).
  // A backend outage is shown by the page too; the sidebar just stays minimal.
  const me = await getMeOrNull().catch(() => null);
  const items = me?.is_admin ? adminNav(t) : baseNav(t);
  return (
    <>
      {me ? (
        <div className="flex items-center gap-2.5 px-1 max-md:justify-center" title={me.email}>
          <span
            aria-hidden="true"
            className={`grid size-8 flex-none place-items-center rounded-full text-xs font-semibold text-[#111] ${
              avatarTones[me.clearance] ?? avatarTones[avatarTones.length - 1]
            }`}
          >
            {initials(me)}
          </span>
          <p className="flex min-w-0 flex-1 flex-col gap-0.5 leading-tight max-md:sr-only">
            <span className="sr-only">{t.header.signedInAs}</span>
            <span className="truncate text-sm font-medium">{me.name || me.email}</span>
            <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
              <span className="sr-only">{t.header.clearance}:</span>
              <LevelBadge level={me.clearance} name={me.clearance_name} small />
              {me.is_admin ? <span>{t.header.admin}</span> : null}
              <ProviderIcon name={me.provider} className="size-3 flex-none" />
            </span>
          </p>
        </div>
      ) : null}
      <NavLinks items={items} />
      <div className="mt-auto flex flex-col gap-2 border-t border-border pt-3">
        <LanguageSwitch className="max-md:flex-col md:px-1" />
        {me ? <SignOutButton /> : null}
      </div>
    </>
  );
}
