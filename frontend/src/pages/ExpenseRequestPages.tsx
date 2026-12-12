import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import {
  EXPENSE_STATE,
  expenseRequestKey,
  expenseRequestsKey,
  expenseVoucherKey,
  expenseVouchersKey,
  isOpen,
  useExpenseRequest,
  useExpenseTypes,
} from "../api/expenses";
import type {
  DeanDecision,
  DeanDecisionKind,
  ExpenseRequest,
  ExpenseType,
  ExpenseVoucher,
} from "../api/expenses";
import { usePagedList } from "../api/paging";
import { useAttemptKey } from "../api/permits";
import { answerLost } from "../api/receipts";
import { useCurrencies, useLatestSession } from "../api/treasury";
import type { CashSession } from "../api/treasury";
import {
  dayAfter,
  formatCount,
  formatDate,
  formatDateTime,
  subtractAmounts,
} from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { PendingAttempt } from "../ui/PendingAttempt";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TextAreaField } from "../ui/TextAreaField";
import { useArrival } from "../ui/useArrival";
import { ExpenseRequestForm, PURPOSE_LENGTH, tidy } from "./ExpenseRequestForm";

const CARD = "grid gap-3 card";
const REFERENCE_LENGTH = 120;

type Shown = "awaiting_approval" | "approved" | "returned" | "rejected" | "paid" | "all";

function title(request: ExpenseRequest): string {
  return `${t("expenseRequests.one")} ${formatCount(request.number)}`;
}

