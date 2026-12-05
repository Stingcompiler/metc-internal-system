import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import {
  DELEGATION_STATE,
  delegationDiscountsPath,
  delegationsKey,
  useDelegableRegistrars,
  useDelegationUse,
} from "../api/discounts";
import type { DelegableRegistrar, DelegationUse } from "../api/discounts";
import { dayAfter, formatCount, formatDate, formatPercent, parsePercent } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

type Grant = {
  registrar_id: number;
  max_percent: string;
  valid_from: string;
  valid_to: string;
  reference: string;
};
type Problems = Partial<Record<keyof Grant, string>>;

function departmentsOf(registrar: DelegableRegistrar): string {
  return registrar.departments.length > 0
    ? registrar.departments.join(t("delegations.departmentSeparator"))
    : t("delegations.allDepartments");
}

/** What the server said about one field, or nothing. */
function fieldError(error: unknown, field: string): string | undefined {
  return error instanceof ApiError ? error.fieldErrors[field]?.[0] : undefined;
}

/** Academic affairs delegates one registrar, up to a ceiling, for some days, by a decision. */
function GrantForm() {
  const queryClient = useQueryClient();
  const registrars = useDelegableRegistrars();
  const [registrar, setRegistrar] = useState("");
  const [ceiling, setCeiling] = useState("");
  const [from, setFrom] = useState(dayAfter(0));
  const [to, setTo] = useState("");
  const [reference, setReference] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [granted, setGranted] = useState<Schemas["Delegation"] | null>(null);
  const grant = useMutation({
    mutationFn: (body: Grant) =>
      api<Schemas["Delegation"]>("/access/discount-delegations/", { method: "POST", body }),
    onSuccess: async (delegation) => {
      setGranted(delegation);
      setRegistrar("");
      setCeiling("");
      setTo("");
      setReference("");
      await queryClient.invalidateQueries({ queryKey: delegationsKey });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setGranted(null);
    const percent = parsePercent(ceiling);
    const found: Problems = {};
    if (!registrar) found.registrar_id = t("delegations.registrarRequired");
    if (!percent) found.max_percent = t("delegations.ceilingInvalid");
    if (!from) found.valid_from = t("delegations.dayRequired");
    if (!to) found.valid_to = t("delegations.dayRequired");
    else if (from && to < from) found.valid_to = t("delegations.periodInvalid");
    if (!reference.trim()) found.reference = t("delegations.referenceRequired");
    setProblems(found);
    if (Object.keys(found).length > 0 || !percent) {
      return;
    }
    grant.mutate({
      registrar_id: Number(registrar),
      max_percent: percent,
      valid_from: from,
      valid_to: to,
      reference: reference.trim(),
    });
  }

  const refused =
    grant.error && !(grant.error instanceof ApiError && Object.keys(grant.error.fieldErrors).length)
      ? grant.error.message
      : null;

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-labelledby="delegation-grant">
      <h2 id="delegation-grant" className="m-0 text-lg font-semibold text-heading">
        {t("delegations.grant")}
      </h2>
      {registrars.error && <Alert tone="danger">{registrars.error.message}</Alert>}
      <SelectField
        id="delegation-registrar"
        label={t("delegations.registrar")}
        className="max-w-md"
        value={registrar}
        onChange={(event) => setRegistrar(event.target.value)}
        error={problems.registrar_id ?? fieldError(grant.error, "registrar_id")}
      >
        <option value="">{t("delegations.chooseRegistrar")}</option>
        {registrars.data?.map((one) => (
          <option key={one.id} value={one.id}>
            {one.full_name} · {departmentsOf(one)}
          </option>
        ))}
      </SelectField>
      <Field
        id="delegation-ceiling"
        label={t("delegations.ceiling")}
        hint={t("delegations.ceilingHint")}
        inputMode="decimal"
        className="max-w-xs"
        value={ceiling}
        onChange={(event) => setCeiling(event.target.value)}
        error={problems.max_percent ?? fieldError(grant.error, "max_percent")}
      />
      <div className="flex flex-wrap gap-3">
        <Field
          id="delegation-from"
          type="date"
          label={t("delegations.from")}
          className="max-w-xs"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
          error={problems.valid_from ?? fieldError(grant.error, "valid_from")}
        />
        <Field
          id="delegation-to"
          type="date"
          label={t("delegations.to")}
          hint={t("delegations.toHint")}
          className="max-w-xs"
          value={to}
          onChange={(event) => setTo(event.target.value)}
          error={problems.valid_to ?? fieldError(grant.error, "valid_to")}
        />
      </div>
      <Field
        id="delegation-reference"
        label={t("delegations.reference")}
        className="max-w-md"
        maxLength={200}
        value={reference}
        onChange={(event) => setReference(event.target.value)}
        error={problems.reference ?? fieldError(grant.error, "reference")}
      />
      {refused && <Alert tone="danger">{refused}</Alert>}
      {granted && (
        <Alert tone="success">
          {t("delegations.granted")}
          {granted.registrar.full_name} {t("delegations.upTo")} {formatPercent(granted.max_percent)}
        </Alert>
      )}
      <Button type="submit" busy={grant.isPending} className="justify-self-start">
        {t("delegations.submit")}
      </Button>
    </form>
  );
}

/** One delegation: its terms, its use, and, while it can still be used, its withdrawal. */
function DelegationRow({ delegation }: { delegation: DelegationUse }) {
  const queryClient = useQueryClient();
  const [revoking, setRevoking] = useState(false);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const revoke = useMutation({
    mutationFn: (body: { reason: string }) =>
      api<Schemas["Delegation"]>(`/access/discount-delegations/${delegation.delegation}/revoke/`, {
        method: "POST",
        body,
      }),
    onSuccess: async () => {
      setRevoking(false);
      await queryClient.invalidateQueries({ queryKey: delegationsKey });
    },
  });
  const id = `delegation-${delegation.delegation}`;
  const open = delegation.state === "in_force" || delegation.state === "upcoming";

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = reason.trim() ? null : t("delegations.reasonRequired");
    setProblem(found);
    if (found) {
      return;
    }
    revoke.mutate({ reason: reason.trim() });
  }

  return (
    <li className="grid gap-2 border-t border-line pt-2" aria-labelledby={id}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span id={id} className="text-base font-semibold">
          {delegation.registrar_name} · {formatPercent(delegation.max_percent)}
        </span>
        <StatusBadge status={DELEGATION_STATE[delegation.state]} />
      </div>
      <span className="text-sm text-muted">
        {formatDate(delegation.valid_from)} – {formatDate(delegation.valid_to)} ·{" "}
        {delegation.reference} · {t("reports.grantedBy")}: {delegation.granted_by_name}
      </span>
      {delegation.revoked_at && (
        <span className="text-sm text-muted">
          {t("reports.revoked")} {formatDate(delegation.revoked_at)}: {delegation.revoke_reason}
        </span>
      )}
      <span className="text-base">
        {t("reports.discountCount")}:{" "}
        {delegation.used_count > 0 ? (
          <Link to={delegationDiscountsPath(delegation.delegation)} className="text-link">
            {formatCount(delegation.used_count)}
          </Link>
        ) : (
          formatCount(0)
        )}
      </span>
      {revoke.isSuccess && <Alert tone="success">{t("delegations.revoked")}</Alert>}
      {open && !revoking && (
        <Button
          variant="secondary"
          className="justify-self-start"
          aria-describedby={id}
          onClick={() => setRevoking(true)}
        >
          {t("delegations.revoke")}
        </Button>
      )}
      {open && revoking && (
        <form noValidate onSubmit={submit} className="grid gap-2" aria-labelledby={id}>
          <TextAreaField
            id={`${id}-reason`}
            label={t("delegations.revokeReason")}
            hint={t("delegations.revokeHint")}
            maxLength={300}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            error={problem ?? (revoke.error ? revoke.error.message : undefined)}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="danger" busy={revoke.isPending}>
              {t("delegations.revokeSubmit")}
            </Button>
            <Button variant="secondary" onClick={() => setRevoking(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      )}
    </li>
  );
}

function DelegationList() {
  const delegations = useDelegationUse(false);
  const rows = delegations.data?.delegations ?? [];
  return (
    <section aria-labelledby="delegation-list" className={CARD}>
      <h2 id="delegation-list" className="m-0 text-lg font-semibold text-heading">
        {t("delegations.list")}
      </h2>
      {delegations.error && <Alert tone="danger">{delegations.error.message}</Alert>}
      {delegations.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {delegations.data && rows.length === 0 && (
        <p className="m-0 text-muted">{t("delegations.none")}</p>
      )}
      {rows.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-labelledby="delegation-list">
          {rows.map((one) => (
            <DelegationRow key={one.delegation} delegation={one} />
          ))}
        </ul>
      )}
    </section>
  );
}

/** Academic affairs' delegations to reduce tuition: granted here, withdrawn here. */
export function DelegationsPage() {
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("delegations.title")}</h1>
      <p className="m-0 text-muted">{t("delegations.intro")}</p>
      <GrantForm />
      <DelegationList />
    </>
  );
}
