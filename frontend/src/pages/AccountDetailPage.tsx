import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { AccountBadges } from "../ui/AccountBadges";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { CopyField } from "../ui/CopyField";
import { Pager } from "../ui/Pager";
import { TextAreaField } from "../ui/TextAreaField";
import { useArrival } from "../ui/useArrival";

type Assignment = Schemas["Assignment"];

function messageOf(error: unknown): string | null {
  return error instanceof ApiError ? error.message : null;
}

/** The link carries the code after "#", which a browser never sends to a server. */
function setupLink(email: string, code: string): string {
  const fragment = new URLSearchParams({ email, code }).toString();
  return `${window.location.origin}/set-password#${fragment}`;
}

export function AccountDetailPage() {
  const { id } = useParams();
  const me = useAccount();
  const { can } = usePermissions();
  const queryClient = useQueryClient();
  const { created, granted } = useArrival<"created" | "granted">();

  const account = useQuery({
    queryKey: ["accounts", "detail", id],
    queryFn: () => api<Schemas["StaffAccount"]>(`/identity/users/${id}/`),
  });
  const assignments = usePagedList<Assignment>(
    ["assignments", "of", id],
    "/access/assignments/",
    { user: String(id), open: "true" },
  );

  const [codeOpen, setCodeOpen] = useState(false);
  const [deactivating, setDeactivating] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [revoking, setRevoking] = useState<Assignment | null>(null);
  const [reason, setReason] = useState("");
  const [reasonMissing, setReasonMissing] = useState(false);

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["accounts"] });
    await queryClient.invalidateQueries({ queryKey: ["assignments"] });
  };

  const issueCode = useMutation({
    mutationFn: () =>
      api<Schemas["SetupCode"]>(`/identity/users/${id}/password-setup/`, { method: "POST" }),
    onSuccess: () => setCodeOpen(true),
  });
  const deactivate = useMutation({
    mutationFn: () =>
      api(`/identity/users/${id}/deactivate/`, { method: "POST", body: { reason: reason.trim() } }),
    onSuccess: async () => {
      setDeactivating(false);
      await refresh();
    },
  });
  const resetFactor = useMutation({
    mutationFn: () =>
      api(`/identity/users/${id}/reset-second-factor/`, {
        method: "POST",
        body: { reason: reason.trim() },
      }),
    onSuccess: async () => {
      setResetting(false);
      await refresh();
    },
  });
  const activate = useMutation({
    mutationFn: () => api(`/identity/users/${id}/activate/`, { method: "POST" }),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (assignment: Assignment) =>
      api(`/access/assignments/${assignment.id}/revoke/`, {
        method: "POST",
        body: { reason: reason.trim() },
      }),
    onSuccess: async () => {
      setRevoking(null);
      await refresh();
    },
  });

  function openReasonDialog(open: () => void) {
    setReason("");
    setReasonMissing(false);
    deactivate.reset();
    revoke.reset();
    resetFactor.reset();
    open();
  }

  function confirmWithReason(run: () => void) {
    if (!reason.trim()) {
      setReasonMissing(true);
      return;
    }
    setReasonMissing(false);
    run();
  }

  if (account.isPending) {
    return (
      <p className="m-0 text-muted" role="status">
        {t("common.loading")}
      </p>
    );
  }
  if (account.error || !account.data) {
    return (
      <>
        <Alert tone="danger">{account.error?.message ?? t("error.unexpected")}</Alert>
        <Link to="/accounts" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }

  const person = account.data;
  const isSelf = person.id === me.id;
  const manage = can("accounts.manage") && !isSelf;

  return (
    <>
      <Link to="/accounts" className="text-base text-link">
        {t("common.back")}
      </Link>
      {created && <Alert tone="success">{t("accountDetail.created")}</Alert>}
      {granted && <Alert tone="success">{t("accountDetail.granted")}</Alert>}
      {messageOf(issueCode.error) && <Alert tone="danger">{messageOf(issueCode.error)}</Alert>}
      {messageOf(activate.error) && <Alert tone="danger">{messageOf(activate.error)}</Alert>}

      <section className="grid gap-3 card">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{person.full_name}</h1>
          <AccountBadges account={person} />
        </div>
        <dl className="m-0 grid gap-2">
          <div className="flex flex-wrap justify-between gap-2">
            <dt className="text-sm text-muted">{t("accountDetail.email")}</dt>
            <dd className="m-0">
              <bdi dir="ltr">{person.email}</bdi>
            </dd>
          </div>
          <div className="flex flex-wrap justify-between gap-2">
            <dt className="text-sm text-muted">{t("accountDetail.lastLogin")}</dt>
            <dd className="m-0">
              {person.last_login ? formatDateTime(person.last_login) : t("accountDetail.never")}
            </dd>
          </div>
        </dl>
        {can("grants.request") && person.is_active && (
          <ButtonLink to={`/grants/new?user=${person.id}`}>
            {t(can("grants.direct") ? "accountDetail.grantRole" : "accountDetail.requestGrant")}
          </ButtonLink>
        )}
        {manage && (
          <div className="flex flex-wrap gap-2">
            {person.is_active && (
              <Button busy={issueCode.isPending} onClick={() => issueCode.mutate()}>
                {t("accountDetail.issueCode")}
              </Button>
            )}
            {person.mfa_enabled && (
              <Button variant="secondary" onClick={() => openReasonDialog(() => setResetting(true))}>
                {t("accountDetail.resetMfa")}
              </Button>
            )}
            {person.is_active ? (
              <Button variant="danger" onClick={() => openReasonDialog(() => setDeactivating(true))}>
                {t("accountDetail.deactivate")}
              </Button>
            ) : (
              <Button busy={activate.isPending} onClick={() => activate.mutate()}>
                {t("accountDetail.activate")}
              </Button>
            )}
          </div>
        )}
      </section>

      <section className="card">
        <h2
          ref={assignments.top}
          tabIndex={-1}
          className="m-0 mb-2 text-lg font-bold text-heading"
        >
          {t("accountDetail.assignments")}
        </h2>
        {assignments.data?.count === 0 && (
          <p className="m-0 text-muted">{t("accountDetail.noAssignments")}</p>
        )}
        <ul className="m-0 grid list-none gap-2 p-0">
          {assignments.data?.results.map((assignment) => (
            <li
              key={assignment.id}
              className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2 last:border-0 last:pb-0"
            >
              <span>
                <span className="block font-semibold">{assignment.role_label}</span>
                <span className="block text-sm text-muted">
                  {assignment.department?.name ?? t("home.allDepartments")} ·{" "}
                  {assignment.starts_at
                    ? `${t("accountDetail.since")} ${formatDate(assignment.starts_at)}`
                    : ""}
                </span>
                {assignment.granted_by && (
                  <span className="block text-sm text-muted">
                    {t("accountDetail.grantedBy")} {assignment.granted_by.full_name}
                  </span>
                )}
              </span>
              {can("assignments.revoke") && (
                <Button
                  variant="secondary"
                  onClick={() => openReasonDialog(() => setRevoking(assignment))}
                >
                  {t("accountDetail.revoke")}
                </Button>
              )}
            </li>
          ))}
        </ul>
        <div className="mt-3 empty:hidden">
          <Pager page={assignments.page} pages={assignments.pages} onPage={assignments.goTo} />
        </div>
      </section>

      <ConfirmDialog
        open={codeOpen && Boolean(issueCode.data)}
        onOpenChange={(open) => {
          setCodeOpen(open);
          if (!open) {
            issueCode.reset();
          }
        }}
        title={t("codeDialog.title")}
        description={t("codeDialog.body")}
      >
        {issueCode.data && (
          <>
            <CopyField
              id="setup-link"
              label={t("codeDialog.link")}
              value={setupLink(person.email, issueCode.data.code)}
            />
            <p className="m-0 text-sm text-muted">
              {t("codeDialog.validFor")}:{" "}
              {formatCount(issueCode.data.valid_for_hours)}
            </p>
          </>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={deactivating}
        onOpenChange={setDeactivating}
        title={t("deactivateDialog.title")}
        description={t("deactivateDialog.body")}
        confirmLabel={t("deactivateDialog.confirm")}
        danger
        busy={deactivate.isPending}
        error={messageOf(deactivate.error)}
        onConfirm={() => confirmWithReason(() => deactivate.mutate())}
      >
        <TextAreaField
          id="deactivate-reason"
          label={t("deactivateDialog.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={reasonMissing ? t("field.required") : undefined}
        />
      </ConfirmDialog>

      <ConfirmDialog
        open={resetting}
        onOpenChange={setResetting}
        title={t("resetMfaDialog.title")}
        description={t("resetMfaDialog.body")}
        confirmLabel={t("resetMfaDialog.confirm")}
        danger
        busy={resetFactor.isPending}
        error={messageOf(resetFactor.error)}
        onConfirm={() => confirmWithReason(() => resetFactor.mutate())}
      >
        <TextAreaField
          id="reset-mfa-reason"
          label={t("resetMfaDialog.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={reasonMissing ? t("field.required") : undefined}
        />
      </ConfirmDialog>

      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title={t("revokeDialog.title")}
        description={
          revoking
            ? `${revoking.role_label} · ${person.full_name}. ${t("revokeDialog.body")}`
            : t("revokeDialog.body")
        }
        confirmLabel={t("revokeDialog.confirm")}
        danger
        busy={revoke.isPending}
        error={messageOf(revoke.error)}
        onConfirm={() => confirmWithReason(() => revoking && revoke.mutate(revoking))}
      >
        <TextAreaField
          id="revoke-reason"
          label={t("revokeDialog.reason")}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={reasonMissing ? t("field.required") : undefined}
        />
      </ConfirmDialog>
    </>
  );
}
