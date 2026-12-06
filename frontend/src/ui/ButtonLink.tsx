import { Link, type LinkProps } from "react-router";

import { buttonClass, type Variant } from "./Button";

interface ButtonLinkProps extends LinkProps {
  variant?: Variant;
}

/**
 * A link that starts a task (opens a form, issues, corrects, closes) and so looks like a
 * button. A link that only leads somewhere to read stays underlined words. It keeps its
 * own width in a grid instead of stretching across it.
 */
export function ButtonLink({ variant = "secondary", className = "", ...link }: ButtonLinkProps) {
  return <Link className={buttonClass(variant, `justify-self-start ${className}`)} {...link} />;
}
