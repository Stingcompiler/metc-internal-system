import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import { DECISION_STATE } from "../api/decisions";
import type { StatusDecision } from "../api/decisions";
import { PERMIT_STATE } from "../api/permits";
import type { PermitState } from "../api/permits";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";

const ACTION =
  "inline-flex min-h-11 items-center rounded-control border border-field-border bg-surface px-4 text-base font-semibold text-ink no-underline";

/** Cancels a request still waiting for its permit to be collected, on a written reason. */
function CancelRequest({ decision }: { decision: StatusDecision }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const cancel = useMutation({
    mutationFn: () =>
      api<StatusDecision>(`/students/decisions/${decision.id}/cancel/`, {
        method: "POST",
        body: { reason },
      }),
    onSuccess: async () => {
      setOpen(false);
      // The request, its permit and the charge it raised all changed.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["students"] }),
        queryClient.invalidateQueries({ queryKey: ["permits", "list"] }),
      ]);
    },
  });
  const failure = cancel.error instanceof ApiError ? cancel.error : null;

  function confirm() {
    const empty = reason.trim() === "";
    setMissing(empty);
    if (!empty) {
      cancel.mutate();
    }
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        {t("decisions.cancel")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`${t("decisions.cancel")}: ${decision.kind_label}`}
        description={t("decisions.cancelDescription")}
        confirmLabel={t("decisions.cancel")}
        danger
        busy={cancel.isPending}
        error={failure && !failure.fieldErrors.reason ? failure.message : null}
        onConfirm={confirm}
      >
        <TextAreaField
          id={`decision-${decision.id}-cancel-reason`}
          label={t("decisions.cancelReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={missing ? t("field.required") : failure?.fieldErrors.reason?.[0]}
        />
      </ConfirmDialog>
    </>
  );
}

interface DecisionRowProps {
  decision: StatusDecision;
  writes: boolean;
}

/** One decision: what it is, why, who asked, and what it waits on or how it ended. */
export function DecisionRow({ decision, writes }: DecisionRowProps) {
  const waiting = decision.state === "awaiting_payment";
  const headingId = `decision-${decision.id}`;

  return (
    <article aria-labelledby={headingId} className="grid gap-2 border-t border-line pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 id={headingId} className="m-0 text-base font-semibold text-heading">
          {decision.kind_label}
        </h4>
        <StatusBadge status={DECISION_STATE[decision.state]} />
      </div>
      {/* A blank choice comes labelled with a dash: whether it is set is read from its value. */}
      <Facts>
        {decision.cause && <Fact label={t("withdraw.cause")}>{decision.cause_label}</Fact>}
        {decision.term && (
          <Fact label={t("decisions.term")}>
            {decision.term.half_label} <Latin>{decision.term.year_name}</Latin>
          </Fact>
        )}
        {decision.timing && (
          <Fact label={t("decisions.timing")}>{decision.timing_label}</Fact>
        )}
        <Fact label={t("decisions.reason")}>{decision.reason}</Fact>
        {decision.reference && (
          <Fact label={t("decisions.reference")}>{decision.reference}</Fact>
        )}
        <Fact label={t("decisions.requestedBy")}>
          {decision.requested_by.full_name}
          {decision.requested_at && <> · {formatDateTime(decision.requested_at)}</>}
        </Fact>
        {decision.approved_at && (
          <Fact label={t("decisions.approvedAt")}>{formatDateTime(decision.approved_at)}</Fact>
        )}
        {decision.state === "cancelled" && (
          <>
            <Fact label={t("decisions.cancelReason")}>{decision.cancel_reason}</Fact>
            <Fact label={t("decisions.cancelledBy")}>
              {decision.cancelled_by?.full_name}
              {decision.cancelled_at && <> · {formatDateTime(decision.cancelled_at)}</>}
            </Fact>
          </>
        )}
      </Facts>
      {decision.permits.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("decisions.permits")}>
          {decision.permits.map((permit) => (
            <li key={permit.id}>
              <Link
                to={`/permits/${permit.id}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface p-3 text-ink no-underline"
              >
                <span className="font-semibold">
                  {t("permit.title")} <Latin>{permit.number}</Latin>
                </span>
                <span className="flex flex-wrap items-center gap-2">
                  <Money amount={permit.total} currency={permit.currency} />
                  <StatusBadge status={PERMIT_STATE[permit.state as PermitState]} />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {waiting && <p className="m-0 text-sm text-muted">{t("decisions.waiting")}</p>}
      {waiting && writes && (
        <div className="flex flex-wrap gap-2">
          <CancelRequest decision={decision} />
        </div>
      )}
    </article>
  );
}

interface DecisionActionsProps {
  forms: string;
  admin: string | undefined;
  pending: boolean;
}

/** The requests an enrollment in this state may take. None while one is still waiting. */
export function DecisionActions({ forms, admin, pending }: DecisionActionsProps) {
  if (pending) {
    return null;
  }
  const links: { to: string; label: string }[] = [];
  if (admin === "active" || admin === "frozen" || admin === "financially_suspended") {
    links.push({ to: `${forms}/withdrawal`, label: t("decisions.withdraw") });
  }
  if (admin === "active") {
    links.push({ to: `${forms}/freeze`, label: t("decisions.freeze") });
    links.push({ to: `${forms}/graduate`, label: t("decisions.graduate") });
    links.push({ to: `${forms}/transfer`, label: t("decisions.transfer") });
  }
  if (admin === "frozen") {
    links.push({ to: `${forms}/unfreeze`, label: t("decisions.unfreeze") });
  }
  if (admin === "financially_suspended") {
    links.push({ to: `${forms}/unsuspend`, label: t("decisions.unsuspend") });
  }
  if (admin === "withdrawn") {
    links.push({ to: `${forms}/return`, label: t("decisions.return") });
  }
  if (links.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-wrap gap-2">
      {links.map((link) => (
        <Link key={link.to} to={link.to} className={ACTION}>
          {link.label}
        </Link>
      ))}
    </div>
  );
}

interface DecisionListProps {
  decisions: StatusDecision[] | undefined;
  error: Error | null;
  writes: boolean;
}

export function DecisionList({ decisions, error, writes }: DecisionListProps) {
  if (error) {
    return <Alert tone="danger">{error.message}</Alert>;
  }
  if (!decisions) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (decisions.length === 0) {
    return <p className="m-0 text-muted">{t("decisions.none")}</p>;
  }
  return (
    <div className="grid gap-3">
      {decisions.map((decision) => (
        <DecisionRow key={decision.id} decision={decision} writes={writes} />
      ))}
    </div>
  );
}
