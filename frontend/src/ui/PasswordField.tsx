import { Eye, EyeOff, TriangleAlert } from "lucide-react";
import { useState } from "react";
import type { InputHTMLAttributes, KeyboardEvent } from "react";

import { t } from "../i18n";
import { FieldNotes } from "./FieldNotes";
import { CONTROL, HALF, LABEL, describedBy } from "./fieldStyle";

interface PasswordFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "dir"> {
  id: string;
  label: string;
  hint?: string;
  error?: string;
}

/**
 * A password typed out of sight, with a button that shows it so a mistyped letter is seen
 * before it is sent, and a word under it while Caps Lock is on, the usual reason a right
 * password is refused. A password runs left to right, so the button sits at its left end,
 * where the Arabic line ends.
 */
export function PasswordField({
  id,
  label,
  hint,
  error,
  className = "",
  onKeyDown,
  onKeyUp,
  onBlur,
  ...input
}: PasswordFieldProps) {
  const [shown, setShown] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const capsId = `${id}-caps`;

  function readCapsLock(event: KeyboardEvent<HTMLInputElement>) {
    setCapsLock(event.getModifierState("CapsLock"));
  }

  const described = [capsLock ? capsId : "", describedBy(id, hint, error) ?? ""]
    .filter(Boolean)
    .join(" ");

  return (
    <div data-field={HALF} className={className}>
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={shown ? "text" : "password"}
          dir="ltr"
          aria-invalid={error ? true : undefined}
          aria-describedby={described || undefined}
          className={`${CONTROL} pl-12`}
          onKeyDown={(event) => {
            readCapsLock(event);
            onKeyDown?.(event);
          }}
          onKeyUp={(event) => {
            readCapsLock(event);
            onKeyUp?.(event);
          }}
          onBlur={(event) => {
            setCapsLock(false);
            onBlur?.(event);
          }}
          {...input}
        />
        <button
          type="button"
          aria-controls={id}
          aria-pressed={shown}
          aria-label={t(shown ? "password.hide" : "password.show")}
          onClick={() => setShown((now) => !now)}
          className="absolute left-1 top-1/2 inline-flex size-9 -translate-y-1/2 items-center justify-center rounded-control text-muted transition-colors hover:bg-neutral-bg hover:text-ink motion-reduce:transition-none"
        >
          {shown ? (
            <EyeOff aria-hidden className="size-5" strokeWidth={2} />
          ) : (
            <Eye aria-hidden className="size-5" strokeWidth={2} />
          )}
        </button>
      </div>
      {capsLock && (
        <p id={capsId} className="m-0 mt-1 flex items-start gap-1 text-sm font-semibold text-ink">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning-text" strokeWidth={2} />
          <span>{t("password.capsLock")}</span>
        </p>
      )}
      <FieldNotes id={id} hint={hint} error={error} />
    </div>
  );
}
