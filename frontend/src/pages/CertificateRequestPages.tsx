import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import {
  CERTIFICATE_STATE,
  CERTIFICATE_STATUSES,
  certificateRequestKey,
  certificateRequestsKey,
  isCancellable,
  isEditable,
  useCertificateKinds,
  useCertificateRequest,
} from "../api/certificates";
import type {
  CertificateKind,
  CertificateRequest,
  CertificateRequestDetail,
  CertificateStatus,
} from "../api/certificates";
import { api, ApiError } from "../api/client";
import { useYears } from "../api/college";
import { usePagedList } from "../api/paging";
import { useAttemptKey } from "../api/permits";
import type { Permit } from "../api/permits";
import { answerLost } from "../api/receipts";
import { useStudent } from "../api/students";
import { dayAfter, formatCount, formatDate, formatDateTime } from "../design/format";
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
import { TableScroll } from "../ui/TableScroll";

const CARD = "grid gap-3 card";

// The limits the server keeps: checked here first, so the message is in place.
const NAME_LENGTH = 150;
const SPECIALISATION_LENGTH = 200;
const PASSPORT_LENGTH = 40;
const REASON_LENGTH = 500;
const NOTE_LENGTH = 200;

type Body = Record<string, string | number | null>;

/** Spaces as the server keeps them: none at the ends, one between words. */
function tidy(text: string): string {
  return text.trim().split(/\s+/).filter(Boolean).join(" ");
}

function title(request: { number: number }): string {
  return `${t("certificates.one")} ${formatCount(request.number)}`;
}

// The list.

type Shown = CertificateStatus | "all";

/** What the list may be narrowed by, read from the address so a report's number can open it. */
const LIST_FILTERS = [
  "status",
  "kind",
  "department",
  "order",
  "decision",
  "decided_from",
  "decided_to",
] as const;
const DECIDED = {
  eligible: "certificates.outcome.eligible",
  incomplete: "certificates.outcome.incomplete",
  ineligible: "certificates.outcome.ineligible",
} as const;

export function CertificateRequestsPage() {
  const [params, setParams] = useSearchParams();
  const shown = (params.get("status") ?? "all") as Shown;
  const filters: Record<string, string> = {};
  for (const name of LIST_FILTERS) {
    const value = params.get(name);
    if (value) filters[name] = value;
  }
  const fromReport = Boolean(
    filters.kind || filters.department || filters.order || filters.decision,
  );
  const decision = DECIDED[filters.decision as keyof typeof DECIDED];

  function show(status: Shown) {
    const next = new URLSearchParams(params);
    if (status === "all") {
      next.delete("status");
    } else {
      next.set("status", status);
    }
    setParams(next, { replace: true });
  }
  const requests = usePagedList<CertificateRequest>(
    [...certificateRequestsKey, "list"],
    "/certificates/requests/",
    filters,
  );

  return (
    <>
      <h1 ref={requests.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("certificates.title")}
      </h1>
      <p className="m-0 text-muted">{t("certificates.intro")}</p>
      <SelectField
        id="certificates-shown"
        label={t("certificates.shown")}
        className="max-w-xs"
        value={shown}
        onChange={(event) => show(event.target.value as Shown)}
      >
        <option value="all">{t("certificates.shownAll")}</option>
        {CERTIFICATE_STATUSES.map((status) => (
          <option key={status} value={status}>
            {t(CERTIFICATE_STATE[status])}
          </option>
        ))}
      </SelectField>
      {fromReport && (
        <p className="m-0 text-sm text-muted">
          {decision
            ? `${t("certificates.fromDecision")} «${t(decision)}»${
                filters.decided_from || filters.decided_to
                  ? ` (${filters.decided_from ? formatDate(filters.decided_from) : "…"} – ${
                      filters.decided_to ? formatDate(filters.decided_to) : "…"
                    })`
                  : ""
              }.`
            : t(
                filters.order === "waiting"
                  ? "certificates.fromReportWaiting"
                  : "certificates.fromReport",
              )}{" "}
          <Link to="/certificates" className="text-link">
            {t("certificates.showAll")}
          </Link>
        </p>
      )}

      {requests.error && <Alert tone="danger">{requests.error.message}</Alert>}
      {requests.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {requests.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("certificates.count")}: {formatCount(requests.data.count)}
        </p>
      )}
      {requests.data?.count === 0 && <p className="m-0 text-muted">{t("certificates.none")}</p>}
      {requests.data && requests.data.count > 0 && (
        <RequestList requests={requests.data.results} label={t("certificates.list")} />
      )}
      <Pager page={requests.page} pages={requests.pages} onPage={requests.goTo} />
    </>
  );
}

