import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";


import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { formatDate, formatDateTime } from "../design/format";
import type { StatusKey } from "../design/status";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Pager } from "../ui/Pager";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { useArrival } from "../ui/useArrival";

type Grant = Schemas["GrantRequest"];
type Decision = "approve" | "reject" | "cancel" | "grant";

const STATUS: Record<string, StatusKey> = {
  pending: "grant.pending",
  approved: "grant.approved",
  rejected: "grant.rejected",
  cancelled: "grant.cancelled",
};

function messageOf(error: unknown): string | null {
  return error instanceof ApiError ? error.message : null;
}

export function GrantsPage() {
  const me = useAccount();
  const { can } = usePermissions();
  const queryClient = useQueryClient();
  const { created } = useArrival<"created">();
  const [pendingOnly, setPendingOnly] = useState(true);
  const [open, setOpen] = useState<{ grant: Grant; decision: Decision } | null>(null);
  const [note, setNote] = useState("");
  const [noteMissing, setNoteMissing] = useState(false);

  const grants = usePagedList<Grant>(
    ["grants"],
    "/access/grant-requests/",
    pendingOnly ? { status: "pending" } : {},
  );
  const roles = useQuery({
    queryKey: ["roles", me.id],
    queryFn: () => api<Schemas["RoleCatalogue"][]>("/access/roles/"),
  });
  const decidable = new Set(roles.data?.filter((role) => role.can_decide).map((role) => role.role));
  // While direct grants are on, the administrator answers a pending request by granting it.
  const direct = new Set(
    roles.data?.filter((role) => role.can_grant_directly).map((role) => role.role),
  );

  const decide = useMutation({
    mutationFn: ({ grant, decision }: { grant: Grant; decision: Decision }) =>
      decision === "grant"
        ? api("/access/direct-grants/", {
            method: "POST",
            body: {
              target_user_id: grant.target_user.id,
              role: grant.role,
              department_id: grant.department?.id ?? null,
              ends_at: grant.ends_at ?? null,
              reason: grant.reason,
            },
          })
        : api(`/access/grant-requests/${grant.id}/${decision}/`, {
            method: "POST",
            body: decision === "reject" ? { note: note.trim() } : undefined,
          }),
    onSuccess: async () => {
      setOpen(null);
      await queryClient.invalidateQueries({ queryKey: ["grants"] });
      await queryClient.invalidateQueries({ queryKey: ["assignments"] });
    },
  });

  function ask(grant: Grant, decision: Decision) {
    setNote("");
    setNoteMissing(false);
    decide.reset();
    setOpen({ grant, decision });
  }

  function confirm() {
    if (!open) {
      return;
    }
    if (open.decision === "reject" && !note.trim()) {
      setNoteMissing(true);
      return;
    }
    decide.mutate(open);
  }

  const summary = (grant: Grant) =>
    `${grant.role_label} · ${grant.department?.name ?? t("home.allDepartments")} · ${grant.target_user.full_name}`;

  const dialog = open && {
    approve: {
      title: t("approveDialog.title"),
      body: t("approveDialog.body"),
      confirm: t("approveDialog.confirm"),
    },
    reject: {
      title: t("rejectDialog.title"),
      body: t("rejectDialog.body"),
      confirm: t("rejectDialog.confirm"),
    },
    grant: {
      title: t("grantNowDialog.title"),
      body: t("grantNowDialog.body"),
      confirm: t("grantNowDialog.confirm"),
    },
    cancel: {
      title: t("cancelDialog.title"),
      body: t("cancelDialog.body"),
      confirm: t("cancelDialog.confirm"),
    },
  }[open.decision];

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 ref={grants.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("grants.title")}
        </h1>
        {can("grants.request") && (
          <ButtonLink
            to="/grants/new" variant="primary"
          >
            {t(can("grants.direct") ? "grants.newDirect" : "grants.new")}
          </ButtonLink>
        )}
      </div>
      {created && <Alert tone="success">{t("grants.created")}</Alert>}

      <fieldset className="m-0 border-0 p-0">
        <legend className="mb-2 p-0 text-sm text-muted">{t("grants.filter")}</legend>
        <div className="flex flex-wrap gap-2">
          {[true, false].map((value) => (
            <label
              key={String(value)}
              className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control border border-field-border bg-surface px-3 text-base has-checked:border-primary has-checked:font-semibold"
            >
              <input
                type="radio"
                name="grants-filter"
                checked={pendingOnly === value}
                onChange={() => setPendingOnly(value)}
                className="accent-primary"
              />
              {value ? t("grants.showPending") : t("grants.showAll")}
            </label>
          ))}
        </div>
      </fieldset>

      {grants.error && <Alert tone="danger">{grants.error.message}</Alert>}
      {grants.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {grants.data?.count === 0 && <p className="m-0 text-muted">{t("grants.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0">
        {grants.data?.results.map((grant) => {
          const isPending = grant.status === "pending";
          const mayDecide =
            isPending &&
            decidable.has(grant.role) &&
            grant.target_user.id !== me.id &&
            grant.requested_by.id !== me.id;
          const mayGrant =
            isPending && direct.has(grant.role) && grant.target_user.id !== me.id;
          const mayCancel = isPending && (grant.requested_by.id === me.id || can("accounts.manage"));
          return (
            <li
              key={grant.id}
              className="grid gap-2 card [--card-p:0.75rem]"
              aria-label={summary(grant)}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  <span className="block font-semibold">{grant.target_user.full_name}</span>
                  <span className="block text-sm text-muted">
                    {grant.role_label} · {grant.department?.name ?? t("home.allDepartments")}
                  </span>
                </span>
                <StatusBadge status={STATUS[grant.status ?? "pending"] ?? "grant.pending"} />
              </div>
              <dl className="m-0 grid gap-1 text-sm">
                <div className="flex flex-wrap gap-2">
                  <dt className="text-muted">{t("grants.reason")}:</dt>
                  <dd className="m-0">{grant.reason}</dd>
                </div>
                <div className="flex flex-wrap gap-2">
                  <dt className="text-muted">{t("grants.requestedBy")}:</dt>
                  <dd className="m-0">
                    {grant.requested_by.full_name}
                    {grant.requested_at ? ` · ${formatDateTime(grant.requested_at)}` : ""}
                  </dd>
                </div>
                {grant.ends_at && (
                  <div className="flex flex-wrap gap-2">
                    <dt className="text-muted">{t("grants.until")}:</dt>
                    <dd className="m-0">{formatDate(grant.ends_at)}</dd>
                  </div>
                )}
                {grant.decided_by && (
                  <div className="flex flex-wrap gap-2">
                    <dt className="text-muted">{t("grants.decidedBy")}:</dt>
                    <dd className="m-0">
                      {grant.decided_by.full_name}
                      {grant.decision_note ? ` · ${grant.decision_note}` : ""}
                    </dd>
                  </div>
                )}
              </dl>
              {(mayDecide || mayGrant || mayCancel) && (
                <div className="flex flex-wrap gap-2">
                  {mayGrant && (
                    <Button onClick={() => ask(grant, "grant")}>{t("grants.grantNow")}</Button>
                  )}
                  {mayDecide && (
                    <>
                      <Button onClick={() => ask(grant, "approve")}>{t("grants.approve")}</Button>
                      <Button variant="danger" onClick={() => ask(grant, "reject")}>
                        {t("grants.reject")}
                      </Button>
                    </>
                  )}
                  {mayCancel && (
                    <Button variant="secondary" onClick={() => ask(grant, "cancel")}>
                      {t("grants.cancel")}
                    </Button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <Pager page={grants.page} pages={grants.pages} onPage={grants.goTo} />

      {open && dialog && (
        <ConfirmDialog
          open
          onOpenChange={(next) => !next && setOpen(null)}
          title={dialog.title}
          description={`${summary(open.grant)}. ${dialog.body}`}
          confirmLabel={dialog.confirm}
          danger={open.decision !== "approve" && open.decision !== "grant"}
          busy={decide.isPending}
          error={messageOf(decide.error)}
          onConfirm={confirm}
        >
          {open.decision === "reject" && (
            <TextAreaField
              id="reject-note"
              label={t("rejectDialog.note")}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              error={noteMissing ? t("field.required") : undefined}
            />
          )}
        </ConfirmDialog>
      )}
    </>
  );
}
