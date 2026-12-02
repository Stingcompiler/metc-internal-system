import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import type { Term } from "../api/college";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";

/** The form opens with the dates on record; it is keyed by the term so they load once. */
function DatesForm({ yearId, term }: { yearId: number; term: Term }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [start, setStart] = useState(term.actual_start ?? "");
  const [cutoff, setCutoff] = useState(term.cutoff_date ?? "");

  const save = useMutation({
    mutationFn: () =>
      api<Term>(`/college/terms/${term.id}/dates/`, {
        method: "POST",
        body: { actual_start: start || null, cutoff_date: cutoff || null },
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      await navigate(`/college/years/${yearId}`, { replace: true });
    },
  });
  const failure = save.error instanceof ApiError ? save.error : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      <form
        onSubmit={submit}
        noValidate
        className="grid gap-4 rounded-control border border-line bg-surface p-4"
      >
        <Field
          id="term-start"
          label={t("year.start")}
          type="date"
          value={start}
          onChange={(event) => setStart(event.target.value)}
          error={failure?.fieldErrors.actual_start?.[0]}
        />
        <Field
          id="term-cutoff"
          label={t("year.cutoff")}
          hint={t("termDates.cutoffHint")}
          type="date"
          value={cutoff}
          onChange={(event) => setCutoff(event.target.value)}
          error={failure?.fieldErrors.cutoff_date?.[0]}
        />
        <Button type="submit" busy={save.isPending}>
          {t("termDates.submit")}
        </Button>
      </form>
    </>
  );
}

export function TermDatesPage() {
  const params = useParams();
  const yearId = Number(params.id);
  const years = useYears();
  const year = years.data?.find((candidate) => candidate.id === yearId);
  const term = year?.terms.find((candidate) => candidate.half === Number(params.half));

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("termDates.title")}
        {term && year && (
          <>
            {": "}
            {term.half_label}{" "}
            <bdi dir="ltr" className="font-latin">
              {year.name}
            </bdi>
          </>
        )}
      </h1>
      {years.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {years.data && !term && <Alert tone="danger">{t("years.notFound")}</Alert>}
      {term && <DatesForm key={term.id} yearId={yearId} term={term} />}
      <Link to={`/college/years/${yearId}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
