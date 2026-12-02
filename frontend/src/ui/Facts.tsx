import type { ReactNode } from "react";

/** A record read field by field: each value under its own name. */
export function Facts({ children }: { children: ReactNode }) {
  return <dl className="m-0 grid gap-x-6 gap-y-2 wide:grid-cols-2">{children}</dl>;
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="m-0 text-base break-words">{children}</dd>
    </div>
  );
}

/** A number or a Latin name keeps its own direction inside an Arabic line. */
export function Latin({ children }: { children: ReactNode }) {
  return (
    <bdi dir="ltr" className="font-latin">
      {children}
    </bdi>
  );
}
