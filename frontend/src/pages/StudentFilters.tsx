import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { SlidersHorizontal } from "lucide-react";
import { useState } from "react";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { useYears } from "../api/college";
import type { Program } from "../api/college";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import { STANDINGS, standingKey } from "../api/students";
import { STATUS } from "../design/status";
import { formatCount } from "../design/format";
import { t, type MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Button } from "../ui/Button";
import { SelectField } from "../ui/SelectField";
import { useScreenFrom } from "../ui/useWide";

/** What narrows the list, each as the server reads it. Empty narrows nothing. */
export interface StudentFilter {
  department: string;
  program: string;
  /** The year of admission. */
  year: string;
  /** The year and the semester of the last term studied, the one the row shows. */
  study_year: string;
  semester: string;
  status: string;
  registration: string;
  /** `yes` for who owes, `no` for who owes nothing: read in `fees`, above the student list. */
  owes: string;
  /** `owed` to order by what is owed, currency by currency, the largest first. */
  order: string;
}

export const NO_FILTER: StudentFilter = {
  department: "",
  program: "",
  year: "",
  study_year: "",
  semester: "",
  status: "",
  registration: "",
  owes: "",
  order: "",
};

/** Whether the list must be read where what is owed is known, in `fees`. */
export function byOwed(filter: StudentFilter): boolean {
  return Boolean(filter.owes || filter.order);
}

const REGISTRATIONS: { value: string; label: MessageKey }[] = [
  { value: "", label: "filters.all" },
  { value: "registered", label: "filters.registered" },
  { value: "unregistered", label: "filters.unregistered" },
  { value: "none", label: "filters.none" },
];

/** The semesters a program may have: the longest is five years of two. */
const SEMESTERS = Array.from({ length: 10 }, (_, index) => index + 1);

const OWES: { value: string; label: MessageKey }[] = [
  { value: "", label: "filters.all" },
  { value: "yes", label: "filters.owes" },
  { value: "no", label: "filters.owesNothing" },
];

const ORDERS: { value: string; label: MessageKey }[] = [
  { value: "", label: "filters.byNumber" },
  { value: "owed", label: "filters.byOwed" },
];

/** How many filters are set, for the phone's button. The order narrows nothing. */
export function filtersSet(filter: StudentFilter): number {
  return Object.entries(filter).filter(([name, value]) => name !== "order" && value).length;
}

/** One choice of several, as pressed buttons: the one set is pressed. */
function Chips({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: string; label: MessageKey }[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-2">
      <span className="text-sm font-semibold text-heading">{label}</span>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
          className="min-h-9 rounded-pill border border-field-border bg-surface px-3 text-sm font-semibold text-ink aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-on-primary"
        >
          {t(option.label)}
        </button>
      ))}
    </div>
  );
}

