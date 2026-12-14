import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { isGeneral } from "../api/college";
import { formatCount } from "../design/format";
import type { StatusKey } from "../design/status";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { FileField } from "../ui/FileField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { TextAreaField } from "../ui/TextAreaField";
import { CARD, CELL } from "./registryParts";

type Outcome = Schemas["SemesterOutcome"];
type Line = Schemas["SemesterLine"];

const LINE_STATE: Record<Line["state"], StatusKey> = {
  correct: "semesterLine.correct",
  same: "semesterLine.same",
  blank: "semesterLine.blank",
  problem: "semesterLine.problem",
};

type Problems = Partial<Record<"file" | "reason" | "reference", string>>;

function Lines({ lines }: { lines: Line[] }) {
  return (
    <TableScroll label={t("semesterFile.lines")}>
      <table className="w-full border-collapse text-base">
        <caption className="sr-only">{t("semesterFile.lines")}</caption>
        <thead>
          <tr className="text-sm text-muted">
            <th scope="col" className={CELL}>{t("rosters.line")}</th>
            <th scope="col" className={CELL}>{t("student.universityNo")}</th>
            <th scope="col" className={CELL}>{t("student.nameAr")}</th>
            <th scope="col" className={CELL}>{t("rosters.semester")}</th>
            <th scope="col" className={CELL}>{t("semesterFile.cancels")}</th>
            <th scope="col" className={CELL}>{t("semesterFile.restores")}</th>
            <th scope="col" className={CELL}>{t("rosters.found")}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => (
            <tr key={line.row_no}>
              <th scope="row" className={`${CELL} font-normal`}>
                <Latin>{line.row_no}</Latin>
              </th>
              <td className={CELL}>
                <Latin>{line.university_no}</Latin>
              </td>
              <td className={CELL}>
                {line.student_id !== null ? (
                  <Link to={`/students/${line.student_id}`} className="text-link">
                    {line.name_ar}
                  </Link>
                ) : (
                  t("semesterFile.unknown")
                )}
              </td>
              <td className={CELL}>
                <Latin>{line.semester}</Latin>
              </td>
              <td className={CELL}>{formatCount(line.cancels)}</td>
              <td className={CELL}>{formatCount(line.restores)}</td>
              <td className={CELL}>
                <span className="grid justify-items-start gap-1">
                  <StatusBadge status={LINE_STATE[line.state]} />
                  {line.problem && <span className="text-sm">{line.problem.message}</span>}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

/** The current semester of many old students, from one file: read first, then corrected. */
export function SemesterCorrectionsPage() {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [seen, setSeen] = useState<Outcome | null>(null);
  const [confirming, setConfirming] = useState(false);

  const send = useMutation({
    mutationFn: (confirm: boolean) => {
      const form = new FormData();
      if (file) form.append("file", file);
      form.append("reason", reason.trim());
      form.append("reference", reference.trim());
      if (confirm) form.append("confirm", "true");
      return api<Outcome>("/rosters/semester-corrections/", { method: "POST", body: form });
    },
    onSuccess: (outcome) => {
      setSeen(outcome);
      if (outcome.done) void queryClient.invalidateQueries({ queryKey: ["students"] });
    },
    onError: () => setSeen(null),
  });
  const failure = send.error instanceof ApiError ? send.error : null;
  const fieldError = (name: "file" | "reason" | "reference") =>
    problems[name] || failure?.fieldErrors[name]?.[0];

  // What was read answers for the file and the words as they were: a change reads again.
  function changed() {
    setSeen(null);
    send.reset();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    if (!file) found.file = t("field.required");
    if (!reason.trim()) found.reason = t("field.required");
    if (!reference.trim()) found.reference = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) send.mutate(false);
  }

  const ready = seen !== null && !seen.done && seen.problems === 0 && seen.to_correct > 0;

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("semesterFile.title")}
      </h1>
      <p className="m-0 text-base text-muted">{t("semesterFile.intro")}</p>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className={CARD}>
        <FileField
          id="semester-file"
          accept=".xlsx"
          label={t("semesterFile.file")}
          hint={t("semesterFile.fileHint")}
          file={file}
          onChange={(chosen) => {
            setFile(chosen);
            changed();
          }}
          error={fieldError("file")}
        />
        <TextAreaField
          id="semester-file-reason"
          label={t("pastTerms.reason")}
          hint={t("pastTerms.reasonHint")}
          value={reason}
          maxLength={300}
          onChange={(event) => {
            setReason(event.target.value);
            changed();
          }}
          error={fieldError("reason")}
        />
        <Field
          id="semester-file-reference"
          label={t("pastTerms.reference")}
          hint={t("pastTerms.referenceHint")}
          value={reference}
          maxLength={200}
          onChange={(event) => {
            setReference(event.target.value);
            changed();
          }}
          error={fieldError("reference")}
        />
        <div>
          <Button type="submit" variant="secondary" busy={send.isPending && !confirming}>
            {t("semesterFile.read")}
          </Button>
        </div>
      </form>
      {seen && (
        <section aria-labelledby="semester-file-seen" className={CARD}>
          <h2 id="semester-file-seen" className="m-0 text-lg font-semibold text-heading">
            {t(seen.done ? "semesterFile.doneTitle" : "semesterFile.seen")}
          </h2>
          {seen.done && <Alert tone="success">{t("semesterFile.done")}</Alert>}
          {!seen.done && seen.problems > 0 && (
            <Alert tone="danger">{t("semesterFile.hasProblems")}</Alert>
          )}
          {!seen.done && seen.problems === 0 && seen.to_correct === 0 && (
            <Alert tone="info">{t("semesterFile.nothing")}</Alert>
          )}
          <Facts>
            <Fact label={t("semesterFile.rows")}>{formatCount(seen.rows)}</Fact>
            <Fact label={t(seen.done ? "semesterFile.corrected" : "semesterFile.toCorrect")}>
              {formatCount(seen.to_correct)}
            </Fact>
            <Fact label={t("semesterFile.termsCancelled")}>
              {formatCount(seen.terms_cancelled)}
            </Fact>
            <Fact label={t("semesterFile.termsRestored")}>
              {formatCount(seen.terms_restored)}
            </Fact>
            <Fact label={t("semesterFile.same")}>{formatCount(seen.same)}</Fact>
            <Fact label={t("semesterFile.blank")}>{formatCount(seen.blank)}</Fact>
            <Fact label={t("semesterFile.problems")}>{formatCount(seen.problems)}</Fact>
          </Facts>
          {ready && (
            <div>
              <Button onClick={() => setConfirming(true)} busy={send.isPending}>
                {t("semesterFile.confirm")}
              </Button>
            </div>
          )}
          <Lines lines={seen.lines} />
        </section>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("semesterFile.confirm")}
        description={t("semesterFile.confirmText")}
        confirmLabel={t("semesterFile.confirm")}
        onConfirm={() => {
          setConfirming(false);
          send.mutate(true);
        }}
      />
      <Link to="/rosters" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
