import Link from "next/link";

import { ChatIcon, DocsIcon, GearIcon, LogIcon, ShieldIcon } from "./icons";

/** Icon ids, not components: items cross the server/client boundary as props. */
export type NavIcon = "ask" | "documents" | "leakTest" | "log" | "settings";
export type NavItem = { href: string; label: string; icon: NavIcon };

const icons = {
  ask: ChatIcon,
  documents: DocsIcon,
  leakTest: ShieldIcon,
  log: LogIcon,
  settings: GearIcon,
} satisfies Record<NavIcon, unknown>;

function isActive(pathname: string | undefined, href: string): boolean {
  if (!pathname) return false;
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * The sidebar nav, styled like the demo's rail. Below `md` only the icons
 * show; the label stays in the link for screen readers and as a tooltip.
 * Without `pathname` (the prerendered shell) nothing is marked current.
 */
export function NavList({ label, items, pathname }: { label: string; items: NavItem[]; pathname?: string }) {
  return (
    <nav aria-label={label}>
      <ul className="flex flex-col gap-0.5">
        {items.map((item) => {
          const active = isActive(pathname, item.href);
          const Icon = icons[item.icon];
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                title={item.label}
                className={`flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-sm transition-colors max-md:justify-center ${
                  active ? "bg-chip text-foreground" : "text-muted hover:bg-chip hover:text-foreground"
                }`}
              >
                <Icon className="size-5 flex-none" />
                <span className="max-md:sr-only">{item.label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
