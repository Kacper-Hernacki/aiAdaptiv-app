"use client";

import { usePathname } from "next/navigation";

import { NavList, type NavItem } from "./NavList";

/** Main nav with the current page marked (reads the URL, so render inside Suspense). */
export function NavLinks({ items }: { items: NavItem[] }) {
  return <NavList items={items} pathname={usePathname() ?? "/"} />;
}
