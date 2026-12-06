import Link from "next/link";

export type NavItem = { href: string; label: string };

function isActive(pathname: string | undefined, href: string): boolean {
  if (!pathname) return false;
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

/** The nav markup. Without `pathname` (the prerendered shell) nothing is marked current. */
export function NavList({ label, items, pathname }: { label: string; items: NavItem[]; pathname?: string }) {
  return (
    <nav aria-label={label}>
      <ul className="flex items-center gap-1 text-sm">
        {items.map((item) => {
          const active = isActive(pathname, item.href);
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`rounded-md px-2.5 py-1.5 ${
                  active ? "bg-background font-medium text-foreground" : "text-muted hover:text-foreground"
                }`}
              >
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
