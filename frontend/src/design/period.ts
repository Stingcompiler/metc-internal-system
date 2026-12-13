/**
 * The periods a report is read over: a day, a week, a month, a year, or days chosen by
 * hand. The college's week starts on Saturday, and its year here is the calendar year;
 * the academic year is a filter of its own where a report has one.
 */
export type PeriodKind = "day" | "week" | "month" | "year" | "custom";
export type SteppedKind = Exclude<PeriodKind, "custom">;

export interface Period {
  kind: PeriodKind;
  from: string;
  to: string;
}

export const PERIOD_KINDS: readonly PeriodKind[] = ["day", "week", "month", "year", "custom"];

function parts(day: string): [number, number, number] {
  const [year, month, date] = day.split("-").map(Number);
  return [year ?? 0, (month ?? 1) - 1, date ?? 1];
}

function iso(year: number, month: number, date: number): string {
  // Through Date so that day 0 of a month, or month 12, lands on the real day.
  const day = new Date(year, month, date);
  const two = (value: number) => String(value).padStart(2, "0");
  return `${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}`;
}

/** Whether the words are a real day, written YYYY-MM-DD. */
export function isDay(day: string | null): day is string {
  if (!day || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  return iso(...parts(day)) === day;
}

/** The day, week, month or year that holds the given day. */
export function periodOf(kind: SteppedKind, day: string): Period {
  const [year, month, date] = parts(day);
  if (kind === "day") return { kind, from: day, to: day };
  if (kind === "week") {
    // Saturday is day 6 of the browser's week and the first of the college's.
    const since = (new Date(year, month, date).getDay() + 1) % 7;
    return { kind, from: iso(year, month, date - since), to: iso(year, month, date - since + 6) };
  }
  if (kind === "month") return { kind, from: iso(year, month, 1), to: iso(year, month + 1, 0) };
  return { kind, from: iso(year, 0, 1), to: iso(year, 11, 31) };
}

/** The period that many steps after this one, or before it: the next week, the last month. */
export function stepped(period: Period, steps: number): Period {
  const [year, month, date] = parts(period.from);
  switch (period.kind) {
    case "day":
      return periodOf("day", iso(year, month, date + steps));
    case "week":
      return periodOf("week", iso(year, month, date + 7 * steps));
    case "month":
      return periodOf("month", iso(year, month + steps, 1));
    case "year":
      return periodOf("year", iso(year + steps, 0, 1));
    default:
      return period;
  }
}

/** How many days the period covers, both ends counted. */
export function daysIn(period: Period): number {
  const day = (one: string) => Date.UTC(...parts(one));
  return Math.round((day(period.to) - day(period.from)) / 86_400_000) + 1;
}
