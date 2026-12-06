"use client";

import { usePathname } from "next/navigation";

import { useCopy } from "./LocaleProvider";
import { NavList, type NavItem } from "./NavList";

/** Main nav with the current page marked (reads the URL, so render inside Suspense). */
export function NavLinks({ items }: { items: NavItem[] }) {
  const t = useCopy();
  return <NavList label={t.nav.label} items={items} pathname={usePathname() ?? "/"} />;
}
