import type { ReactNode } from "react";

/**
 * The card of a table that may be wider than the screen. It scrolls sideways, and the
 * keyboard can stop on it to scroll, even when nothing in the table can be focused.
 */
export function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="card overflow-x-auto [--card-p:0]" tabIndex={0} role="group" aria-label={label}>
      {children}
    </div>
  );
}
