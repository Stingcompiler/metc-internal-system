import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import {
  amountError,
  amountProblems,
  amountRows,
  CHARGING,
  isGeneral,
  useYears,
} from "../api/college";
import type { Charging, Program, Tariff } from "../api/college";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

/** Tariff rows arrive one per currency; the screen shows one line per cohort. */
function byCohort(tariffs: Tariff[]): { cohort: Tariff["cohort_year"]; rows: Tariff[] }[] {
  const groups = new Map<number, { cohort: Tariff["cohort_year"]; rows: Tariff[] }>();
  for (const tariff of tariffs) {
    const group = groups.get(tariff.cohort_year.id) ?? { cohort: tariff.cohort_year, rows: [] };
    group.rows.push(tariff);
    groups.set(tariff.cohort_year.id, group);
  }
  return [...groups.values()];
}

export function ProgramDetailPage() {
  const id = Number(useParams().id);
  const created = Boolean((useLocation().state as { created?: boolean } | null)?.created);
  const queryClient = useQueryClient();
  const [cohort, setCohort] = useState("");
  const [amounts, setAmounts] = useState<Record<Charging, string>>({ SDG: "", USD: "" });
  const [problems, setProblems] = useState<Record<string, string>>({});

  const program = useQuery({
    queryKey: ["programs", "detail", id],
    queryFn: () => api<Program>(`/college/programs/${id}/`),
  });
  const tariffs = useQuery({
    queryKey: ["programs", "tariffs", id],
    queryFn: () => api<Tariff[]>(`/college/programs/${id}/tariffs/`),
  });
  const years = useYears();

  const save = useMutation({
    mutationFn: () =>
      api<Tariff[]>(`/college/programs/${id}/tariffs/`, {
        method: "POST",
        body: { cohort_year_id: Number(cohort), amounts: amountRows(amounts) },
      }),
    onSuccess: async () => {
      setAmounts({ SDG: "", USD: "" });
      setCohort("");
      await queryClient.invalidateQueries({ queryKey: ["programs", "tariffs", id] });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = { ...amountProblems(amounts) };
    if (!cohort) found.cohort = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      save.mutate();
    }
  }

  if (program.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (!program.data) {
    return (
      <>
        <Alert tone="danger">{t("programs.notFound")}</Alert>
        <Link to="/college/programs" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const cohorts = byCohort(tariffs.data ?? []);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">{program.data.name}</h1>
        {!program.data.is_active && <StatusBadge status="program.inactive" />}
      </div>
      <p className="m-0 text-base text-muted">
        {program.data.degree_label} · {program.data.department.name} ·{" "}
        {t("program.lastSemester")}: {formatCount(program.data.last_semester_no)}
      </p>
      {created && <Alert tone="success">{t("program.created")}</Alert>}

      <section
        aria-labelledby="program-tariffs"
        className="grid gap-2 rounded-control border border-line bg-surface p-4"
      >
        <h2 id="program-tariffs" className="m-0 text-lg font-semibold text-heading">
          {t("program.tariffs")}
        </h2>
        {tariffs.error && <Alert tone="danger">{tariffs.error.message}</Alert>}
        {tariffs.data && cohorts.length === 0 && (
          <p className="m-0 text-muted">{t("program.noTariff")}</p>
        )}
        <ul className="m-0 grid list-none gap-2 p-0">
          {cohorts.map(({ cohort: year, rows }) => (
            <li key={year.id} className="flex flex-wrap items-center justify-between gap-x-4">
              <span>
                {t("program.cohort")}{" "}
                <bdi dir="ltr" className="font-latin">
                  {year.name}
                </bdi>
              </span>
              <span className="flex flex-wrap gap-x-4 font-semibold">
                {rows.map((row) => (
                  <Money key={row.currency} amount={row.annual_amount} currency={row.currency} />
                ))}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <h2 className="m-0 text-lg font-semibold text-heading">{t("tariff.title")}</h2>
      <p className="m-0 text-sm text-muted">{t("tariff.note")}</p>
      {save.isSuccess && <Alert tone="success">{t("tariff.saved")}</Alert>}
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      {years.data?.length === 0 ? (
        <Alert tone="info">{t("tariff.noYears")}</Alert>
      ) : (
        <form
          onSubmit={submit}
          noValidate
          className="grid gap-4 rounded-control border border-line bg-surface p-4"
        >
          <SelectField
            id="tariff-cohort"
            label={t("tariff.cohort")}
            value={cohort}
            onChange={(event) => setCohort(event.target.value)}
            error={problems.cohort || failure?.fieldErrors.cohort_year_id?.[0]}
          >
            <option value="">{t("tariff.chooseCohort")}</option>
            {years.data?.map((year) => (
              <option key={year.id} value={year.id}>
                {year.name}
              </option>
            ))}
          </SelectField>
          {CHARGING.map((currency) => (
            <MoneyField
              key={currency}
              id={`tariff-${currency}`}
              label={t("tariff.amount")}
              currency={currency}
              value={amounts[currency]}
              onChange={(event) => setAmounts({ ...amounts, [currency]: event.target.value })}
              error={problems[currency] || amountError(failure, "amounts", currency)}
            />
          ))}
          <Button type="submit" busy={save.isPending}>
            {t("tariff.submit")}
          </Button>
        </form>
      )}
      <Link to="/college/programs" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
