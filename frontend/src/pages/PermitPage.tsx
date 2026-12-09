import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import { PERMIT_STATE, permitKey, useAttemptKey, usePermit } from "../api/permits";
import { usePermitReceipt } from "../api/receipts";
import type { Permit } from "../api/permits";
import { dayAfter, formatDate, formatDateTime, parseAmount } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 card";

/** A replacement is given a week to be collected unless the registrar says otherwise. */
const DAYS_TO_COLLECT = 7;

/**
 * Permits whose collection clears the student or approves a request. They ask for all of it,
 * and the server refuses a replacement for less.
 */
const IN_FULL: readonly Permit["kind"][] = ["freeze", "withdrawal", "settlement", "certificate"];

interface ReplaceProblems {
  reason?: string;
  amount?: string;
  expires?: string;
}

/**
 * A new permit in place of this one: for an instalment, a discount since it was issued, or a
 * last day gone by. The original stays, replaced, with why.
 */
function ReplacePermit({ permit }: { permit: Permit }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState("");
  const [expiresOn, setExpiresOn] = useState(dayAfter(DAYS_TO_COLLECT));
  const [problems, setProblems] = useState<ReplaceProblems>({});
  const replace = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<Permit>(`/permits/${permit.id}/replace/`, { method: "POST", body }),
    onSuccess: async (replacement) => {
      queryClient.setQueryData(permitKey(replacement.id), replacement);
      await queryClient.invalidateQueries({ queryKey: ["permits"] });
      setOpen(false);
      await navigate(`/permits/${replacement.id}`, { state: { replaced: true } });
    },
  });
  const inFull = IN_FULL.includes(permit.kind);
  const failure = replace.error instanceof ApiError ? replace.error : null;
  const onField = Boolean(
    failure?.fieldErrors.reason || failure?.fieldErrors.amount || failure?.fieldErrors.expires_on,
  );

  function confirm() {
    const typed = inFull ? "" : amount.trim();
    const parsed = typed ? parseAmount(typed) : null;
    const found: ReplaceProblems = {};
    if (!reason.trim()) found.reason = t("field.required");
    if (typed && parsed === null) found.amount = t("money.invalid");
    if (!expiresOn) found.expires = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      replace.mutate({
        reason: reason.trim(),
        expires_on: expiresOn,
        amount: parsed,
        attempt_key: attemptKey,
      });
    }
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        {t("permit.replace")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`${t("permit.replace")} ${permit.number}`}
        description={t("permit.replaceDescription")}
        confirmLabel={t("permit.replace")}
        busy={replace.isPending}
        error={failure && !onField ? failure.message : null}
        onConfirm={confirm}
      >
        <TextAreaField
          id="permit-replace-reason"
          label={t("permit.replaceReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problems.reason ?? failure?.fieldErrors.reason?.[0]}
        />
        {inFull ? (
          <p className="m-0 text-sm text-muted">{t("permit.replaceInFull")}</p>
        ) : (
          <MoneyField
            id="permit-replace-amount"
            label={`${t("issue.amount")} (${t("common.optional")})`}
            currency={permit.currency}
            hint={t("permit.replaceAmountHint")}
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            error={problems.amount ?? failure?.fieldErrors.amount?.[0]}
          />
        )}
        <Field
          id="permit-replace-expires"
          type="date"
          label={t("issue.expiresOn")}
          min={dayAfter(0)}
          value={expiresOn}
          onChange={(event) => setExpiresOn(event.target.value)}
          error={problems.expires ?? failure?.fieldErrors.expires_on?.[0]}
        />
      </ConfirmDialog>
    </>
  );
}

