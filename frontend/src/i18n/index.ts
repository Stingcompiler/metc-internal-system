import ar from "./ar.json";

export type MessageKey = keyof typeof ar;

/** Every piece of interface text lives in ar.json; components only hold keys. */
export function t(key: MessageKey): string {
  return ar[key];
}