function Fields({
  filter,
  onChange,
}: {
  filter: StudentFilter;
  onChange: (next: StudentFilter) => void;
}) {
  const me = useAccount();
  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
  const programs = useQuery({
    queryKey: ["programs", "in-scope"],
    queryFn: () => api<Listing<Program>>(pagePath("/college/programs/")),
  });
  const years = useYears();
  const newestFirst = [...(years.data ?? [])].sort((a, b) => b.start_year - a.start_year);
  const set = (name: keyof StudentFilter) => (value: string) => {
    // A program belongs to one department: choosing another department lets it go.
    const next = { ...filter, [name]: value };
    if (name === "department") next.program = "";
    onChange(next);
  };
  const shownPrograms = (programs.data?.results ?? []).filter(
    (program) => !filter.department || String(program.department.id) === filter.department,
  );

  return (
    <div className="grid gap-3">
      <div className="grid gap-3 tablet:grid-cols-2 wide:grid-cols-3">
        {(departments.data?.length ?? 0) > 1 && (
          <SelectField
            id="students-department"
            label={t("programs.department")}
            value={filter.department}
            onChange={(event) => set("department")(event.target.value)}
          >
            <option value="">{t("programs.allDepartments")}</option>
            {departments.data?.map((entry) => (
              <option key={entry.id} value={entry.id}>
                {entry.name}
              </option>
            ))}
          </SelectField>
        )}
        <SelectField
          id="students-program"
          label={t("enrollment.program")}
          value={filter.program}
          onChange={(event) => set("program")(event.target.value)}
        >
          <option value="">{t("filters.allPrograms")}</option>
          {shownPrograms.map((program) => (
            <option key={program.id} value={program.id}>
              {program.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="students-year"
          label={t("students.col.year")}
          value={filter.year}
          onChange={(event) => set("year")(event.target.value)}
        >
          <option value="">{t("filters.allYears")}</option>
          {newestFirst.map((year) => (
            <option key={year.id} value={year.id}>
              {year.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="students-study-year"
          label={t("filters.studyYear")}
          value={filter.study_year}
          onChange={(event) => set("study_year")(event.target.value)}
        >
          <option value="">{t("filters.allStudyYears")}</option>
          {newestFirst.map((year) => (
            <option key={year.id} value={year.id}>
              {year.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="students-semester"
          label={t("students.semester")}
          value={filter.semester}
          onChange={(event) => set("semester")(event.target.value)}
        >
          <option value="">{t("filters.allSemesters")}</option>
          {SEMESTERS.map((semester) => (
            <option key={semester} value={semester}>
              {formatCount(semester)}
            </option>
          ))}
        </SelectField>
        <SelectField
          id="students-status"
          label={t("students.col.standing")}
          value={filter.status}
          onChange={(event) => set("status")(event.target.value)}
        >
          <option value="">{t("filters.allStandings")}</option>
          {STANDINGS.map((standing) => (
            <option key={standing} value={standing}>
              {t(STATUS[standingKey(standing)].label)}
            </option>
          ))}
        </SelectField>
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-3">
        <Chips
          label={t("students.col.registration")}
          options={REGISTRATIONS}
          value={filter.registration}
          onChange={set("registration")}
        />
        <Chips label={t("filters.owed")} options={OWES} value={filter.owes} onChange={set("owes")} />
        <Chips label={t("filters.order")} options={ORDERS} value={filter.order} onChange={set("order")} />
      </div>
    </div>
  );
}

/**
 * What narrows the student list. Each choice applies at once. On a tablet and wider the
 * fields sit in a box under the search; on a phone they open from a button that says how
 * many are set, in a sheet from the bottom of the screen.
 */
export function StudentFilters({
  filter,
  onChange,
  found,
}: {
  filter: StudentFilter;
  onChange: (next: StudentFilter) => void;
  /** How many students the list holds now, for the sheet's button. */
  found: number | undefined;
}) {
  const roomy = useScreenFrom("tablet");
  const [open, setOpen] = useState(false);
  const count = filtersSet(filter);

  if (roomy) {
    return (
      <section aria-label={t("filters.title")} className="card [--card-p:1rem]">
        <Fields filter={filter} onChange={onChange} />
      </section>
    );
  }

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <div className="flex flex-wrap gap-2">
        <Dialog.Trigger asChild>
          <Button variant="secondary">
            <SlidersHorizontal aria-hidden className="size-5" strokeWidth={1.75} />
            {t("filters.title")}
            {count > 0 && (
              <span className="rounded-pill bg-primary px-2 text-xs text-on-primary">
                {formatCount(count)}
              </span>
            )}
          </Button>
        </Dialog.Trigger>
      </div>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-20 bg-scrim/60" />
        <Dialog.Content
          dir="rtl"
          aria-describedby={undefined}
          className="fixed inset-x-0 bottom-0 z-30 grid max-h-[90dvh] gap-4 overflow-y-auto rounded-t-card border-t border-line bg-surface-raised p-4 text-ink card-raised"
        >
          <div className="flex items-center justify-between gap-3">
            <Dialog.Title className="m-0 text-lg font-bold text-heading">
              {t("filters.title")}
            </Dialog.Title>
            {count > 0 && (
              <Button variant="secondary" onClick={() => onChange(NO_FILTER)}>
                {t("filters.clear")}
              </Button>
            )}
          </div>
          <Fields filter={filter} onChange={onChange} />
          <Dialog.Close asChild>
            <Button>
              {found === undefined
                ? t("common.close")
                : `${t("filters.show")} (${formatCount(found)})`}
            </Button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
