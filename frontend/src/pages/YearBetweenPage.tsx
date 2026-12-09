import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { useBetweenYearsPreview, useYears } from "../api/college";
import type { ArrivalRow, BetweenYears } from "../api/college";
import { ACADEMIC_STATUS } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 card";

type Mode = "direct" | "review_first";
/** What the review decided for one student: on (or, at the program's end, left for review), repeat, or stop. */
type Choice = "on" | "repeat" | "suspend";

/** A student the server leaves out only because they reached the program's last semester. */
const AT_LAST = "LAST_SEMESTER";

/** Who they are, and the semester they studied last year. */
function Who({ row }: { row: ArrivalRow }) {
  return (
    <>
      <span>
        {row.student.name_ar} · <Latin>{row.student.system_no}</Latin> · {row.department} ·{" "}
        {row.program}
      </span>
      <span className="text-sm text-muted">
        {t("promotion.semester")} <Latin>{row.from_semester}</Latin>
      </span>
    </>
  );
}

function Group({
  id,
  title,
  rows,
  children,
}: {
  id: string;
  title: string;
  rows: ArrivalRow[];
  children: (row: ArrivalRow) => ReactNode;
}) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {title}: <Latin>{rows.length}</Latin>
      </h2>
      {rows.length > 0 && (
        <ul aria-labelledby={id} className="m-0 grid list-none gap-2 p-0">
          {rows.map((row) => (
            <li key={row.enrollment_id} className="grid gap-1 border-t border-line pt-2">
              <Who row={row} />
              {children(row)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The choice of one student in a review-first move. */
function ChoiceField({
  row,
  value,
  onChange,
}: {
  row: ArrivalRow;
  value: Choice;
  onChange: (choice: Choice) => void;
}) {
  const atLast = row.excluded === AT_LAST;
  return (
    <SelectField
      id={`between-choice-${row.enrollment_id}`}
      label={`${t("between.choice")}: ${row.student.name_ar}`}
      value={value}
      onChange={(event) => onChange(event.target.value as Choice)}
    >
      <option value="on">
        {atLast ? t("between.stay") : `${t("between.goOn")} ${row.to_semester}`}
      </option>
      <option value="repeat">{`${t("between.repeat")} ${row.repeat_semester}`}</option>
      <option value="suspend">{t("between.suspend")}</option>
    </SelectField>
  );
}

/** The new registration a run opened, with the academic decision written on it. */
function Registered({ row }: { row: ArrivalRow }) {
  if (!row.registration) {
    return null;
  }
  return (
    <span className="flex flex-wrap items-center gap-2 text-sm text-ink">
      <span>
        {t("between.registered")} <Latin>{row.registration.semester_no}</Latin>
      </span>
      <StatusBadge status={ACADEMIC_STATUS[row.registration.academic_decision ?? "approved"]} />
    </span>
  );
}

/** What the run did to every student of last year. */
function Outcome({ done }: { done: BetweenYears }) {
  return (
    <>
      <Alert tone="success">{t("between.done")}</Alert>
      <Group id="between-moved" title={t("between.moved")} rows={done.moves}>
        {(row) => <Registered row={row} />}
      </Group>
      <Group id="between-repeated" title={t("between.repeated")} rows={done.repeats}>
        {(row) => <Registered row={row} />}
      </Group>
      <Group id="between-suspended" title={t("between.suspended")} rows={done.suspended}>
        {() => null}
      </Group>
      <Group id="between-excluded" title={t("between.excluded")} rows={done.excluded}>
        {(row) => <span className="text-sm text-ink">{row.reason}</span>}
      </Group>
      <p className="m-0 text-base text-muted">
        {t("between.already")}: <Latin>{done.already}</Latin>
      </p>
    </>
  );
}

/** The two ways explained, the review's lists when it comes first, then the run. */
function MoveForm({
  yearId,
  preview,
  onDone,
}: {
  yearId: number;
  preview: BetweenYears;
  onDone: (done: BetweenYears) => void;
}) {
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode | null>(null);
  const [reference, setReference] = useState("");
  const [choices, setChoices] = useState<Record<number, Choice>>({});
  const [problems, setProblems] = useState<{ mode?: string; reference?: string }>({});
  const [confirming, setConfirming] = useState(false);
  const review = mode === "review_first";
  const atLast = preview.excluded.filter((row) => row.excluded === AT_LAST);
  const choosable = [...preview.moves, ...atLast];
  const choiceOf = (row: ArrivalRow): Choice => (review ? (choices[row.enrollment_id] ?? "on") : "on");
  const named = (choice: Choice) =>
    choosable.filter((row) => choiceOf(row) === choice).map((row) => row.enrollment_id);
  const repeat = named("repeat");
  const suspended = named("suspend");
  const moving = preview.moves.filter((row) => choiceOf(row) === "on").length;

  const run = useMutation({
    mutationFn: (body: { mode: Mode; reference: string; repeat: number[]; suspended: number[] }) =>
      api<BetweenYears>(`/college/years/${yearId}/promotion-between/`, {
        method: "POST",
        body,
      }),
    onSuccess: async (done) => {
      setConfirming(false);
      onDone(done);
      await queryClient.invalidateQueries({ queryKey: ["years", yearId] });
      await queryClient.invalidateQueries({ queryKey: ["students"] });
    },
    onError: (error) => {
      // A word on the reference belongs under its field, which the dialog would hide.
      if (error instanceof ApiError && error.fieldErrors.reference) {
        setConfirming(false);
      }
    },
  });
  const failure = run.error instanceof ApiError ? run.error : null;
  const referenceError = problems.reference || failure?.fieldErrors.reference?.[0];

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: typeof problems = {};
    if (mode === null) {
      found.mode = t("between.modeRequired");
    } else if (review && reference.trim() === "") {
      found.reference = t("between.referenceRequired");
    }
    setProblems(found);
    if (Object.keys(found).length === 0) {
      run.reset();
      setConfirming(true);
    }
  }

  function send() {
    if (mode === null) {
      return;
    }
    // Out of a review, every choice reads "on", so the lists go empty with the reference.
    run.mutate({ mode, reference: review ? reference.trim() : "", repeat, suspended });
  }

  return (
    <form noValidate onSubmit={submit} className="grid gap-4">
      <fieldset
        className="m-0 grid gap-2 border-0 p-0"
        aria-describedby={problems.mode ? "between-mode-error" : undefined}
      >
        <legend className="mb-1 p-0 text-sm font-semibold text-ink">{t("between.mode")}</legend>
        {(
          [
            ["direct", t("between.direct"), t("between.directHint")],
            ["review_first", t("between.review"), t("between.reviewHint")],
          ] as const
        ).map(([value, label, hint]) => (
          <label
            key={value}
            className="flex min-h-11 cursor-pointer items-start gap-3 rounded-control border border-field-border bg-surface p-3 has-checked:border-primary"
          >
            <input
              type="radio"
              name="between-mode"
              value={value}
              checked={mode === value}
              onChange={() => setMode(value)}
              className="mt-1 accent-primary"
            />
            <span className="grid gap-1">
              <span className="font-semibold">{label}</span>
              <span className="text-sm text-muted">{hint}</span>
            </span>
          </label>
        ))}
        {problems.mode && (
          <p id="between-mode-error" className="m-0 text-sm text-danger-text">
            {problems.mode}
          </p>
        )}
      </fieldset>

      {review && (
        <Field
          id="between-reference"
          label={t("between.reference")}
          hint={t("between.referenceHint")}
          maxLength={200}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={referenceError}
        />
      )}

      <Group id="between-moves" title={t("between.moves")} rows={preview.moves}>
        {(row) =>
          review ? (
            <ChoiceField
              row={row}
              value={choiceOf(row)}
              onChange={(choice) => setChoices({ ...choices, [row.enrollment_id]: choice })}
            />
          ) : (
            <span className="text-sm text-ink">
              {t("between.goOn")} <Latin>{row.to_semester}</Latin>
            </span>
          )
        }
      </Group>
      <Group id="between-excluded" title={t("between.excluded")} rows={preview.excluded}>
        {(row) => (
          <>
            <span className="text-sm text-ink">{row.reason}</span>
            {review && row.excluded === AT_LAST && (
              <ChoiceField
                row={row}
                value={choiceOf(row)}
                onChange={(choice) => setChoices({ ...choices, [row.enrollment_id]: choice })}
              />
            )}
          </>
        )}
      </Group>
      <p className="m-0 text-base text-muted">
        {t("between.already")}: <Latin>{preview.already}</Latin>
      </p>

      <div>
        <Button type="submit">{t("between.submit")}</Button>
      </div>

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("between.submit")}
        description={t(review ? "between.confirmReview" : "between.confirmDirect")}
        confirmLabel={t("between.submit")}
        busy={run.isPending}
        error={failure?.message}
        onConfirm={send}
      >
        <section aria-label={t("between.summary")}>
          <Facts>
            <Fact label={t("between.summaryMoving")}>
              <Latin>{moving}</Latin>
            </Fact>
            <Fact label={t("between.summaryRepeating")}>
              <Latin>{repeat.length}</Latin>
            </Fact>
            <Fact label={t("between.summarySuspended")}>
              <Latin>{suspended.length}</Latin>
            </Fact>
          </Facts>
        </section>
      </ConfirmDialog>
    </form>
  );
}

export function YearBetweenPage() {
  const id = Number(useParams().id);
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const preview = useBetweenYearsPreview(id);
  const [done, setDone] = useState<BetweenYears | null>(null);
  const shown = preview.data;
  const nobody =
    shown !== undefined &&
    shown.moves.length === 0 &&
    !shown.excluded.some((row) => row.excluded === AT_LAST);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("between.title")}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      <p className="m-0 text-base text-muted">{t("between.intro")}</p>

      {preview.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {preview.error && !done && <Alert tone="danger">{preview.error.message}</Alert>}

      {shown && !done && (
        <Facts>
          <Fact label={t("between.from")}>
            <Latin>{shown.source_year_name}</Latin>
          </Fact>
          <Fact label={t("between.into")}>
            <Latin>{shown.year_name}</Latin>
          </Fact>
        </Facts>
      )}

      {done && <Outcome done={done} />}
      {shown && !done && nobody && (
        <>
          <Alert tone="neutral">{t("between.nothing")}</Alert>
          <Group id="between-excluded" title={t("between.excluded")} rows={shown.excluded}>
            {(row) => <span className="text-sm text-ink">{row.reason}</span>}
          </Group>
          <p className="m-0 text-base text-muted">
            {t("between.already")}: <Latin>{shown.already}</Latin>
          </p>
        </>
      )}
      {shown && !done && !nobody && <MoveForm yearId={id} preview={shown} onDone={setDone} />}

      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
