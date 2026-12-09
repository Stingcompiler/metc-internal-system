import { useSyncExternalStore } from "react";

/** The breakpoints of styles.css. */
const AT = {
  tablet: "(min-width: 640px)",
  /** The side list opens to its full width with names. */
  wide: "(min-width: 1100px)",
  /**
   * From here a list of many columns can be a table. Not from `wide`: beside the side list
   * at 1100 the eight columns of the student list need about 930 pixels of 810, and a
   * table scrolled sideways reads worse than the cards.
   */
  table: "(min-width: 1280px)",
} as const;

function query(at: keyof typeof AT): MediaQueryList | null {
  return typeof window.matchMedia === "function" ? window.matchMedia(AT[at]) : null;
}

/**
 * Whether the screen is at least a tablet's, or a wide one. For what CSS alone cannot
 * change, such as a list that becomes a table: one of the two is rendered, never both.
 * False where the browser cannot tell, which keeps the phone's layout.
 */
export function useScreenFrom(at: keyof typeof AT): boolean {
  return useSyncExternalStore(
    (changed) => {
      const list = query(at);
      list?.addEventListener("change", changed);
      return () => list?.removeEventListener("change", changed);
    },
    () => query(at)?.matches ?? false,
    () => false,
  );
}

/**
 * A screen with room for a table of many columns. On an upright tablet eight columns
 * squeezed the names onto three lines and pushed the last column off the screen.
 */
export function useWide(): boolean {
  return useScreenFrom("table");
}
