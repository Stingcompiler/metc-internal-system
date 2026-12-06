import type { ButtonHTMLAttributes } from "react";

export type Variant = "primary" | "secondary" | "danger";

const VARIANT: Record<Variant, string> = {
  primary: "border-0 bg-primary text-on-primary hover:bg-primary/90",
  secondary: "border border-field-border bg-surface text-ink hover:border-muted hover:bg-canvas",
  danger: "border-0 bg-danger-solid text-on-danger-solid hover:bg-danger-solid/90",
};

/**
 * How a button looks, for a button or for a link that starts a task: a filled or framed
 * box, never bare words. Shared so that a link leading to a form reads as a button.
 */
export function buttonClass(variant: Variant = "primary", className = ""): string {
  return (
    "inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-control px-4 " +
    "text-base font-semibold no-underline transition-colors motion-reduce:transition-none " +
    `disabled:cursor-not-allowed disabled:opacity-60 ${VARIANT[variant]} ${className}`
  ).trim();
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  /** Keeps the label and blocks a second press while the request is in flight. */
  busy?: boolean;
}

export function Button({
  variant = "primary",
  busy = false,
  type = "button",
  disabled,
  className = "",
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || busy}
      aria-busy={busy}
      className={buttonClass(variant, className)}
      {...rest}
    >
      {children}
    </button>
  );
}
