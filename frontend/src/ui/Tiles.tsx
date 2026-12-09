import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** Places reached from a page, laid out as tiles: one column on a phone, more as it widens. */
export function Tiles({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <ul
      aria-label={label}
      // A row that is not full stretches its tiles across, so the last one never stands
      // alone in a corner (design review D-4).
      className="m-0 grid list-none gap-3 p-0 tablet:flex tablet:flex-wrap tablet:*:min-w-60 tablet:*:flex-1"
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
        className="flex min-h-16 items-center gap-3 card [--card-p:0.75rem] text-base font-semibold text-ink no-underline hover:border-link hover:text-link"
      >
        <span className="grid size-10 shrink-0 place-items-center rounded-control bg-info-bg text-info-text">
          <Icon aria-hidden className="size-5" strokeWidth={1.75} />
        </span>
        <span>{children}</span>
      </Link>
    </li>
  );
}
