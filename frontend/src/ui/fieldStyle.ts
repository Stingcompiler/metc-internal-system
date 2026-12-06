/*
 * One look for every field. A control is a rounded box with the field border; it darkens
 * on hover, takes the focus colour when focused, turns the danger colour when its value
 * is refused, and greys out when it cannot be changed.
 */
export const LABEL = "mb-2 block text-sm font-semibold text-heading";

const STATES =
  "transition-colors motion-reduce:transition-none hover:border-muted focus:border-focus " +
  "aria-[invalid=true]:border-danger-solid aria-[invalid=true]:hover:border-danger-solid " +
  "disabled:cursor-not-allowed disabled:bg-neutral-bg disabled:text-muted";

export const CONTROL =
  "block min-h-11 w-full rounded-control border border-field-border bg-surface px-3 " +
  `text-field text-ink ${STATES}`;

export const AREA =
  "block w-full resize-y rounded-control border border-field-border bg-surface px-3 py-2 " +
  `text-field text-ink ${STATES}`;

/*
 * How a form lays a field out on a wide screen: a short one takes half the row beside
 * another, a long one the whole row. Read by the form rule in styles.css.
 */
export const HALF = "half";
export const FULL = "full";

/** The ids a control is described by: its error first, then its hint. */
export function describedBy(id: string, hint?: string, error?: string): string | undefined {
  const ids = [error ? `${id}-error` : "", hint ? `${id}-hint` : ""].filter(Boolean);
  return ids.length > 0 ? ids.join(" ") : undefined;
}
