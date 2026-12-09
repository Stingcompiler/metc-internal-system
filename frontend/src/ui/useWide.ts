import { useSyncExternalStore } from "react";

/** The `tablet` breakpoint of styles.css: from here a list can be a table. */
const WIDE = "(min-width: 640px)";

function query(): MediaQueryList | null {
  return typeof window.matchMedia === "function" ? window.matchMedia(WIDE) : null;
}

function subscribe(changed: () => void): () => void {
  const list = query();
  list?.addEventListener("change", changed);
  return () => list?.removeEventListener("change", changed);
}

/**
 * Whether the screen is a tablet's or wider. For what CSS alone cannot change, such as a
 * list that becomes a table: one of the two is rendered, never both. False where the
 * browser cannot tell, which keeps the phone's layout.
 */
export function useWide(): boolean {
  return useSyncExternalStore(subscribe, () => query()?.matches ?? false, () => false);
}
