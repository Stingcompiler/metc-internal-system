import { useSyncExternalStore } from "react";

/**
 * The `wide` breakpoint of styles.css: from here a list of many columns can be a table. On
 * an upright tablet eight columns squeeze the names onto three lines and push the last
 * column off the screen.
 */
const WIDE = "(min-width: 1100px)";

function query(): MediaQueryList | null {
  return typeof window.matchMedia === "function" ? window.matchMedia(WIDE) : null;
}

function subscribe(changed: () => void): () => void {
  const list = query();
  list?.addEventListener("change", changed);
  return () => list?.removeEventListener("change", changed);
}

/**
 * Whether the screen is a wide one. For what CSS alone cannot change, such as a
 * list that becomes a table: one of the two is rendered, never both. False where the
 * browser cannot tell, which keeps the phone's layout.
 */
export function useWide(): boolean {
  return useSyncExternalStore(subscribe, () => query()?.matches ?? false, () => false);
}
