import type { InputHTMLAttributes } from "react";

import { FieldNotes } from "./FieldNotes";
import { CONTROL, HALF, LABEL, describedBy } from "./fieldStyle";

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  id: string;
  label: string;
  hint?: string;
  error?: string;
}

/** The label stays above the input; the error sits under it and is tied to it. */
export function Field({ id, label, hint, error, className = "", ...input }: FieldProps) {
  return (
    <div data-field={HALF} className={className}>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className={CONTROL}
        {...input}
      />
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
