import ar from "./ar.json";

export type MessageKey = keyof typeof ar;

/** Every piece of interface text lives in ar.json; components only hold keys. */
export function t(key: MessageKey): string {
  return ar[key];
}

/** The text for a key built from data, such as a currency code, or null when there is none. */
export function lookup(key: string): string | null {
  return key in ar ? ar[key as MessageKey] : null;
}
