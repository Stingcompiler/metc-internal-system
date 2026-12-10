import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral } from "../api/college";
import { fileKey } from "../api/students";
import type { Enrollment, Student } from "../api/students";
import { parseAmount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { TextAreaField } from "../ui/TextAreaField";
import { StudentFormPage } from "./StudentFormPage";

/** The statuses that still raise charges, so their tuition is corrected (as the server holds). */
export const TUITION_CORRECTABLE = new Set(["active", "frozen", "financially_suspended"]);

type Problems = Partial<Record<"tuition" | "reason", string>>;

function TuitionForm({ student, enrollment }: { student: Student; enrollment: Enrollment }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [tuition, setTuition] = useState("");
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const discounted = enrollment.entry_discount !== "0.00";

  const correct = useMutation({
    mutationFn: (amount: string) =>
      api<Student>(`/students/enrollments/${enrollment.id}/tuition/`, {
        method: "POST",
        body: { tuition_annual: amount, reason: reason.trim(), reference: reference.trim() },
      }),
    onSuccess: async (file) => {
      queryClient.setQueryData(fileKey(student.id), file);
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, {
        replace: true,
        state: { tuitionCorrected: true },
      });
    },
  });
  const failure = correct.error instanceof ApiError ? correct.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {};
    const amount = parseAmount(tuition);
    if (!tuition.trim()) found.tuition = t("field.required");
    else if (amount === null) found.tuition = t("money.invalid");
    else if (Number(amount) <= 0) found.tuition = t("admit.tuitionPositive");
    if (!reason.trim()) found.reason = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0 && amount !== null) {
      correct.mutate(amount);
    }
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form onSubmit={submit} noValidate className="grid gap-4 card">
        <p className="m-0 font-semibold">{enrollment.program.name}</p>
        <Facts>
          <Fact label={t("tuitionCorrection.now")}>
            <Money amount={enrollment.tuition_now_base} currency={enrollment.currency} />
          </Fact>
          {discounted && (
            <Fact label={t("enrollment.discount")}>
              <Money amount={enrollment.entry_discount} currency={enrollment.currency} />
            </Fact>
          )}
        </Facts>
        <MoneyField
          id="tuition-correct"
          label={t("tuitionCorrection.amount")}
          hint={t("tuitionCorrection.amountHint")}
          currency={enrollment.currency}
          value={tuition}
          onChange={(event) => setTuition(event.target.value)}
          error={problems.tuition || failure?.fieldErrors.tuition_annual?.[0]}
        />
        <TextAreaField
          id="tuition-reason"
          label={t("tuitionCorrection.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason || failure?.fieldErrors.reason?.[0]}
        />
        <Field
          id="tuition-reference"
          label={t("tuitionCorrection.reference")}
          hint={t("common.optional")}
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={failure?.fieldErrors.reference?.[0]}
        />
        <Alert tone="warning">{t("tuitionCorrection.charged")}</Alert>
        <Button type="submit" busy={correct.isPending}>
          {t("tuitionCorrection.submit")}
        </Button>
      </form>
    </>
  );
}

export function TuitionCorrectionPage() {
  const enrollmentId = Number(useParams().enrollmentId);
  return (
    <StudentFormPage title={t("tuitionCorrection.title")} intro={t("tuitionCorrection.intro")}>
      {(student) => {
        const enrollment = student.enrollments.find((entry) => entry.id === enrollmentId);
        if (!enrollment) {
          return <Alert tone="danger">{t("enrollment.notFound")}</Alert>;
        }
        if (!TUITION_CORRECTABLE.has(enrollment.admin_status ?? "active")) {
          return <Alert tone="warning">{t("tuitionCorrection.ended")}</Alert>;
        }
        return <TuitionForm key={enrollment.id} student={student} enrollment={enrollment} />;
      }}
    </StudentFormPage>
  );
}
