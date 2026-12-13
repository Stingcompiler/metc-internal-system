import { useSearchParams } from "react-router";

import { dayAfter, formatDate } from "../design/format";
import { PERIOD_KINDS, isDay, periodOf, stepped } from "../design/period";
import type { Period, PeriodKind } from "../design/period";
import { t } from "../i18n";
import { Button } from "./Button";
import { Field } from "./Field";
import { SelectField } from "./SelectField";

function isKind(words: string | null): words is PeriodKind {
  return PERIOD_KINDS.includes(words as PeriodKind);
}

/**
 * The period a report is read over, kept in the page's address so that the way back from
 * a document, and a link sent to a colleague, open the same days. Without one it is today.
 */
export function usePeriod(): [Period, (next: Period) => void] {
  const [params, setParams] = useSearchParams();
  const kind = params.get("period");
  const from = params.get("from");
  const to = params.get("to");
  const period: Period =
    isKind(kind) && isDay(from) && isDay(to) && from <= to
      ? { kind, from, to }
      : periodOf("day", dayAfter(0));
  const change = (next: Period) => {
    const kept = new URLSearchParams(params);
    kept.set("period", next.kind);
    kept.set("from", next.from);
    kept.set("to", next.to);
    setParams(kept, { replace: true });
  };
  return [period, change];
}

/** The days of a period in words: one day, or its first and last. */
export function periodDays(period: { from: string; to: string }): string {
  return period.from === period.to
    ? formatDate(period.from)
    : `${formatDate(period.from)} – ${formatDate(period.to)}`;
}

interface PeriodPickerProps {
  /** Starts the ids of its fields, so two pickers never share one. */
  id: string;
  period: Period;
  onChange: (next: Period) => void;
}

/**
 * A day, a week, a month, a year, or days chosen by hand. Choosing a kind opens the one
 * that holds today; the two buttons step to the one before and the one after.
 */
export function PeriodPicker({ id, period, onChange }: PeriodPickerProps) {
  const { kind } = period;
  const choose = (chosen: PeriodKind) =>
    onChange(chosen === "custom" ? { ...period, kind: chosen } : periodOf(chosen, dayAfter(0)));
  // Days by hand never end before they start: the other end follows the one moved.
  const setFrom = (from: string) =>
    isDay(from) && onChange({ kind: "custom", from, to: period.to < from ? from : period.to });
  const setTo = (to: string) =>
    isDay(to) && onChange({ kind: "custom", from: period.from > to ? to : period.from, to });

  return (
    <div role="group" aria-label={t("period.label")} className="flex flex-wrap items-end gap-3" data-print="hide">
      <SelectField
        id={`${id}-kind`}
        label={t("period.label")}
        className="max-w-xs"
        value={period.kind}
        onChange={(event) => isKind(event.target.value) && choose(event.target.value)}
      >
        {PERIOD_KINDS.map((one) => (
          <option key={one} value={one}>
            {t(`period.${one}`)}
          </option>
        ))}
      </SelectField>
      {kind === "custom" ? (
        <>
          <Field
            id={`${id}-from`}
            type="date"
            label={t("reports.from")}
            className="max-w-xs"
            value={period.from}
            max={period.to}
            onChange={(event) => setFrom(event.target.value)}
          />
          <Field
            id={`${id}-to`}
            type="date"
            label={t("reports.to")}
            className="max-w-xs"
            value={period.to}
            min={period.from}
            onChange={(event) => setTo(event.target.value)}
          />
        </>
      ) : (
        <>
          <Button variant="secondary" onClick={() => onChange(stepped(period, -1))}>
            {t(`period.before.${kind}`)}
          </Button>
          <Button variant="secondary" onClick={() => onChange(stepped(period, 1))}>
            {t(`period.after.${kind}`)}
          </Button>
        </>
      )}
    </div>
  );
}
