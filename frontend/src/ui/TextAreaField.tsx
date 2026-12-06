import type { TextareaHTMLAttributes } from "react";

import { FieldNotes } from "./FieldNotes";
import { AREA, FULL, LABEL, describedBy } from "./fieldStyle";

interface TextAreaFieldProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  id: string;
  label: string;
  hint?: string;
  error?: string;
}

/** Long text: it takes the whole row of a form, and the employee may make it taller. */
export function TextAreaField({ id, label, hint, error, className = "", ...area }: TextAreaFieldProps) {
  return (
    <div data-field={FULL} className={className}>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <textarea
        id={id}
        rows={3}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className={AREA}
        {...area}
      />
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
