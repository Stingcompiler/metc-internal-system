import type { InputHTMLAttributes } from "react";

import { FULL } from "./fieldStyle";

interface CheckFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  id: string;
  label: string;
}

/** A yes-or-no answer. The whole line is the target, and the words say what "yes" means. */
export function CheckField({ id, label, className = "", ...input }: CheckFieldProps) {
  return (
    <label
      htmlFor={id}
      data-field={FULL}
      className={`flex min-h-11 cursor-pointer items-center gap-3 text-base text-ink ${className}`}
    >
      <input id={id} type="checkbox" className="size-5 shrink-0 cursor-pointer accent-primary" {...input} />
      {label}
    </label>
  );
}
