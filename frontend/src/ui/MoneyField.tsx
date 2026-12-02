import type { InputHTMLAttributes } from "react";

import { currencyName } from "./Money";

interface MoneyFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  id: string;
  label: string;
  /** Fixed for this field and always visible inside it. */
  currency: string;
  hint?: string;
  error?: string;
}

/**
 * An amount in one currency. The currency stays in view inside the field and is part
 * of its name; a phone shows the number pad. The value is the text as typed: the page
 * turns it into the API's form with `parseAmount` before sending.
 */
export function MoneyField({ id, label, currency, hint, error, ...input }: MoneyFieldProps) {
  const unitId = `${id}-unit`;
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(" ") || undefined;

  return (
    <div>
      <label htmlFor={id} id={`${id}-label`} className="mb-1 block text-sm font-semibold text-ink">
        {label}
      </label>
      <div className="flex min-h-11 items-stretch rounded-field border border-field-border bg-surface">
        <input
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          aria-labelledby={`${id}-label ${unitId}`}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className="block min-w-0 flex-1 rounded-field border-0 bg-transparent px-3 text-field tabular-nums text-ink"
          {...input}
        />
        <span id={unitId} className="flex items-center px-3 text-sm text-muted">
          {currencyName(currency)}
        </span>
      </div>
      {hint && (
        <p id={hintId} className="m-0 mt-1 text-sm text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="m-0 mt-1 text-sm text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}
