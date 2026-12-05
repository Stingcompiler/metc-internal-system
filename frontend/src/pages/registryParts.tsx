import { useQuery } from "@tanstack/react-query";
import type { RefObject } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { useYears } from "../api/college";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";

/** What the registry's reports share: their cells, their filters, and their numbers. */

export const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";
export const CELL = "border-b border-line px-2 py-2 text-start";

/** Every term of the college, the latest first, named by its year. */
export function useTermChoices() {
  const years = useYears();
  return [...(years.data ?? [])]
    .sort((one, other) => other.start_year - one.start_year)
    .flatMap((year) =>
      [...year.terms]
        .sort((one, other) => other.half - one.half)
        .map((term) => ({
          id: String(term.id),
          label: `${year.name} · ${term.half_label}`,
          year_name: year.name,
          half_label: term.half_label,
        })),
    );
}

/** A term in an Arabic line: its half, then its year kept left to right. */
export function TermName({ term }: { term: { year_name: string; half_label: string } }) {
  return (
    <>
      {term.half_label} <Latin>{term.year_name}</Latin>
    </>
  );
}

export function useDepartments() {
  const me = useAccount();
  return useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
}

/** A count that opens the registrations it counts, or a plain zero. */
export function Opens({ count, to, label }: { count: number; to: string; label: string }) {
  if (count === 0) {
    return <>{formatCount(0)}</>;
  }
  return (
    <Link to={to} className="text-link" aria-label={`${label}: ${formatCount(count)}`}>
      {formatCount(count)}
    </Link>
  );
}

/** Every year of the college, the latest first. */
export function useYearChoices() {
  const years = useYears();
  return [...(years.data ?? [])]
    .sort((one, other) => other.start_year - one.start_year)
    .map((year) => ({ id: String(year.id), name: year.name }));
}

/** The filters a page behind a number carries, read from its address. */
export function useFilters(names: readonly string[]): Record<string, string> {
  const [params] = useSearchParams();
  const filters: Record<string, string> = {};
  for (const name of names) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  return filters;
}

/** A page behind a number: the way back to the reports, its heading, and printing it. */
export function BehindHeading({ title, focus }: { title: string; focus: RefObject<HTMLHeadingElement | null> }) {
  return (
    <>
      <Link to="/reports" className="text-base text-link" data-print="hide">
        {t("reports.backToReports")}
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={focus} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
          {title}
        </h1>
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
      </div>
    </>
  );
}
