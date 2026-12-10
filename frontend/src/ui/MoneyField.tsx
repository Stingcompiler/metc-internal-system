import type { InputHTMLAttributes } from "react";

import { FieldNotes } from "./FieldNotes";
import { HALF, LABEL, describedBy } from "./fieldStyle";
import { currencyName } from "./Money";

interface MoneyFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  id: string;
  /** Its own label; left out when the field is one currency of a `CurrencyAmounts` group. */
  label?: string;
  /** The group's legend, named instead of a label of its own. */
  groupLabelId?: string;
  /** Fixed for this field and always visible inside it. */
  currency: string;
  hint?: string;
  error?: string;
}

/**
 * An amount in one currency. The currency stays in view inside the field, on a shaded
 * tab at its far end, and is part of its name; a phone shows the number pad. The value
 * is the text as typed: the page turns it into the API's form with `parseAmount` before
 * sending.
 */
export function MoneyField({
  id,
  label,
  groupLabelId,
  currency,
  hint,
  error,
  className = "",
  ...input
}: MoneyFieldProps) {
  const unitId = `${id}-unit`;

  return (
    <div data-field={HALF} className={className}>
      {label !== undefined && (
        <label htmlFor={id} id={`${id}-label`} className={LABEL}>
          {label}
        </label>
      )}
      <div
        className={
          "flex min-h-11 items-stretch rounded-control border bg-surface transition-colors " +
          "motion-reduce:transition-none " +
          // A refused amount stays marked under the pointer and while it is being corrected.
          (error
            ? "border-danger-solid"
            : "border-field-border hover:border-muted focus-within:border-focus")
        }
      >
        <input
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          aria-labelledby={`${groupLabelId ?? `${id}-label`} ${unitId}`}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, hint, error)}
          // Width 0, grown by flex-1 to what the currency tab leaves. Without it the input asks
          // for its default twenty characters, over 360px at the field size, and the field
          // pushes a phone page wider than the screen (PR #279).
          className="block w-0 min-w-0 flex-1 rounded-control border-0 bg-transparent px-3 text-field tabular-nums text-ink"
          {...input}
        />
        <span
          id={unitId}
          className="flex items-center rounded-e-control border-s border-line bg-neutral-bg px-3 text-sm font-semibold text-neutral-text"
        >
          {currencyName(currency)}
        </span>
      </div>
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
