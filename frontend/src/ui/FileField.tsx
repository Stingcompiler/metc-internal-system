import { FileUp } from "lucide-react";

import { t } from "../i18n";
import { FieldNotes } from "./FieldNotes";
import { FULL, LABEL, describedBy } from "./fieldStyle";

interface FileFieldProps {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  /** What the picker offers, as the input's `accept`: `.xlsx`. */
  accept?: string;
  /** The file chosen, kept by the form: its name is what the field shows. */
  file: File | null;
  onChange: (file: File | null) => void;
  disabled?: boolean;
}

/*
 * The box reads as the other fields do, with a framed button inside it. The real input
 * sits before it, hidden but focused and named, so the box shows its focus and its state.
 */
const BOX =
  "flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-control border " +
  "border-field-border bg-surface px-2 py-1.5 text-field text-ink transition-colors " +
  "motion-reduce:transition-none hover:border-muted " +
  "peer-focus-visible:border-focus peer-focus-visible:outline-3 peer-focus-visible:outline-solid " +
  "peer-focus-visible:outline-focus peer-focus-visible:outline-offset-2 " +
  "peer-aria-[invalid=true]:border-danger-solid " +
  "peer-disabled:cursor-not-allowed peer-disabled:bg-neutral-bg peer-disabled:text-muted";

const PICK =
  "inline-flex shrink-0 items-center gap-1.5 rounded-control border border-field-border " +
  "bg-canvas px-3 py-1 text-sm font-semibold text-ink";

/**
 * A file chosen from the device, in the words of the interface: the browser's own field
 * speaks the language of the browser ("Choose File", "no file selected"), not the college's.
 */
export function FileField({
  id,
  label,
  hint,
  error,
  accept,
  file,
  onChange,
  disabled,
}: FileFieldProps) {
  return (
    <div data-field={FULL}>
      <label id={`${id}-label`} htmlFor={id} className={LABEL}>
        {label}
      </label>
      <input
        id={id}
        type="file"
        accept={accept}
        disabled={disabled}
        aria-labelledby={`${id}-label ${id}-chosen`}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(id, hint, error)}
        className="peer sr-only"
        onChange={(event) => {
          onChange(event.target.files?.[0] ?? null);
          // Chosen again after a refusal, the same file is read again.
          event.target.value = "";
        }}
      />
      <label htmlFor={id} className={BOX}>
        <span aria-hidden className={PICK}>
          <FileUp className="size-4" strokeWidth={2} />
          {t(file ? "fileField.change" : "fileField.choose")}
        </span>
        <span id={`${id}-chosen`} className={`min-w-0 truncate ${file ? "" : "text-muted"}`}>
          {file ? <bdi>{file.name}</bdi> : t("fileField.none")}
        </span>
      </label>
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
