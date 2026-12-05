import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { useCertificateKinds } from "../api/certificates";
import { api, ApiError } from "../api/client";
import {
  amountError,
  amountProblems,
  amountRows,
  CHARGING,
  isGeneral,
  useYears,
} from "../api/college";
import type { Amount, Charging, Year } from "../api/college";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";

/** A fee of one amount in each currency, set for a year from a date onward. */
interface FlatFee {
  path: string;
  title: MessageKey;
  intro: MessageKey;
  label: MessageKey;
  hint?: MessageKey;
  submit: MessageKey;
  /** What the year page says when none is set; a fee every year has needs none. */
  none?: MessageKey;
  current: (year: Year) => Amount[];
  /** The word the year page is brought back with, if it says anything. */
  saved?: string;
  /** What else the fee is set for, sent with the amounts. */
  extra?: Record<string, unknown>;
  /** What the fee is for, under the title, when the year has more than one of it. */
  subject?: { label: MessageKey; value: string | undefined };
}

const REGISTRATION: FlatFee = {
  path: "registration-fee",
  title: "yearFee.title",
  intro: "yearFee.intro",
  label: "yearNew.fee",
  hint: "yearNew.feeHint",
  submit: "yearFee.submit",
  current: (year) => year.registration_fee,
};

const EXAM: FlatFee = {
  path: "exam-fee",
  title: "examFee.title",
  intro: "examFee.intro",
  label: "examFee.amount",
  submit: "examFee.submit",
  none: "examFee.none",
  current: (year) => year.exam_fee,
  saved: "examFeeSaved",
};

/** The amounts in force today, or what the year page says when there are none. */
export function FeeAmounts({ amounts, none }: { amounts: Amount[]; none?: MessageKey }) {
  if (amounts.length === 0 && none) {
    return <p className="m-0 text-muted">{t(none)}</p>;
  }
  return (
    <span className="flex flex-wrap gap-x-4">
      {amounts.map((row) => (
        <Money key={row.currency} amount={row.amount} currency={row.currency} />
      ))}
    </span>
  );
}

function FlatFeePage({ fee }: { fee: FlatFee }) {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const [typed, setTyped] = useState<Record<Charging, string>>({ SDG: "", USD: "" });
  const [from, setFrom] = useState("");
  const [problems, setProblems] = useState<Partial<Record<Charging, string>>>({});

  const save = useMutation({
    mutationFn: () =>
      api<Year>(`/college/years/${id}/${fee.path}/`, {
        method: "POST",
        body: { ...fee.extra, amounts: amountRows(typed), effective_from: from || null },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${id}`, {
        replace: true,
        state: fee.saved ? { [fee.saved]: true } : null,
      });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = amountProblems(typed);
    setProblems(found);
    if (Object.keys(found).length === 0) {
      save.mutate();
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t(fee.title)}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      {fee.subject?.value && (
        <p className="m-0 text-base">
          {t(fee.subject.label)}: {fee.subject.value}
        </p>
      )}
      <p className="m-0 text-base text-muted">{t(fee.intro)}</p>
      {year && (
        <div className="flex flex-wrap gap-x-4 text-base">
          <span className="text-muted">{t("yearFee.current")}:</span>
          <FeeAmounts amounts={fee.current(year)} none={fee.none} />
        </div>
      )}
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        {CHARGING.map((currency) => (
          <MoneyField
            key={currency}
            id={`fee-${currency}`}
            label={t(fee.label)}
            hint={fee.hint && t(fee.hint)}
            currency={currency}
            value={typed[currency]}
            onChange={(event) => setTyped({ ...typed, [currency]: event.target.value })}
            error={problems[currency] || amountError(failure, "amounts", currency)}
          />
        ))}
        <Field
          id="fee-from"
          label={t("yearFee.from")}
          hint={t("yearFee.fromHint")}
          type="date"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
          error={failure?.fieldErrors.effective_from?.[0]}
        />
        <Button type="submit" busy={save.isPending}>
          {t(fee.submit)}
        </Button>
      </form>
      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

export function YearFeePage() {
  return <FlatFeePage fee={REGISTRATION} />;
}

export function YearExamFeePage() {
  return <FlatFeePage fee={EXAM} />;
}

/** A kind of certificate's fee for a year: one amount in each currency, from a date onward. */
export function YearCertificateFeePage() {
  const kindId = Number(useParams().kind);
  const kind = useCertificateKinds().data?.find((candidate) => candidate.id === kindId);
  return (
    <FlatFeePage
      fee={{
        path: "certificate-fee",
        title: "certificateFee.title",
        intro: "certificateFee.intro",
        label: "certificateFee.amount",
        submit: "certificateFee.submit",
        none: "certificateFee.none",
        current: (year) =>
          year.certificate_fees.find((fee) => fee.certificate_kind === kindId)?.amounts ?? [],
        saved: "certificateFeeSaved",
        extra: { certificate_kind: kindId },
        subject: { label: "certificateFee.kind", value: kind?.name },
      }}
    />
  );
}
