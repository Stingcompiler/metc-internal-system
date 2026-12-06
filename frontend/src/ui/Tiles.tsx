import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** Places reached from a page, laid out as tiles: one column on a phone, more as it widens. */
export function Tiles({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <ul
      aria-label={label}
      className="m-0 grid list-none gap-3 p-0 tablet:grid-cols-2 wide:grid-cols-[repeat(auto-fill,minmax(15rem,1fr))]"
    >
      {children}
    </ul>
  );
}

/** One place: its icon and its name. The name alone is the link's name. */
export function Tile({ to, icon: Icon, children }: { to: string; icon: LucideIcon; children: ReactNode }) {
  return (
    <li>
      <Link
        to={to}
        className="flex min-h-16 items-center gap-3 rounded-control border border-line bg-surface p-3 text-base font-semibold text-ink no-underline hover:border-link hover:text-link"
      >
        <span className="grid size-10 shrink-0 place-items-center rounded-control bg-info-bg text-info-text">
          <Icon aria-hidden className="size-5" strokeWidth={1.75} />
        </span>
        <span>{children}</span>
      </Link>
    </li>
  );
}