export function ExpenseRequestsPage() {
  const { can } = usePermissions();
  const [shown, setShown] = useState<Shown>("awaiting_approval");
  const filters: Record<string, string> = shown === "all" ? {} : { status: shown };
  const requests = usePagedList<ExpenseRequest>(
    [...expenseRequestsKey, "list"],
    "/expenses/requests/",
    filters,
  );

  return (
    <>
      <h1 ref={requests.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("expenseRequests.title")}
      </h1>
      <p className="m-0 text-muted">{t("expenseRequests.intro")}</p>
      {can("expenses.spend") && (
        <ButtonLink to="/expenses/requests/new" variant="primary">
          {t("expenseRequests.new")}
        </ButtonLink>
      )}
      <SelectField
        id="requests-shown"
        label={t("expenseRequests.shown")}
        className="max-w-xs"
        value={shown}
        onChange={(event) => setShown(event.target.value as Shown)}
      >
        <option value="awaiting_approval">{t("expenseRequest.awaiting_approval")}</option>
        <option value="approved">{t("expenseRequest.approved")}</option>
        <option value="returned">{t("expenseRequest.returned")}</option>
        <option value="rejected">{t("expenseRequest.rejected")}</option>
        <option value="paid">{t("expenseRequest.paid")}</option>
        <option value="all">{t("expenseRequests.shownAll")}</option>
      </SelectField>

      {requests.error && <Alert tone="danger">{requests.error.message}</Alert>}
      {requests.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {requests.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("expenseRequests.count")}: {formatCount(requests.data.count)}
        </p>
      )}
      {requests.data?.count === 0 && <p className="m-0 text-muted">{t("expenseRequests.none")}</p>}

      {requests.data && requests.data.count > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("expenseRequests.list")}>
          {requests.data.results.map((request) => (
            <li key={request.id}>
              <Link
                to={`/expenses/requests/${request.id}`}
                className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
              >
                <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">{title(request)}</span>
                  <Money amount={request.amount} currency={request.currency} />
                </span>
                <span className="flex flex-wrap items-center gap-x-2 text-sm text-muted">
                  <StatusBadge status={EXPENSE_STATE[request.status]} />
                  {request.payee} · {request.type_name} · {formatDate(request.expense_date)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Pager page={requests.page} pages={requests.pages} onPage={requests.goTo} />
    </>
  );
}

/** The kinds a request may take: those in use, and the one it already has even if stopped. */
function usableKinds(kinds: ExpenseType[], current?: number): ExpenseType[] {
  return kinds.filter((kind) => kind.is_active || kind.id === current);
}

function FormPage({ start }: { start?: ExpenseRequest }) {
  const kinds = useExpenseTypes();
  const currencies = useCurrencies();
  const { can } = usePermissions();

  if (kinds.isPending || currencies.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (kinds.error || currencies.error) {
    return <Alert tone="danger">{(kinds.error ?? currencies.error)?.message}</Alert>;
  }
  const usable = usableKinds(kinds.data, start?.type);
  if (usable.length === 0) {
    return (
      <Alert tone="warning">
        {t("expenseRequests.noKinds")}{" "}
        {can("expenses.types") && (
          <Link to="/expenses/types" className="text-link">
            {t("expenseTypes.title")}
          </Link>
        )}
      </Alert>
    );
  }
  return (
    <ExpenseRequestForm
      kinds={usable}
      currencies={currencies.data.map((currency) => currency.code)}
      start={start}
    />
  );
}

export function ExpenseRequestNewPage() {
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("expenseRequests.new")}</h1>
      <p className="m-0 text-muted">{t("expenseRequests.newIntro")}</p>
      <FormPage />
      <Link to="/expenses/requests" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

function NotFound({ error }: { error: Error }) {
  const missing = error instanceof ApiError && error.status === 404;
  return (
    <>
      <Alert tone="danger">{missing ? t("expenseRequests.notFound") : error.message}</Alert>
      <Link to="/expenses/requests" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

export function ExpenseRequestEditPage() {
  const id = Number(useParams().id);
  const request = useExpenseRequest(id);

  if (request.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (request.error) {
    return <NotFound error={request.error} />;
  }
  const found = request.data;
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("expenseRequests.change")} · {title(found)}
      </h1>
      {isOpen(found) ? (
        <FormPage start={found} />
      ) : (
        <Alert tone="warning">{t("expenseRequests.closed")}</Alert>
      )}
      <Link to={`/expenses/requests/${found.id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

/** A command on one request, sent with its attempt key, that lands back on the request. */
function useRequestCommand(request: ExpenseRequest, path: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, string | number>) =>
      api<ExpenseRequest>(`/expenses/requests/${request.id}/${path}/`, { method: "POST", body }),
    onSuccess: async (changed) => {
      queryClient.setQueryData(expenseRequestKey(changed.id), changed);
      await queryClient.invalidateQueries({ queryKey: [...expenseRequestsKey, "list"] });
    },
  });
}

function Refused({ failure, request }: { failure: ApiError | null; request: ExpenseRequest }) {
  const queryClient = useQueryClient();
  if (!failure || answerLost(failure) || Object.keys(failure.fieldErrors).length > 0) {
    return null;
  }
  const voucher = failure.currentState.voucher_id;
  if (failure.code === "EXPENSE_REQUEST_PAID" && typeof voucher === "number") {
    return (
      <Alert tone="warning">
        {failure.message}{" "}
        <Link to={`/expenses/vouchers/${voucher}`} className="text-link">
          {t("expenseVouchers.see")}
        </Link>
      </Alert>
    );
  }
  if (failure.code === "EXPENSE_REQUEST_CHANGED") {
    return (
      <Alert tone="warning">
        {failure.message}{" "}
        <Button
          variant="secondary"
          onClick={() =>
            void queryClient.invalidateQueries({ queryKey: expenseRequestKey(request.id) })
          }
        >
          {t("expenseRequests.seeNow")}
        </Button>
      </Alert>
    );
  }
  return <Alert tone="danger">{failure.message}</Alert>;
}

function ApprovalForm({ request }: { request: ExpenseRequest }) {
  const attemptKey = useAttemptKey();
  const today = dayAfter(0);
  const written = request.created_at.slice(0, 10);
  const [reference, setReference] = useState("");
  const [day, setDay] = useState(today);
  const [problems, setProblems] = useState<{ reference?: string; approved_on?: string }>({});
  const [sent, setSent] = useState<Record<string, string | number> | null>(null);
  const record = useRequestCommand(request, "approval");
  const failure = record.error instanceof ApiError ? record.error : null;
  const lost = answerLost(failure);

  function send(event: FormEvent) {
    event.preventDefault();
    const tidied = tidy(reference);
    const found: typeof problems = {};
    if (!tidied) {
      found.reference = t("expenseRequests.referenceRequired");
    } else if (tidied.length > REFERENCE_LENGTH) {
      found.reference = t("expenseRequests.referenceTooLong");
    }
    if (!day || day > today) {
      found.approved_on = t("expenseRequests.approvedOnFuture");
    } else if (day < written) {
      found.approved_on = t("expenseRequests.approvedOnBefore");
    }
    setProblems(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    const body = {
      version: request.version,
      reference: tidied,
      approved_on: day,
      attempt_key: attemptKey,
    };
    setSent(body);
    record.mutate(body);
  }

  const error = (field: "reference" | "approved_on") =>
    problems[field] ?? failure?.fieldErrors[field]?.[0];

  return (
    <form
      noValidate
      onSubmit={send}
      className={CARD}
      aria-labelledby="request-approval"
    >
      <h2 id="request-approval" className="m-0 text-lg font-semibold text-heading">
        {t("expenseRequests.approval")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("expenseRequests.approvalIntro")}</p>
      <fieldset disabled={sent !== null && (lost || record.isPending)} className="m-0 grid gap-3 border-0 p-0">
        <Field
          id="approval-reference"
          label={t("expenseRequests.reference")}
          hint={t("expenseRequests.referenceHint")}
          autoComplete="off"
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          error={error("reference")}
        />
        <Field
          id="approval-day"
          type="date"
          label={t("expenseRequests.approvedOn")}
          min={written}
          max={today}
          value={day}
          onChange={(event) => setDay(event.target.value)}
          error={error("approved_on")}
        />
      </fieldset>
      <Refused failure={failure} request={request} />
      {lost && sent !== null ? (
        <PendingAttempt checking={record.isPending} onCheck={() => record.mutate(sent)} />
      ) : (
        <Button type="submit" busy={record.isPending} className="justify-self-start">
          {t("expenseRequests.approvalSubmit")}
        </Button>
      )}
    </form>
  );
}

function CancelForm({ request }: { request: ExpenseRequest }) {
  const attemptKey = useAttemptKey();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const [sent, setSent] = useState<Record<string, string> | null>(null);
  const cancel = useRequestCommand(request, "cancel");
  const failure = cancel.error instanceof ApiError ? cancel.error : null;
  const lost = answerLost(failure);

  if (!open) {
    return (
      <Button variant="secondary" className="justify-self-start" onClick={() => setOpen(true)}>
        {t("expenseRequests.cancel")}
      </Button>
    );
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const tidied = tidy(reason);
    const found = !tidied
      ? t("expenseRequests.reasonRequired")
      : tidied.length > PURPOSE_LENGTH
        ? t("expenseRequests.reasonTooLong")
        : undefined;
    setProblem(found);
    if (found) {
      return;
    }
    const body = { reason: tidied, attempt_key: attemptKey };
    setSent(body);
    cancel.mutate(body);
  }

  return (
    <form noValidate onSubmit={send} className={CARD} aria-labelledby="request-cancel">
      <h2 id="request-cancel" className="m-0 text-lg font-semibold text-heading">
        {t("expenseRequests.cancel")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("expenseRequests.cancelIntro")}</p>
      <fieldset disabled={sent !== null && (lost || cancel.isPending)} className="m-0 grid gap-3 border-0 p-0">
        <TextAreaField
          id="cancel-reason"
          label={t("expenseRequests.reason")}
          rows={2}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problem ?? failure?.fieldErrors.reason?.[0]}
        />
      </fieldset>
      <Refused failure={failure} request={request} />
      {lost && sent !== null ? (
        <PendingAttempt checking={cancel.isPending} onCheck={() => cancel.mutate(sent)} />
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="danger" busy={cancel.isPending}>
            {t("expenseRequests.cancelSubmit")}
          </Button>
          <Button variant="secondary" onClick={() => setOpen(false)}>
            {t("common.back")}
          </Button>
        </div>
      )}
    </form>
  );
}

const DECISION_WORD: Record<DeanDecisionKind, MessageKey> = {
  approved: "deanDecision.approved",
  returned: "deanDecision.returned",
  rejected: "deanDecision.rejected",
};

const DECISION_SUBMIT: Record<DeanDecisionKind, MessageKey> = {
  approved: "deanDecision.submitApproved",
  returned: "deanDecision.submitReturned",
  rejected: "deanDecision.submitRejected",
};

/** The dean decides on the version in front of them: approve, return for changes, or reject. */
function DecisionForm({ request }: { request: ExpenseRequest }) {
  const attemptKey = useAttemptKey();
  const [choice, setChoice] = useState<DeanDecisionKind | null>(null);
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<{ decision?: string; reason?: string }>({});
  const [sent, setSent] = useState<Record<string, string | number> | null>(null);
  const decide = useRequestCommand(request, "decision");
  const failure = decide.error instanceof ApiError ? decide.error : null;
  const lost = answerLost(failure);
  const asksWhy = choice === "returned" || choice === "rejected";

  function send(event: FormEvent) {
    event.preventDefault();
    const tidied = tidy(reason);
    const found: typeof problems = {};
    if (choice === null) {
      found.decision = t("deanDecision.choose");
    } else if (asksWhy && !tidied) {
      found.reason = t("deanDecision.reasonRequired");
    } else if (asksWhy && tidied.length > PURPOSE_LENGTH) {
      found.reason = t("deanDecision.reasonTooLong");
    }
    setProblems(found);
    if (choice === null || Object.keys(found).length > 0) {
      return;
    }
    const body = {
      version: request.version,
      decision: choice,
      reason: asksWhy ? tidied : "",
      attempt_key: attemptKey,
    };
    setSent(body);
    decide.mutate(body);
  }

  return (
    <form noValidate onSubmit={send} className={CARD} aria-labelledby="request-decision">
      <h2 id="request-decision" className="m-0 text-lg font-semibold text-heading">
        {t("deanDecision.title")}
      </h2>
      <p className="m-0 text-sm text-muted">
        {t("deanDecision.intro")} {formatCount(request.version)}.
      </p>
      <fieldset
        disabled={sent !== null && (lost || decide.isPending)}
        className="m-0 grid gap-3 border-0 p-0"
      >
        <fieldset
          className="m-0 grid gap-2 border-0 p-0"
          aria-describedby={problems.decision ? "decision-problem" : undefined}
        >
          <legend className="mb-1 font-semibold">{t("deanDecision.choice")}</legend>
          {(["approved", "returned", "rejected"] as const).map((kind) => (
            <label key={kind} className="flex items-center gap-2">
              <input
                type="radio"
                name="decision"
                value={kind}
                checked={choice === kind}
                onChange={() => setChoice(kind)}
              />
              {t(DECISION_WORD[kind])}
            </label>
          ))}
          {problems.decision && (
            <p id="decision-problem" className="m-0 text-sm text-danger-text">
              {problems.decision}
            </p>
          )}
        </fieldset>
        {choice === "rejected" && <Alert tone="warning">{t("deanDecision.rejectFinal")}</Alert>}
        {asksWhy && (
          <TextAreaField
            id="decision-reason"
            label={t("deanDecision.reason")}
            hint={t("deanDecision.reasonHint")}
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            error={problems.reason ?? failure?.fieldErrors.reason?.[0]}
          />
        )}
      </fieldset>
      <Refused failure={failure} request={request} />
      {lost && sent !== null ? (
        <PendingAttempt
          checking={decide.isPending}
          onCheck={() => decide.mutate(sent)}
          lost="deanDecision.lost"
        />
      ) : (
        <Button
          type="submit"
          variant={choice === "rejected" ? "danger" : "primary"}
          busy={decide.isPending}
          className="justify-self-start"
        >
          {t(choice === null ? "deanDecision.submit" : DECISION_SUBMIT[choice])}
        </Button>
      )}
    </form>
  );
}

/** Every decision the dean gave on the request, the latest first, with what was shown. */
function Decisions({ decisions }: { decisions: DeanDecision[] }) {
  return (
    <section aria-labelledby="request-decisions" className={CARD}>
      <h2 id="request-decisions" className="m-0 text-lg font-semibold text-heading">
        {t("deanDecision.history")}
      </h2>
      <ul className="m-0 grid list-none gap-3 p-0">
        {decisions.map((decision) => (
          <li key={decision.id} className="grid gap-1">
            <span className="font-semibold">
              {t(DECISION_WORD[decision.decision])} · {t("expenseRequests.version")}{" "}
              {formatCount(decision.version)}
            </span>
            <Facts>
              {decision.decision === "approved" && (
                <Fact label={t("expenseRequests.reference")}>
                  <Latin>{decision.reference}</Latin>
                </Fact>
              )}
              {decision.reason && (
                <Fact label={t("deanDecision.reason")}>{decision.reason}</Fact>
              )}
              <Fact label={t("deanDecision.shown")}>
                <Money amount={decision.amount} currency={decision.currency} /> ·{" "}
                {decision.payee}
              </Fact>
              <Fact label={t("deanDecision.decidedBy")}>
                {decision.decided_by} · {formatDateTime(decision.decided_at)}
              </Fact>
            </Facts>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** What today's box holds in one currency, as it was last read. */
function onHand(session: CashSession, currency: string): string {
  return session.figures.find((row) => row.currency === currency)?.expected ?? "0.00";
}

function PayForm({ request, session }: { request: ExpenseRequest; session: CashSession }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const attemptKey = useAttemptKey();
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  const [sent, setSent] = useState<Record<string, string | number> | null>(null);
  const pay = useMutation({
    mutationFn: (body: Record<string, string | number>) =>
      api<ExpenseVoucher>(`/expenses/requests/${request.id}/pay/`, { method: "POST", body }),
    onSuccess: (voucher) => {
      queryClient.setQueryData(expenseVoucherKey(voucher.id), voucher);
      void navigate(`/expenses/vouchers/${voucher.id}`, { state: { paid: true } });
      // The request is paid, a voucher is listed and the box holds less: each is read
      // again where it is next shown.
      void queryClient.invalidateQueries({ queryKey: expenseRequestsKey });
      void queryClient.invalidateQueries({ queryKey: [...expenseVouchersKey, "list"] });
      void queryClient.invalidateQueries({ queryKey: ["treasury"] });
    },
  });
  const failure = pay.error instanceof ApiError ? pay.error : null;
  const lost = answerLost(failure);
  const available = onHand(session, request.currency);
  const short = subtractAmounts(available, request.amount).startsWith("-");

  function send(event: FormEvent) {
    event.preventDefault();
    const tidied = tidy(note);
    const found = tidied.length > PURPOSE_LENGTH ? t("expenseRequests.noteTooLong") : undefined;
    setProblem(found);
    if (found) {
      return;
    }
    const body = { version: request.version, note: tidied, attempt_key: attemptKey };
    setSent(body);
    pay.mutate(body);
  }

  return (
    <form noValidate onSubmit={send} className={CARD} aria-labelledby="request-pay">
      <h2 id="request-pay" className="m-0 text-lg font-semibold text-heading">
        {t("expenseRequests.pay")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("expenseRequests.payIntro")}</p>
      <p role="note" aria-label={t("expenseRequests.available")} className="m-0 text-sm">
        {t("expenseRequests.available")}: <Money amount={available} currency={request.currency} />
      </p>
      {/* The amount is the request's and is not changed here: when the box cannot
          cover it, there is nothing to write or send. */}
      {short ? (
        <Alert tone="warning">{t("expenseRequests.payShort")}</Alert>
      ) : (
        <>
          <fieldset
            disabled={sent !== null && (lost || pay.isPending)}
            className="m-0 grid gap-3 border-0 p-0"
          >
            <TextAreaField
              id="pay-note"
              label={t("expenseRequests.note")}
              hint={t("expenseRequests.noteHint")}
              rows={2}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              error={problem ?? failure?.fieldErrors.note?.[0]}
            />
          </fieldset>
          <Refused failure={failure} request={request} />
          {lost && sent !== null ? (
            <PendingAttempt checking={pay.isPending} onCheck={() => pay.mutate(sent)} />
          ) : (
            <Button type="submit" busy={pay.isPending} className="justify-self-start">
              {t("expenseRequests.paySubmit")}
            </Button>
          )}
        </>
      )}
    </form>
  );
}

/** Paying waits for today's box: the cash leaves it, in the request's currency. */
function Payment({ request }: { request: ExpenseRequest }) {
  const open = useLatestSession("open");
  if (open.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (open.error) {
    return <Alert tone="danger">{open.error.message}</Alert>;
  }
  if (!open.data) {
    return (
      <Alert tone="warning">
        {t("expenseRequests.payNoBox")}{" "}
        <Link to="/treasury" className="text-link">
          {t("cash.title")}
        </Link>
      </Alert>
    );
  }
  return <PayForm request={request} session={open.data} />;
}

const ARRIVED: Record<"written" | "changed", MessageKey> = {
  written: "expenseRequests.written",
  changed: "expenseRequests.changed",
};

export function ExpenseRequestPage() {
  const id = Number(useParams().id);
  const arrival = useArrival<"written" | "changed">();
  const { can } = usePermissions();
  const request = useExpenseRequest(id);

  if (request.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (request.error) {
    return <NotFound error={request.error} />;
  }
  const found = request.data;
  const spends = can("expenses.spend");
  // Both words say the request waits for approval: once it moved on, they no longer hold.
  const waiting = found.status === "awaiting_approval";
  const latest = found.decisions.at(0);
  const returned = found.status === "returned" && latest?.decision === "returned" ? latest : null;
  const arrived = !waiting ? null : arrival.written ? "written" : arrival.changed ? "changed" : null;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{title(found)}</h1>
        <StatusBadge status={EXPENSE_STATE[found.status]} />
      </div>
      {arrived && <Alert tone="success">{t(ARRIVED[arrived])}</Alert>}
      {returned && (
        <Alert tone="warning">
          {t("deanDecision.returnedNotice")} {returned.reason}
        </Alert>
      )}
      {found.status === "rejected" && <Alert tone="danger">{t("deanDecision.rejectedNotice")}</Alert>}

      <section aria-labelledby="request-facts" className={CARD}>
        <h2 id="request-facts" className="m-0 text-lg font-semibold text-heading">
          {t("expenseRequests.details")}
        </h2>
        <Facts>
          <Fact label={t("expenseRequests.amount")}>
            <span className="text-amount">
              <Money amount={found.amount} currency={found.currency} />
            </span>
          </Fact>
          <Fact label={t("expenseRequests.payee")}>{found.payee}</Fact>
          <Fact label={t("expenseRequests.purpose")}>{found.purpose}</Fact>
          <Fact label={t("expenseRequests.type")}>{found.type_name}</Fact>
          <Fact label={t("expenseRequests.expenseDate")}>{formatDate(found.expense_date)}</Fact>
          <Fact label={t("expenseRequests.source")}>{t("expenseRequests.sourceCash")}</Fact>
          <Fact label={t("expenseRequests.version")}>{formatCount(found.version)}</Fact>
          <Fact label={t("expenseRequests.preparedBy")}>
            {found.created_by} · {formatDateTime(found.created_at)}
          </Fact>
        </Facts>
      </section>

      {found.approval_reference && (
        <section aria-labelledby="request-approved" className={CARD}>
          <h2 id="request-approved" className="m-0 text-lg font-semibold text-heading">
            {t("expenseRequests.approvalRecorded")}
          </h2>
          <Facts>
            <Fact label={t("expenseRequests.reference")}>
              <Latin>{found.approval_reference}</Latin>
            </Fact>
            {found.approval_date && (
              <Fact label={t("expenseRequests.approvedOn")}>{formatDate(found.approval_date)}</Fact>
            )}
            {found.approval_recorded_at && (
              <Fact label={t("expenseRequests.recordedBy")}>
                {found.approval_recorded_by} · {formatDateTime(found.approval_recorded_at)}
              </Fact>
            )}
          </Facts>
        </section>
      )}

      {found.status === "cancelled" && (
        <section aria-labelledby="request-cancelled" className={CARD}>
          <h2 id="request-cancelled" className="m-0 text-lg font-semibold text-heading">
            {t("expenseRequest.cancelled")}
          </h2>
          <Facts>
            <Fact label={t("expenseRequests.reason")}>{found.cancel_reason}</Fact>
            {found.cancelled_at && (
              <Fact label={t("expenseRequests.cancelledBy")}>
                {found.cancelled_by} · {formatDateTime(found.cancelled_at)}
              </Fact>
            )}
          </Facts>
        </section>
      )}

      {found.decisions.length > 0 && <Decisions decisions={found.decisions} />}

      {found.voucher_id !== null && found.voucher_number !== null && (
        <section aria-labelledby="request-paid" className={CARD}>
          <h2 id="request-paid" className="m-0 text-lg font-semibold text-heading">
            {t("expenseRequest.paid")}
          </h2>
          <Link to={`/expenses/vouchers/${found.voucher_id}`} className="text-base text-link">
            {t("expenseVouchers.one")} {formatCount(found.voucher_number)}
          </Link>
        </section>
      )}

      {found.status === "approved" && (
        <>
          <p className="m-0 text-muted">{t("expenseRequests.waitsForPayment")}</p>
          {spends && <Payment key={found.version} request={found} />}
        </>
      )}
      {waiting && can("expenses.decide") && <DecisionForm key={found.version} request={found} />}
      {waiting && !can("expenses.approve") && !can("expenses.decide") && (
        <p className="m-0 text-muted">{t("expenseRequests.approvalByManager")}</p>
      )}
      {isOpen(found) && spends && (
        <ButtonLink to={`/expenses/requests/${found.id}/edit`}>
          {t("expenseRequests.change")}
        </ButtonLink>
      )}
      {found.status === "awaiting_approval" && can("expenses.approve") && (
        <ApprovalForm key={found.version} request={found} />
      )}
      {isOpen(found) && can("expenses.approve") && (
        <CancelForm key={found.status} request={found} />
      )}

      <Link to="/expenses/requests" className="text-base text-link">
        {t("expenseRequests.backToList")}
      </Link>
    </>
  );
}
