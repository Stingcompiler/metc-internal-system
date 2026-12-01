import type { TextareaHTMLAttributes } from "react";

interface TextAreaFieldProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  id: string;
  label: string;
  error?: string;
}

export function TextAreaField({ id, label, error, ...area }: TextAreaFieldProps) {
  const errorId = error ? `${id}-error` : undefined;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold text-ink">
        {label}
      </label>
      <textarea
        id={id}
        rows={3}
        aria-invalid={error ? true : undefined}
        aria-describedby={errorId}
        className="block w-full rounded-field border border-field-border bg-surface px-3 py-2 text-field text-ink"
        {...area}
      />
      {error && (
        <p id={errorId} className="m-0 mt-1 text-sm text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}
