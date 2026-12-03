import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { useYearClosePreview, useYears } from "../api/college";
import type { YearClose } from "../api/college";
import { PERMIT_STATE } from "../api/permits";
import type { PermitState } from "../api/permits";
import { formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

function Listed({
  id,
  title,
  note,
  count,
  children,
}: {
  id: string;
  title: string;
  note: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {title}: <Latin>{count}</Latin>
      </h2>
      <p className="m-0 text-sm text-muted">{note}</p>
      {count > 0 && (
        <ul aria-labelledby={id} className="m-0 grid list-none gap-2 p-0">
          {children}
        </ul>
      )}
    </section>
  );
}

function Seen({ found }: { found: YearClose }) {
  return (
    <>
      <Listed
        id="close-permits"
        title={t("close.openPermits")}
        note={t("close.openPermitsNote")}
        count={found.open_permits.length}
      >
        {found.open_permits.map((permit) => (
          <li
            key={permit.id}
            className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2"
          >
            <span>
              <Link to={`/permits/${permit.id}`} className="text-link underline">
                {t("permit.title")} <Latin>{permit.number}</Latin>
              </Link>{" "}
              · {permit.student.name_ar} · <Latin>{permit.student.system_no}</Latin> ·{" "}
              {permit.department} · <Money amount={permit.total} currency={permit.currency} /> ·{" "}
              {formatDate(permit.expires_on)}
            </span>
            <StatusBadge status={PERMIT_STATE[permit.state as PermitState]} />
          </li>
        ))}
      </Listed>
      <Listed
        id="close-review"
        title={t("close.pendingReview")}
        note={t("close.shownNote")}
        count={found.pending_review.length}
      >
        {found.pending_review.map((row) => (
          <li key={row.id} className="border-t border-line pt-2">
            {row.student.name_ar} · <Latin>{row.student.system_no}</Latin> · {row.department} ·{" "}
            {t("promotion.semester")} <Latin>{row.semester_no}</Latin>
          </li>
        ))}
      </Listed>
      <Listed
        id="close-ahead"
        title={t("close.paidAhead")}
        note={t("close.shownNote")}
        count={found.paid_ahead.length}
      >
        {found.paid_ahead.map((charge) => (
          <li key={charge.id} className="border-t border-line pt-2">
            {charge.student.name_ar} · <Latin>{charge.student.system_no}</Latin> ·{" "}
            {charge.department} · {charge.fee_label} ·{" "}
            <Money amount={charge.paid} currency={charge.currency} />
          </li>
        ))}
      </Listed>
      <Listed
        id="close-suspend"
        title={t("close.toSuspend")}
        note={t("close.toSuspendNote")}
        count={found.to_suspend.length}
      >
        {found.to_suspend.map((row) => (
          <li key={row.enrollment_id} className="border-t border-line pt-2">
            <Link to={`/students/${row.student.id}`} className="text-link underline">
              {row.student.name_ar}
            </Link>{" "}
            · <Latin>{row.student.system_no}</Latin> · {row.department} ·{" "}
            <Money amount={row.year_net} currency={row.currency} />
          </li>
        ))}
      </Listed>
    </>
  );
}

export function YearClosePage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const year = useYears().data?.find((candidate) => candidate.id === id);
  const preview = useYearClosePreview(id);
  const [reference, setReference] = useState("");
  const [missing, setMissing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const close = useMutation({
    mutationFn: () =>
      api<YearClose>(`/college/years/${id}/close/`, { method: "POST", body: { reference } }),
    onSuccess: async (done) => {
      // The students it suspended changed too.
      void queryClient.invalidateQueries({ queryKey: ["students"] });
      await queryClient.invalidateQueries({ queryKey: ["years"] });
      const suspended = done.to_suspend.length > 0;
      await navigate(`/college/years/${id}`, { replace: true, state: { closed: true, suspended } });
    },
    onError: async () => {
      // A permit issued since the page opened: show what stops the close now.
      await queryClient.invalidateQueries({ queryKey: ["years", id, "close"] });
    },
  });
  const failure = close.error instanceof ApiError ? close.error : null;
  const blocked = (preview.data?.open_permits.length ?? 0) > 0;
  const suspends = (preview.data?.to_suspend.length ?? 0) > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    const empty = reference.trim() === "";
    setMissing(empty);
    if (!empty) {
      close.reset();
      setConfirming(true);
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">
        {t("close.title")}{" "}
        {year && (
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        )}
      </h1>
      <p className="m-0 text-base text-muted">{t("close.intro")}</p>

      {preview.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {preview.error && <Alert tone="danger">{preview.error.message}</Alert>}
      {preview.data && (
        <>
          <Seen found={preview.data} />
          {blocked ? (
            <Alert tone="warning">{t("close.blocked")}</Alert>
          ) : (
            <form onSubmit={submit} noValidate className={CARD}>
              <Field
                id="close-reference"
                label={t("close.reference")}
                hint={t("close.referenceHint")}
                maxLength={120}
                value={reference}
                onChange={(event) => setReference(event.target.value)}
                error={missing ? t("field.required") : failure?.fieldErrors.reference?.[0]}
              />
              <div>
                <Button type="submit" variant="danger">
                  {t("close.submit")}
                </Button>
              </div>
            </form>
          )}
        </>
      )}

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("close.submit")}
        description={
          suspends ? `${t("close.confirm")} ${t("close.confirmSuspend")}` : t("close.confirm")
        }
        confirmLabel={t("close.submit")}
        danger
        busy={close.isPending}
        error={failure && !failure.fieldErrors.reference ? failure.message : null}
        onConfirm={() => close.mutate()}
      />

      <Link to={`/college/years/${id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