/** Requests as links, each with its kind, student, status and the office it waits on. */
export function RequestList({ requests, label }: { requests: CertificateRequest[]; label: string }) {
  return (
    <ul className="m-0 grid list-none gap-2 p-0" aria-label={label}>
      {requests.map((request) => (
        <li key={request.id}>
          <Link
            to={`/certificates/${request.id}`}
            className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
          >
            <span className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="font-semibold">
                {title(request)} · {request.kind_name}
              </span>
              <Latin>{request.system_no}</Latin>
            </span>
            <span className="flex flex-wrap items-center gap-x-2 text-sm text-muted">
              <StatusBadge status={CERTIFICATE_STATE[request.status]} />
              {request.name_ar}
              {request.waits_on_label && (
                <>
                  {" · "}
                  {t("certificates.waitsOn")}: {request.waits_on_label}
                  {request.waiting_since && (
                    <>
                      {" "}
                      {t("certificates.since")} {formatDateTime(request.waiting_since)}
                    </>
                  )}
                </>
              )}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

// Writing what will be printed.

interface Wording {
  name_ar: string;
  name_en: string;
  specialisation: string;
  passport_no: string;
}

type WordingProblems = Partial<Record<keyof Wording | "kind", string>>;

function checkWording(wording: Wording, kind: CertificateKind | undefined): WordingProblems {
  const found: WordingProblems = {};
  if (!kind) {
    found.kind = t("certificates.kindRequired");
  }
  const limits: [keyof Wording, number, MessageKey, MessageKey][] = [
    ["name_ar", NAME_LENGTH, "certificates.nameArRequired", "certificates.nameTooLong"],
    ["name_en", NAME_LENGTH, "certificates.nameEnRequired", "certificates.nameTooLong"],
    [
      "specialisation",
      SPECIALISATION_LENGTH,
      "certificates.specialisationRequired",
      "certificates.specialisationTooLong",
    ],
  ];
  for (const [field, limit, required, tooLong] of limits) {
    const value = tidy(wording[field]);
    if (!value) {
      found[field] = t(required);
    } else if (value.length > limit) {
      found[field] = t(tooLong);
    }
  }
  if (kind?.needs_passport) {
    const passport = wording.passport_no.replace(/\s+/g, "");
    if (!passport) {
      found.passport_no = t("certificates.passportRequired");
    } else if (passport.length > PASSPORT_LENGTH) {
      found.passport_no = t("certificates.passportTooLong");
    }
  }
  return found;
}

function tidyWording(wording: Wording, kind: CertificateKind): Wording {
  return {
    name_ar: tidy(wording.name_ar),
    name_en: tidy(wording.name_en),
    specialisation: tidy(wording.specialisation),
    passport_no: kind.needs_passport ? wording.passport_no.replace(/\s+/g, "").toUpperCase() : "",
  };
}

function WordingForm({
  kinds,
  start,
  fixedKind,
  submitLabel,
  send,
  busy,
  failure,
}: {
  kinds: CertificateKind[];
  start: Wording & { kind?: number };
  fixedKind?: CertificateKind;
  submitLabel: string;
  send: (body: Body) => void;
  busy: boolean;
  failure: ApiError | null;
}) {
  const attemptKey = useAttemptKey();
  const [kindId, setKindId] = useState(start.kind ? String(start.kind) : "");
  const [wording, setWording] = useState<Wording>(start);
  const [problems, setProblems] = useState<WordingProblems>({});
  const [sent, setSent] = useState<Body | null>(null);
  const lost = answerLost(failure);
  const kind = fixedKind ?? kinds.find((one) => String(one.id) === kindId);

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = checkWording(wording, kind);
    setProblems(found);
    if (Object.keys(found).length > 0 || !kind) {
      return;
    }
    const body: Body = {
      ...tidyWording(wording, kind),
      ...(fixedKind ? {} : { kind: kind.id }),
      attempt_key: attemptKey,
    };
    setSent(body);
    send(body);
  }

  const error = (field: keyof WordingProblems) =>
    problems[field] ?? failure?.fieldErrors[field]?.[0];
  const set = (field: keyof Wording) => (value: string) =>
    setWording((before) => ({ ...before, [field]: value }));

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-label={t("certificates.wording")}>
      <fieldset
        disabled={sent !== null && (lost || busy)}
        className="m-0 grid gap-3 border-0 p-0"
      >
        {fixedKind ? (
          <p className="m-0">
            {t("certificates.kind")}: {fixedKind.name}
          </p>
        ) : (
          <SelectField
            id="certificate-kind"
            label={t("certificates.kind")}
            value={kindId}
            onChange={(event) => setKindId(event.target.value)}
            error={error("kind")}
          >
            <option value="">{t("certificates.chooseKind")}</option>
            {kinds.map((one) => (
              <option key={one.id} value={one.id}>
                {one.name}
              </option>
            ))}
          </SelectField>
        )}
        <Field
          id="certificate-name-ar"
          label={t("certificates.nameAr")}
          hint={t("certificates.asPrinted")}
          autoComplete="off"
          value={wording.name_ar}
          onChange={(event) => set("name_ar")(event.target.value)}
          error={error("name_ar")}
        />
        <Field
          id="certificate-name-en"
          label={t("certificates.nameEn")}
          hint={t("certificates.asPrinted")}
          dir="ltr"
          autoComplete="off"
          value={wording.name_en}
          onChange={(event) => set("name_en")(event.target.value)}
          error={error("name_en")}
        />
        <Field
          id="certificate-specialisation"
          label={t("certificates.specialisation")}
          autoComplete="off"
          value={wording.specialisation}
          onChange={(event) => set("specialisation")(event.target.value)}
          error={error("specialisation")}
        />
        {kind?.needs_passport && (
          <Field
            id="certificate-passport"
            label={t("certificates.passport")}
            hint={t("certificates.passportHint")}
            dir="ltr"
            autoComplete="off"
            value={wording.passport_no}
            onChange={(event) => set("passport_no")(event.target.value)}
            error={error("passport_no")}
          />
        )}
      </fieldset>
      {failure && !lost && Object.keys(failure.fieldErrors).length === 0 && (
        <Alert tone="danger">{failure.message}</Alert>
      )}
      {lost && sent !== null ? (
        <PendingAttempt checking={busy} onCheck={() => send(sent)} />
      ) : (
        <Button type="submit" busy={busy} className="justify-self-start">
          {submitLabel}
        </Button>
      )}
    </form>
  );
}

/**
 * A certificate is asked for from an enrollment in a student's file. The home task comes
 * here with no student: it is sent to find one, not shown a form about student 0.
 */
export function CertificateRequestNewPage() {
  const [params] = useSearchParams();
  const studentId = Number(params.get("student"));
  const enrollmentId = Number(params.get("enrollment"));
  if (!Number.isInteger(studentId) || studentId <= 0) {
    return (
      <>
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          {t("certificates.new")}
        </h1>
        <p className="m-0 text-muted">{t("certificates.pickStudent")}</p>
        <ButtonLink variant="primary" to="/students">
          {t("certificates.findStudent")}
        </ButtonLink>
      </>
    );
  }
  return <CertificateRequestForStudent studentId={studentId} enrollmentId={enrollmentId} />;
}

function CertificateRequestForStudent({
  studentId,
  enrollmentId,
}: {
  studentId: number;
  enrollmentId: number;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const student = useStudent(studentId);
  const kinds = useCertificateKinds();
  const open = useMutation({
    mutationFn: (body: Body) =>
      api<CertificateRequestDetail>("/certificates/requests/", {
        method: "POST",
        body: { ...body, enrollment: enrollmentId },
      }),
    onSuccess: (written) => {
      queryClient.setQueryData(certificateRequestKey(written.id), written);
      void queryClient.invalidateQueries({ queryKey: certificateRequestsKey });
      void navigate(`/certificates/${written.id}`, { state: { written: true } });
    },
  });
  const back = (
    <Link to={`/students/${studentId}`} className="text-base text-link">
      {t("common.back")}
    </Link>
  );

  let body: ReactNode;
  if (student.isPending || kinds.isPending) {
    body = <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  } else if (student.error || kinds.error) {
    body = <Alert tone="danger">{(student.error ?? kinds.error)?.message}</Alert>;
  } else {
    const enrollment = student.data.enrollments.find((one) => one.id === enrollmentId);
    const usable = kinds.data.filter((kind) => kind.is_active);
    if (!enrollment) {
      body = <Alert tone="danger">{t("certificates.noEnrollment")}</Alert>;
    } else if (usable.length === 0) {
      body = <Alert tone="warning">{t("certificates.noKinds")}</Alert>;
    } else {
      body = (
        <>
          <p className="m-0 text-muted">
            {student.data.name_ar} · <Latin>{student.data.system_no}</Latin> ·{" "}
            {enrollment.program.name}
          </p>
          <WordingForm
            kinds={usable}
            start={{
              name_ar: student.data.name_ar,
              name_en: student.data.name_en,
              specialisation: enrollment.program.name,
              passport_no: "",
            }}
            submitLabel={t("certificates.submit")}
            send={(sent) => open.mutate(sent)}
            busy={open.isPending}
            failure={open.error instanceof ApiError ? open.error : null}
          />
        </>
      );
    }
  }

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("certificates.new")}</h1>
      <p className="m-0 text-muted">{t("certificates.newIntro")}</p>
      {body}
      {back}
    </>
  );
}

function NotFound({ error }: { error: Error }) {
  const missing = error instanceof ApiError && error.status === 404;
  return (
    <>
      <Alert tone="danger">{missing ? t("certificates.notFound") : error.message}</Alert>
      <Link to="/certificates" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

export function CertificateRequestEditPage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const request = useCertificateRequest(id);
  const change = useMutation({
    mutationFn: (body: Body) =>
      api<CertificateRequestDetail>(`/certificates/requests/${id}/`, { method: "PATCH", body }),
    onSuccess: (changed) => {
      queryClient.setQueryData(certificateRequestKey(changed.id), changed);
      void queryClient.invalidateQueries({ queryKey: [...certificateRequestsKey, "list"] });
      void navigate(`/certificates/${changed.id}`, { state: { changed: true } });
    },
  });

  if (request.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (request.error) {
    return <NotFound error={request.error} />;
  }
  const found = request.data;
  const kind: CertificateKind = {
    id: found.kind,
    name: found.kind_name,
    needs_passport: found.needs_passport,
    is_active: true,
    created_by: "",
    created_at: "",
  };
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("certificates.change")} · {title(found)}
      </h1>
      {isEditable(found) ? (
        <WordingForm
          kinds={[kind]}
          fixedKind={kind}
          start={found}
          submitLabel={t("certificates.changeSubmit")}
          send={(body) => change.mutate({ ...body, version: found.version })}
          busy={change.isPending}
          failure={change.error instanceof ApiError ? change.error : null}
        />
      ) : (
        <Alert tone="warning">{t("certificates.notEditable")}</Alert>
      )}
      <Link to={`/certificates/${found.id}`} className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

// One command on the request, as a card: its fields, its checks, and the answer.

function Refused({ failure, request }: { failure: ApiError | null; request: CertificateRequest }) {
  const queryClient = useQueryClient();
  if (!failure || answerLost(failure) || Object.keys(failure.fieldErrors).length > 0) {
    return null;
  }
  if (failure.code === "CERTIFICATE_REQUEST_CHANGED") {
    return (
      <Alert tone="warning">
        {failure.message}{" "}
        <Button
          variant="secondary"
          onClick={() =>
            void queryClient.invalidateQueries({ queryKey: certificateRequestKey(request.id) })
          }
        >
          {t("certificates.seeNow")}
        </Button>
      </Alert>
    );
  }
  return <Alert tone="danger">{failure.message}</Alert>;
}

function Command<Result>({
  id,
  heading,
  intro,
  request,
  submitLabel,
  variant = "primary",
  prepare,
  send,
  onDone,
  children,
}: {
  id: string;
  heading: string;
  intro: string;
  request: CertificateRequest;
  submitLabel: string;
  variant?: "primary" | "danger";
  /** The body to send, or null when a field needs correcting first. */
  prepare: () => Body | null;
  send: (body: Body) => Promise<Result>;
  onDone: (result: Result) => void;
  children?: (fieldError: (field: string) => string | undefined) => ReactNode;
}) {
  const attemptKey = useAttemptKey();
  const [sent, setSent] = useState<Body | null>(null);
  const command = useMutation({ mutationFn: send, onSuccess: onDone });
  const failure = command.error instanceof ApiError ? command.error : null;
  const lost = answerLost(failure);

  function submit(event: FormEvent) {
    event.preventDefault();
    const body = prepare();
    if (body === null) {
      return;
    }
    const full = { ...body, attempt_key: attemptKey };
    setSent(full);
    command.mutate(full);
  }

  return (
    <form noValidate onSubmit={submit} className={CARD} aria-labelledby={id}>
      <h2 id={id} className="m-0 text-lg font-semibold text-heading">
        {heading}
      </h2>
      <p className="m-0 text-sm text-muted">{intro}</p>
      {children && (
        <fieldset
          disabled={sent !== null && (lost || command.isPending)}
          className="m-0 grid gap-3 border-0 p-0"
        >
          {children((field) => failure?.fieldErrors[field]?.[0])}
        </fieldset>
      )}
      <Refused failure={failure} request={request} />
      {lost && sent !== null ? (
        <PendingAttempt checking={command.isPending} onCheck={() => command.mutate(sent)} />
      ) : (
        <Button type="submit" variant={variant} busy={command.isPending} className="justify-self-start">
          {submitLabel}
        </Button>
      )}
    </form>
  );
}

/** Send a command on the request, and show the request as it came back. */
function useOnRequest(request: CertificateRequest) {
  const queryClient = useQueryClient();
  return {
    send: (path: string) => (body: Body) =>
      api<CertificateRequestDetail>(`/certificates/requests/${request.id}/${path}/`, {
        method: "POST",
        body,
      }),
    onDone: (changed: CertificateRequestDetail) => {
      queryClient.setQueryData(certificateRequestKey(changed.id), changed);
      void queryClient.invalidateQueries({ queryKey: [...certificateRequestsKey, "list"] });
      void queryClient.invalidateQueries({ queryKey: [...certificateRequestsKey, "enrollment"] });
    },
  };
}

function Step({
  id,
  path,
  request,
  heading,
  intro,
  submitLabel,
  versioned = false,
}: {
  id: string;
  path: string;
  request: CertificateRequest;
  heading: MessageKey;
  intro: MessageKey;
  submitLabel: MessageKey;
  versioned?: boolean;
}) {
  const { send, onDone } = useOnRequest(request);
  return (
    <Command
      id={id}
      heading={t(heading)}
      intro={t(intro)}
      request={request}
      submitLabel={t(submitLabel)}
      prepare={(): Body => (versioned ? { version: request.version } : {})}
      send={send(path)}
      onDone={onDone}
    />
  );
}

const WEEK = 7;

function SettlementPermit({ request }: { request: CertificateRequest }) {
  const queryClient = useQueryClient();
  const [expires, setExpires] = useState(dayAfter(WEEK));
  const [problem, setProblem] = useState<string | undefined>();
  const [issued, setIssued] = useState<Permit | null>(null);
  if (issued) {
    return (
      <Alert tone="success">
        {t("certificates.settlementIssued")}{" "}
        <Link to={`/permits/${issued.id}`} className="text-link">
          {t("permit.title")} <Latin>{issued.number}</Latin>
        </Link>
      </Alert>
    );
  }
  return (
    <Command
      id="certificate-settlement"
      heading={t("certificates.settlement")}
      intro={t("certificates.settlementIntro")}
      request={request}
      submitLabel={t("certificates.settlementSubmit")}
      prepare={() => {
        const found = !expires || expires < dayAfter(0) ? t("certificates.expiresPast") : undefined;
        setProblem(found);
        return found ? null : { enrollment_id: request.enrollment, expires_on: expires };
      }}
      send={(body) => api<Permit>("/permits/settlement/", { method: "POST", body })}
      onDone={(permit) => {
        setIssued(permit);
        void queryClient.invalidateQueries({ queryKey: ["permits"] });
      }}
    >
      {(fieldError) => (
        <Field
          id="settlement-expires"
          type="date"
          label={t("certificates.expiresOn")}
          min={dayAfter(0)}
          value={expires}
          onChange={(event) => setExpires(event.target.value)}
          error={problem ?? fieldError("expires_on")}
        />
      )}
    </Command>
  );
}

/** The terms of the open years: the fee is raised on one the registrar names. */
function useOpenTerms() {
  const years = useYears();
  const terms = (years.data ?? [])
    .filter((year) => year.status === "open")
    .flatMap((year) =>
      year.terms.map((term) => ({ id: term.id, label: `${year.name} · ${term.half_label}` })),
    );
  return { terms, years };
}

function FeePermit({ request, again }: { request: CertificateRequest; again: boolean }) {
  const { send, onDone } = useOnRequest(request);
  const { terms, years } = useOpenTerms();
  const [term, setTerm] = useState("");
  const [expires, setExpires] = useState(dayAfter(WEEK));
  const [problems, setProblems] = useState<{ term_id?: string; expires_on?: string }>({});

  if (!again && years.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  return (
    <Command
      id="certificate-fee"
      heading={t(again ? "certificates.feeAgain" : "certificates.fee")}
      intro={t(again ? "certificates.feeAgainIntro" : "certificates.feeIntro")}
      request={request}
      submitLabel={t("certificates.feeSubmit")}
      prepare={() => {
        const found: typeof problems = {};
        if (!again && !term) {
          found.term_id = t("certificates.termRequired");
        }
        if (!expires || expires < dayAfter(0)) {
          found.expires_on = t("certificates.expiresPast");
        }
        setProblems(found);
        if (Object.keys(found).length > 0) {
          return null;
        }
        const body: Body = { expires_on: expires };
        return again ? body : { ...body, term_id: Number(term) };
      }}
      send={send("fee-permit")}
      onDone={onDone}
    >
      {(fieldError) => (
        <>
          {!again && (
            <SelectField
              id="fee-term"
              label={t("certificates.feeTerm")}
              hint={t("certificates.feeTermHint")}
              value={term}
              onChange={(event) => setTerm(event.target.value)}
              error={problems.term_id ?? fieldError("term_id")}
            >
              <option value="">{t("certificates.chooseTerm")}</option>
              {terms.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.label}
                </option>
              ))}
            </SelectField>
          )}
          <Field
            id="fee-expires"
            type="date"
            label={t("certificates.expiresOn")}
            min={dayAfter(0)}
            value={expires}
            onChange={(event) => setExpires(event.target.value)}
            error={problems.expires_on ?? fieldError("expires_on")}
          />
        </>
      )}
    </Command>
  );
}

const OUTCOMES = ["eligible", "incomplete", "ineligible"] as const;
type Outcome = (typeof OUTCOMES)[number];

function Decide({ request }: { request: CertificateRequest }) {
  const { send, onDone } = useOnRequest(request);
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [reason, setReason] = useState("");
  const [problems, setProblems] = useState<{ outcome?: string; reason?: string }>({});
  return (
    <Command
      id="certificate-decide"
      heading={t("certificates.decide")}
      intro={t("certificates.decideIntro")}
      request={request}
      submitLabel={t("certificates.decideSubmit")}
      prepare={() => {
        const tidied = tidy(reason);
        const found: typeof problems = {};
        if (!outcome) {
          found.outcome = t("certificates.outcomeRequired");
        } else if (outcome !== "eligible" && !tidied) {
          found.reason = t(
            outcome === "incomplete" ? "certificates.missingRequired" : "certificates.reasonRequired",
          );
        }
        if (tidied.length > REASON_LENGTH) {
          found.reason = t("certificates.reasonTooLong");
        }
        setProblems(found);
        return Object.keys(found).length > 0 ? null : { outcome, reason: tidied };
      }}
      send={send("decide")}
      onDone={onDone}
    >
      {(fieldError) => (
        <>
          <SelectField
            id="decide-outcome"
            label={t("certificates.outcome")}
            value={outcome}
            onChange={(event) => setOutcome(event.target.value as Outcome | "")}
            error={problems.outcome ?? fieldError("outcome")}
          >
            <option value="">{t("certificates.chooseOutcome")}</option>
            {OUTCOMES.map((one) => (
              <option key={one} value={one}>
                {t(`certificates.outcome.${one}`)}
              </option>
            ))}
          </SelectField>
          <TextAreaField
            id="decide-reason"
            label={t("certificates.decideReason")}
            hint={t("certificates.decideReasonHint")}
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            error={problems.reason ?? fieldError("reason")}
          />
        </>
      )}
    </Command>
  );
}

/** The day finance confirmed the fee: nothing is printed before it. */
function readyOn(request: CertificateRequestDetail): string {
  const step = [...request.transitions].reverse().find((one) => one.to_status === "ready_to_print");
  return step ? step.at.slice(0, 10) : dayAfter(0);
}

function RecordPrint({ request }: { request: CertificateRequestDetail }) {
  const { send, onDone } = useOnRequest(request);
  const today = dayAfter(0);
  const earliest = readyOn(request);
  const [day, setDay] = useState(today);
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<{ printed_on?: string; note?: string }>({});
  return (
    <Command
      id="certificate-print"
      heading={t("certificates.print")}
      intro={t("certificates.printIntro")}
      request={request}
      submitLabel={t("certificates.printSubmit")}
      prepare={() => {
        const tidied = tidy(note);
        const found: typeof problems = {};
        if (!day || day > today) {
          found.printed_on = t("certificates.dayFuture");
        } else if (day < earliest) {
          found.printed_on = t("certificates.printedBeforeReady");
        }
        if (tidied.length > NOTE_LENGTH) {
          found.note = t("certificates.noteTooLong");
        }
        setProblems(found);
        return Object.keys(found).length > 0 ? null : { printed_on: day, note: tidied };
      }}
      send={send("record-print")}
      onDone={onDone}
    >
      {(fieldError) => (
        <>
          <Field
            id="print-day"
            type="date"
            label={t("certificates.printedOn")}
            min={earliest}
            max={today}
            value={day}
            onChange={(event) => setDay(event.target.value)}
            error={problems.printed_on ?? fieldError("printed_on")}
          />
          <Field
            id="print-note"
            label={t("certificates.printNote")}
            hint={t("certificates.printNoteHint")}
            autoComplete="off"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            error={problems.note ?? fieldError("note")}
          />
        </>
      )}
    </Command>
  );
}

function Deliver({ request }: { request: CertificateRequest }) {
  const { send, onDone } = useOnRequest(request);
  const today = dayAfter(0);
  const earliest = request.printed_on ?? today;
  const [day, setDay] = useState(today);
  const [receiver, setReceiver] = useState("");
  const [problems, setProblems] = useState<{ delivered_on?: string; received_by?: string }>({});
  return (
    <Command
      id="certificate-deliver"
      heading={t("certificates.deliver")}
      intro={t("certificates.deliverIntro")}
      request={request}
      submitLabel={t("certificates.deliverSubmit")}
      prepare={() => {
        const tidied = tidy(receiver);
        const found: typeof problems = {};
        if (!tidied) {
          found.received_by = t("certificates.receiverRequired");
        } else if (tidied.length > NAME_LENGTH) {
          found.received_by = t("certificates.nameTooLong");
        }
        if (!day || day > today) {
          found.delivered_on = t("certificates.dayFuture");
        } else if (day < earliest) {
          found.delivered_on = t("certificates.deliveredBeforePrinted");
        }
        setProblems(found);
        return Object.keys(found).length > 0 ? null : { delivered_on: day, received_by: tidied };
      }}
      send={send("deliver")}
      onDone={onDone}
    >
      {(fieldError) => (
        <>
          <Field
            id="deliver-receiver"
            label={t("certificates.receivedBy")}
            hint={t("certificates.receivedByHint")}
            autoComplete="off"
            value={receiver}
            onChange={(event) => setReceiver(event.target.value)}
            error={problems.received_by ?? fieldError("received_by")}
          />
          <Field
            id="deliver-day"
            type="date"
            label={t("certificates.deliveredOn")}
            min={earliest}
            max={today}
            value={day}
            onChange={(event) => setDay(event.target.value)}
            error={problems.delivered_on ?? fieldError("delivered_on")}
          />
        </>
      )}
    </Command>
  );
}

function Cancel({ request }: { request: CertificateRequest }) {
  const { send, onDone } = useOnRequest(request);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | undefined>();
  if (!open) {
    return (
      <Button variant="secondary" className="justify-self-start" onClick={() => setOpen(true)}>
        {t("certificates.cancel")}
      </Button>
    );
  }
  return (
    <Command
      id="certificate-cancel"
      heading={t("certificates.cancel")}
      intro={t("certificates.cancelIntro")}
      request={request}
      variant="danger"
      submitLabel={t("certificates.cancelSubmit")}
      prepare={() => {
        const tidied = tidy(reason);
        const found = !tidied
          ? t("certificates.reasonRequired")
          : tidied.length > REASON_LENGTH
            ? t("certificates.reasonTooLong")
            : undefined;
        setProblem(found);
        return found ? null : { reason: tidied };
      }}
      send={send("cancel")}
      onDone={onDone}
    >
      {(fieldError) => (
        <TextAreaField
          id="cancel-reason"
          label={t("certificates.cancelReason")}
          rows={2}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          error={problem ?? fieldError("reason")}
        />
      )}
    </Command>
  );
}

// The request.

function Tracking({ request }: { request: CertificateRequestDetail }) {
  return (
    <section aria-labelledby="certificate-tracking" className={CARD}>
      <h2 id="certificate-tracking" className="m-0 text-lg font-semibold text-heading">
        {t("certificates.tracking")}
      </h2>
      <ol className="m-0 grid gap-2 ps-5" aria-label={t("certificates.tracking")}>
        {request.transitions.map((step) => (
          <li key={step.id}>
            <span className="font-semibold">{step.to_label}</span>
            {" · "}
            {step.office_label} · {step.actor} · {formatDateTime(step.at)}
            {step.reason && <span className="block text-sm text-muted">{step.reason}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Registrations({ request }: { request: CertificateRequestDetail }) {
  if (request.registrations.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby="certificate-terms" className={CARD}>
      <h2 id="certificate-terms" className="m-0 text-lg font-semibold text-heading">
        {t("certificates.terms")}
      </h2>
      <TableScroll label={t("certificates.terms")}>
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="text-start text-muted">
              <th className="p-2 text-start">{t("certificates.termYear")}</th>
              <th className="p-2 text-start">{t("certificates.termHalf")}</th>
              <th className="p-2 text-start">{t("certificates.termSemester")}</th>
              <th className="p-2 text-start">{t("certificates.termLevel")}</th>
              <th className="p-2 text-start">{t("certificates.termKind")}</th>
              <th className="p-2 text-start">{t("certificates.termDecision")}</th>
            </tr>
          </thead>
          <tbody>
            {request.registrations.map((row, index) => (
              <tr key={index} className="border-t border-line">
                <td className="p-2">{row.year}</td>
                <td className="p-2">{row.half_label}</td>
                <td className="p-2">{formatCount(row.semester_no)}</td>
                <td className="p-2">{formatCount(row.level_no)}</td>
                <td className="p-2">{row.kind_label}</td>
                <td className="p-2">{row.academic_decision_label || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </section>
  );
}

function Actions({ request }: { request: CertificateRequestDetail }) {
  const { can } = usePermissions();
  const writes = can("students.write");
  const collects = can("payments.collect");
  const decides = can("certificates.decide");
  const status = request.status;
  const feeCancelled =
    request.fee !== null && request.fee.permit_id !== null && request.fee.permit_status === "cancelled";
  const key = `${request.status}-${request.version}`;
  return (
    <>
      {writes && isEditable(request) && (
        <ButtonLink to={`/certificates/${request.id}/edit`}>
          {t("certificates.change")}
        </ButtonLink>
      )}
      {writes && status === "submitted" && (
        <Step
          key={`refer-${key}`}
          id="certificate-refer-finance"
          path="refer-to-finance"
          request={request}
          heading="certificates.referFinance"
          intro="certificates.referFinanceIntro"
          submitLabel="certificates.referFinanceSubmit"
          versioned
        />
      )}
      {writes && status === "settlement" && (
        <>
          <SettlementPermit key={`settle-${key}`} request={request} />
          <Step
            key={`refer-again-${key}`}
            id="certificate-refer-again"
            path="refer-to-finance"
            request={request}
            heading="certificates.referAgain"
            intro="certificates.referAgainIntro"
            submitLabel="certificates.referFinanceSubmit"
            versioned
          />
        </>
      )}
      {collects && status === "finance_review" && (
        <Step
          key={`review-${key}`}
          id="certificate-review"
          path="review-dues"
          request={request}
          heading="certificates.review"
          intro="certificates.reviewIntro"
          submitLabel="certificates.reviewSubmit"
        />
      )}
      {writes && (status === "cleared" || status === "returned_to_registrar") && (
        <Step
          key={`refer-academic-${key}`}
          id="certificate-refer-academic"
          path="refer-to-academic"
          request={request}
          heading="certificates.referAcademic"
          intro="certificates.referAcademicIntro"
          submitLabel="certificates.referAcademicSubmit"
          versioned
        />
      )}
      {decides && status === "academic_review" && <Decide key={`decide-${key}`} request={request} />}
      {writes && status === "eligible" && <FeePermit key={`fee-${key}`} request={request} again={false} />}
      {writes && status === "fee_due" && feeCancelled && (
        <FeePermit key={`fee-again-${key}`} request={request} again />
      )}
      {collects && status === "fee_due" && (
        <Step
          key={`confirm-${key}`}
          id="certificate-confirm"
          path="confirm-fee"
          request={request}
          heading="certificates.confirm"
          intro="certificates.confirmIntro"
          submitLabel="certificates.confirmSubmit"
        />
      )}
      {writes && status === "ready_to_print" && <RecordPrint key={`print-${key}`} request={request} />}
      {writes && status === "printed" && <Deliver key={`deliver-${key}`} request={request} />}
      {writes && isCancellable(request) && <Cancel key={`cancel-${key}`} request={request} />}
    </>
  );
}

const ARRIVED: Record<"written" | "changed", MessageKey> = {
  written: "certificates.written",
  changed: "certificates.changed",
};

export function CertificateRequestPage() {
  const id = Number(useParams().id);
  const arrival = useArrival<"written" | "changed">();
  const { can } = usePermissions();
  const request = useCertificateRequest(id);

  if (request.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  if (request.error) {
    return <NotFound error={request.error} />;
  }
  const found = request.data;
  const arrived = !isEditable(found) ? null : arrival.written ? "written" : arrival.changed ? "changed" : null;

  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{title(found)}</h1>
        <StatusBadge status={CERTIFICATE_STATE[found.status]} />
      </div>
      {arrived && <Alert tone="success">{t(ARRIVED[arrived])}</Alert>}
      {found.waits_on_label && (
        <p className="m-0 text-muted" role="status">
          {t("certificates.waitsOn")}: {found.waits_on_label}
        </p>
      )}

      <section aria-labelledby="certificate-facts" className={CARD}>
        <h2 id="certificate-facts" className="m-0 text-lg font-semibold text-heading">
          {t("certificates.details")}
        </h2>
        <Facts>
          <Fact label={t("certificates.kind")}>{found.kind_name}</Fact>
          <Fact label={t("certificates.student")}>
            {can("students.read") ? (
              <Link to={`/students/${found.student_id}`} className="text-link">
                <Latin>{found.system_no}</Latin>
              </Link>
            ) : (
              <Latin>{found.system_no}</Latin>
            )}{" "}
            · {found.admin_status_label}
          </Fact>
          <Fact label={t("certificates.program")}>
            {found.program} · {found.department}
          </Fact>
          <Fact label={t("certificates.nameAr")}>{found.name_ar}</Fact>
          <Fact label={t("certificates.nameEn")}>
            <Latin>{found.name_en}</Latin>
          </Fact>
          <Fact label={t("certificates.specialisation")}>{found.specialisation}</Fact>
          {found.needs_passport && (
            <Fact label={t("certificates.passport")}>
              <Latin>{found.passport_no}</Latin>
            </Fact>
          )}
          <Fact label={t("certificates.version")}>{formatCount(found.version)}</Fact>
          <Fact label={t("certificates.preparedBy")}>
            {found.created_by} · {formatDateTime(found.created_at)}
          </Fact>
        </Facts>
      </section>

      {found.dues && (
        <section aria-labelledby="certificate-dues" className={CARD}>
          <h2 id="certificate-dues" className="m-0 text-lg font-semibold text-heading">
            {t("certificates.dues")}
          </h2>
          <Facts>
            <Fact label={t("certificates.duesOutcome")}>{found.dues.outcome_label}</Fact>
            {found.dues.owed !== null && found.dues.currency !== null && (
              <Fact label={t("certificates.duesOwed")}>
                <Money amount={found.dues.owed} currency={found.dues.currency} />
              </Fact>
            )}
            <Fact label={t("certificates.reviewedBy")}>
              {found.dues.reviewed_by} · {formatDateTime(found.dues.reviewed_at)}
            </Fact>
          </Facts>
        </section>
      )}

      {found.fee && (
        <section aria-labelledby="certificate-fee-facts" className={CARD}>
          <h2 id="certificate-fee-facts" className="m-0 text-lg font-semibold text-heading">
            {t("certificates.feeFacts")}
          </h2>
          <Facts>
            {found.fee.total !== null && found.fee.currency !== null && (
              <Fact label={t("certificates.feeTotal")}>
                <Money amount={found.fee.total} currency={found.fee.currency} />
              </Fact>
            )}
            {found.fee.paid !== null && found.fee.currency !== null && (
              <Fact label={t("certificates.feePaid")}>
                <Money amount={found.fee.paid} currency={found.fee.currency} />
              </Fact>
            )}
            <Fact label={t("certificates.feeTerm")}>{found.fee.term}</Fact>
            <Fact label={t("certificates.feePermit")}>
              {found.fee.permit_id !== null && found.fee.permit_number !== null ? (
                <>
                  {can("students.read") ? (
                    <Link to={`/permits/${found.fee.permit_id}`} className="text-link">
                      <Latin>{found.fee.permit_number}</Latin>
                    </Link>
                  ) : (
                    <Latin>{found.fee.permit_number}</Latin>
                  )}{" "}
                  · {found.fee.permit_status_label}
                </>
              ) : (
                t("certificates.feeByCredit")
              )}
            </Fact>
          </Facts>
        </section>
      )}

      {found.printed_on && (
        <section aria-labelledby="certificate-printed" className={CARD}>
          <h2 id="certificate-printed" className="m-0 text-lg font-semibold text-heading">
            {t("certificates.printing")}
          </h2>
          <Facts>
            <Fact label={t("certificates.printedOn")}>{formatDate(found.printed_on)}</Fact>
            {found.print_note && (
              <Fact label={t("certificates.printNote")}>{found.print_note}</Fact>
            )}
            {found.delivered_on && (
              <Fact label={t("certificates.deliveredOn")}>{formatDate(found.delivered_on)}</Fact>
            )}
            {found.received_by && (
              <Fact label={t("certificates.receivedBy")}>{found.received_by}</Fact>
            )}
          </Facts>
        </section>
      )}

      {found.status === "cancelled" && (
        <Alert tone="warning">
          {t("certificates.cancelledBecause")}: {found.cancel_reason}
        </Alert>
      )}

      <Actions request={found} />
      <Registrations request={found} />
      <Tracking request={found} />

      <Link to="/certificates" className="text-base text-link">
        {t("certificates.backToList")}
      </Link>
    </>
  );
}
