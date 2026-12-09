import { useSyncExternalStore } from "react";

/** The breakpoints of styles.css. */
const AT = {
  tablet: "(min-width: 640px)",
  /**
   * From here a list of many columns can be a table. On an upright tablet eight columns
   * squeeze the names onto three lines and push the last column off the screen.
   */
  wide: "(min-width: 1100px)",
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

/** A wide screen: from the `wide` breakpoint. */
export function useWide(): boolean {
  return useScreenFrom("wide");
}