function CancelPermit({ permit }: { permit: Permit }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const cancel = useMutation({
    mutationFn: () =>
      api<Permit>(`/permits/${permit.id}/cancel/`, { method: "POST", body: { reason } }),
    onSuccess: async (after) => {
      queryClient.setQueryData(permitKey(after.id), after);
      await queryClient.invalidateQueries({ queryKey: ["permits", "list"] });
      setOpen(false);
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
        {t("permit.cancel")}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`${t("permit.cancel")} ${permit.number}`}
        description={t("permit.cancelDescription")}
        confirmLabel={t("permit.cancel")}
        danger
        busy={cancel.isPending}
        error={failure && !failure.fieldErrors.reason ? failure.message : null}
        onConfirm={confirm}
      >
        <TextAreaField
          id="permit-cancel-reason"
          label={t("permit.cancelReason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={missing ? t("field.required") : failure?.fieldErrors.reason?.[0]}
        />
      </ConfirmDialog>
    </>
  );
}

/** The receipt a collected permit was paid by, for those who collect. */
function PaidBy({ permitId }: { permitId: number }) {
  const receipt = usePermitReceipt(permitId, true);
  if (!receipt.data) {
    return null;
  }
  return (
    <Link to={`/receipts/${receipt.data.id}`} className="text-base text-link">
      {t("receipt.title")} <Latin>{receipt.data.number}</Latin>
    </Link>
  );
}

export function PermitPage() {
  const id = Number(useParams().id);
  const { issued, replaced } = useArrival<"issued" | "replaced">();
  const { can } = usePermissions();
  const permit = usePermit(id);

  if (permit.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (permit.error) {
    // A permit of another department is answered as if it were not there.
    const missing = permit.error instanceof ApiError && permit.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("permit.notFound") : permit.error.message}</Alert>
        <Link to="/permits" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const found = permit.data;
  const open = found.state === "issued" || found.state === "expired";
  // A withdrawal or freeze permit goes with its request, and is cancelled with it from the file.
  const ofRequest = found.kind === "withdrawal" || found.kind === "freeze";

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("permit.title")} <Latin>{found.number}</Latin>
        </h1>
        <StatusBadge status={PERMIT_STATE[found.state]} />
      </div>
      {issued && <Alert tone="success">{t("permit.issuedDone")}</Alert>}
      {replaced && <Alert tone="success">{t("permit.replacedDone")}</Alert>}
      {found.state === "expired" && <Alert tone="warning">{t("permit.expiredHint")}</Alert>}
      {found.replaced_by && (
        <Alert tone="info">
          {t("permit.replacedHint")}{" "}
          <Link to={`/permits/${found.replaced_by.id}`} className="text-link">
            {t("permit.replacement")} <Latin>{found.replaced_by.number}</Latin>
          </Link>
        </Alert>
      )}

      <section aria-labelledby="permit-facts" className={CARD}>
        <h2 id="permit-facts" className="m-0 text-lg font-semibold text-heading">
          {t("permit.details")}
        </h2>
        <Facts>
          <Fact label={t("permit.student")}>
            <Link to={`/students/${found.student.id}`} className="text-link">
              {found.student.name_ar}
            </Link>{" "}
            · <Latin>{found.student.system_no}</Latin>
          </Fact>
          <Fact label={t("enrollment.program")}>
            {found.program_name} · {found.department_name}
          </Fact>
          <Fact label={t("permit.total")}>
            <span className="text-amount">
              <Money amount={found.total} currency={found.currency} />
            </span>
          </Fact>
          <Fact label={t("permit.expiresOn")}>{formatDate(found.expires_on)}</Fact>
          <Fact label={t("permit.issuedBy")}>{found.issued_by}</Fact>
          <Fact label={t("permit.issuedAt")}>{formatDateTime(found.issued_at)}</Fact>
          {found.replaces && (
            <Fact label={t("permit.replaces")}>
              <Link to={`/permits/${found.replaces.id}`} className="text-link">
                <Latin>{found.replaces.number}</Latin>
              </Link>
            </Fact>
          )}
          {(found.state === "cancelled" || found.state === "replaced") && (
            <>
              <Fact
                label={t(
                  found.state === "replaced" ? "permit.replaceReason" : "permit.cancelReason",
                )}
              >
                {found.cancel_reason}
              </Fact>
              <Fact
                label={t(found.state === "replaced" ? "permit.replacedBy" : "permit.cancelledBy")}
              >
                {found.cancelled_by}
                {found.cancelled_at && <> · {formatDateTime(found.cancelled_at)}</>}
              </Fact>
            </>
          )}
        </Facts>
      </section>

      <section aria-labelledby="permit-lines" className={CARD}>
        <h2 id="permit-lines" className="m-0 text-lg font-semibold text-heading">
          {t("permit.lines")}
        </h2>
        <ul className="m-0 grid list-none gap-2 p-0">
          {found.lines.map((line) => (
            <li
              key={line.charge_id}
              className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-line pt-2"
            >
              <span>
                {line.fee_label} · {line.term.half_label} <Latin>{line.term.year_name}</Latin>
              </span>
              <Money amount={line.amount} currency={found.currency} />
            </li>
          ))}
        </ul>
      </section>

      {found.state === "issued" && can("payments.collect") && (
        <ButtonLink
          to={`/permits/${found.id}/collect`} variant="primary"
        >
          {t("permit.collect")}
        </ButtonLink>
      )}
      {found.state === "collected" && can("payments.collect") && <PaidBy permitId={found.id} />}
      {open && can("students.write") && (
        <div className="flex flex-wrap gap-2">
          <ReplacePermit permit={found} />
          {!ofRequest && <CancelPermit permit={found} />}
        </div>
      )}
      {open && ofRequest && (
        <Alert tone="info">
          {t("permit.ofRequest")}{" "}
          <Link to={`/students/${found.student.id}`} className="text-link">
            {t("permit.openFile")}
          </Link>
        </Alert>
      )}

      <Link to="/permits" className="text-base text-link">
        {t("permits.title")}
      </Link>
    </>
  );
}
