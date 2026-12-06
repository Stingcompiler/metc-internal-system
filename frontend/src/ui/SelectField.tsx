import { ChevronDown } from "lucide-react";
import type { ReactNode, SelectHTMLAttributes } from "react";

import { FieldNotes } from "./FieldNotes";
import { CONTROL, HALF, LABEL, describedBy } from "./fieldStyle";

interface SelectFieldProps extends SelectHTMLAttributes<HTMLSelectElement> {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}

/**
 * A choice from a list, with the system's own arrow at the field's far end. A class given
 * to it sizes the whole field, label and box together; the box keeps its own look.
 */
export function SelectField({
  id,
  label,
  hint,
  error,
  className = "",
  children,
  ...select
}: SelectFieldProps) {
  return (
    <div data-field={HALF} className={className}>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <div className="relative">
        <select
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, hint, error)}
          className={`${CONTROL} cursor-pointer appearance-none pe-10`}
          {...select}
        >
          {children}
        </select>
        <ChevronDown
          aria-hidden
          className="pointer-events-none absolute end-3 top-1/2 size-5 -translate-y-1/2 text-muted"
          strokeWidth={1.75}
        />
      </div>
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
