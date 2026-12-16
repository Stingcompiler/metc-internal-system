import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError, outOfReach } from "../api/client";
import type { Schemas } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import type { Program, Tariff } from "../api/college";
import { draftKey, draftsKey, dropDraft, keepDraft, readDraft, ROSTER_DRAFT } from "../api/drafts";
import type { Draft, RosterValues } from "../api/drafts";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import {
  downloadRosterTemplate,
  ROSTER_STATE,
  rostersKey,
  ROW_OUTCOME,
  useRoster,
  useRosters,
} from "../api/rosters";
import type { RosterDetail, RosterRow } from "../api/rosters";
import { useCertificateTypes } from "../api/students";
import { formatCount, formatDateTime, parseAmount } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { useOnline } from "../ui/ConnectionNotice";
import { Fact, Facts, Latin } from "../ui/Facts";
import { FileField } from "../ui/FileField";
import { currencyName, Money } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";
import { TableScroll } from "../ui/TableScroll";
import { useArrival } from "../ui/useArrival";
import { CARD, CELL } from "./registryParts";

/** The blank list, for whoever has no file of the college's to start from. */
function TemplateDownload() {
  const [failed, setFailed] = useState<string>();
  return (
    <div className="grid gap-2">
      <div>
        <Button
          variant="secondary"
          onClick={() => {
            setFailed(undefined);
            downloadRosterTemplate().catch((error: unknown) =>
              setFailed(error instanceof Error ? error.message : t("error.unexpected")),
            );
          }}
        >
          {t("rosters.template")}
        </Button>
      </div>
      {failed && <Alert tone="danger">{failed}</Alert>}
    </div>
  );
}

type Kind = RosterDetail["kind"];
type Name =
  | "program_id"
  | "admission_year_id"
  | "study_start_year_id"
  | "prior_certificate_type_id"
  | "tuition_annual";
type Problems = Partial<Record<Name | "file", string>>;

/** Opens the upload on this account's draft of a list, if the device keeps one. */
function Upload() {
  const me = useAccount();
  const draft = useQuery({
    queryKey: draftKey(ROSTER_DRAFT, me.id),
    queryFn: () => readDraft<RosterValues>(ROSTER_DRAFT, me.id),
    staleTime: Infinity,
    gcTime: 0,
  });
  // A discarded draft leaves a new form: nothing the old one held survives it.
  const [round, setRound] = useState(0);
  if (draft.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  return (
    <UploadForm
      key={round}
      restored={round === 0 ? (draft.data ?? null) : null}
      onDiscarded={() => setRound((before) => before + 1)}
    />
  );
}

/** The college's file, with what is the same for every student in it. */
function UploadForm({
  restored,
  onDiscarded,
}: {
  restored: Draft<RosterValues> | null;
  onDiscarded: () => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const me = useAccount();
  const online = useOnline();
  const was = restored?.values;
  const [file, setFile] = useState<File | null>(() =>
    was ? new File([was.file.bytes], was.file.name, { type: was.file.type }) : null,
  );
  const [kind, setKind] = useState<Kind>(was?.kind ?? "new");
  const [chosenDepartment, setChosenDepartment] = useState(was?.department ?? "");
  const [programId, setProgramId] = useState(was?.programId ?? "");
  const [chosenYear, setChosenYear] = useState(was?.year ?? "");
  // Until it is chosen, the study of an old student began in the year they were admitted.
  const [chosenStart, setChosenStart] = useState(was?.start ?? "");
  const [certificateId, setCertificateId] = useState(was?.certificateId ?? "");
  const [tuition, setTuition] = useState(was?.tuition ?? "");
  // Whether the tuition was typed. Until then it follows the program's tariff.
  const [tuitionTyped, setTuitionTyped] = useState(was?.tuitionTyped ?? false);
  const [problems, setProblems] = useState<Problems>({});
  // The draft on the device, "lost" where the device keeps none, and whether it was kept now.
  const [kept, setKept] = useState<Draft<RosterValues> | null | "lost">(restored);
  const [keptNow, setKeptNow] = useState(false);
  const draft = kept === "lost" ? null : kept;
  // Kept a moment ago and not touched since: a change after it is not in the draft yet.
  const saved =
    keptNow &&
    draft !== null &&
    draft.values.kind === kind &&
    draft.values.department === chosenDepartment &&
    draft.values.programId === programId &&
    draft.values.year === chosenYear &&
    draft.values.start === chosenStart &&
    draft.values.certificateId === certificateId &&
    draft.values.tuition === tuition &&
    draft.values.file.name === file?.name;

  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
  const years = useYears();
  const certificates = useCertificateTypes();
  // A registrar of one department, or a college with one open year, has nothing to choose.
  const onlyDepartment = departments.data?.length === 1 ? departments.data[0] : undefined;
  const departmentId = chosenDepartment || (onlyDepartment ? String(onlyDepartment.id) : "");
  // New students are admitted into an open year. Old ones were admitted in a closed one,
  // and the terms behind them are those of the closed years since their study began.
  const old = kind === "old";
  const cohorts = years.data?.filter((year) => (year.status === "closed") === old) ?? [];
  const yearId =
    chosenYear || (!old && cohorts.length === 1 ? String(cohorts[0]?.id) : "");
  const admission = cohorts.find((year) => String(year.id) === yearId);
  // No one's study begins in a year the college did not study in.
  const starts = admission
    ? cohorts.filter((year) => year.studied && year.start_year >= admission.start_year)
    : [];
  const startId = chosenStart || yearId;
  const programs = useQuery({
    queryKey: ["programs", "of-department", departmentId],
    queryFn: () =>
      api<Listing<Program>>(pagePath("/college/programs/", { department: departmentId })),
    enabled: departmentId !== "",
  });
  const tariffs = useQuery({
    queryKey: ["programs", "tariffs", Number(programId)],
    queryFn: () => api<Tariff[]>(`/college/programs/${programId}/tariffs/`),
    enabled: programId !== "",
  });
  const certificate = certificates.data?.find((kind) => String(kind.id) === certificateId);
  const tariff = tariffs.data?.find(
    (row) => String(row.cohort_year.id) === yearId && row.currency === certificate?.currency,
  );
  const tariffAmount = tariff?.annual_amount ?? "";
  useEffect(() => {
    if (!tuitionTyped) {
      setTuition(tariffAmount);
    }
  }, [tariffAmount, tuitionTyped]);

  function forgetDraft() {
    queryClient.setQueryData(draftKey(ROSTER_DRAFT, me.id), null);
    void queryClient.invalidateQueries({ queryKey: draftsKey(me.id) });
  }

  // The list and its choices as they stand, kept on this device for the employee to send
  // later. Nothing is uploaded and no line is checked by keeping them.
  async function keep(unanswered: boolean) {
    if (!file) {
      return;
    }
    let bytes: ArrayBuffer;
    try {
      bytes = await file.arrayBuffer();
    } catch {
      // The file can no longer be read, as when it was on a stick taken out since.
      setKept("lost");
      setKeptNow(false);
      return;
    }
    const saved = await keepDraft<RosterValues>(ROSTER_DRAFT, me.id, {
      kind,
      department: chosenDepartment,
      programId,
      year: chosenYear,
      start: chosenStart,
      certificateId,
      tuition,
      tuitionTyped: true,
      file: { name: file.name, type: file.type, bytes },
      unanswered,
    });
    queryClient.setQueryData(draftKey(ROSTER_DRAFT, me.id), saved);
    void queryClient.invalidateQueries({ queryKey: draftsKey(me.id) });
    setKept(saved ?? "lost");
    setKeptNow(saved !== null);
  }

  async function discard() {
    await dropDraft(ROSTER_DRAFT);
    forgetDraft();
    onDiscarded();
  }

  const upload = useMutation({
    mutationFn: (form: FormData) => api<RosterDetail>("/rosters/", { method: "POST", body: form }),
    onSuccess: async (roster) => {
      // Uploaded, the draft has done its work. A refusal keeps it, to be corrected and sent.
      await dropDraft(ROSTER_DRAFT);
      forgetDraft();
      queryClient.setQueryData([...rostersKey, "one", roster.id], roster);
      await queryClient.invalidateQueries({ queryKey: [...rostersKey, "list"] });
      await navigate(`/rosters/${roster.id}`, { state: { uploaded: true } });
    },
    // The server did not answer: the list is kept rather than lost. Whether it took the
    // list is not known, and the draft says to look before sending again.
    onError: (error) => {
      if (outOfReach(error)) {
        void keep(true);
      }
    },
  });
  const failure =
    upload.error instanceof ApiError && !outOfReach(upload.error) ? upload.error : null;
  const fieldError = (name: Name | "file") => problems[name] ?? failure?.fieldErrors[name]?.[0];

  function submit(event: FormEvent) {
    event.preventDefault();
    const amount = parseAmount(tuition);
    const found: Problems = {};
    if (!file) found.file = t("rosters.fileRequired");
    if (!programId) found.program_id = t("field.required");
    if (!yearId) found.admission_year_id = t("field.required");
    if (old && !startId) found.study_start_year_id = t("field.required");
    if (!certificateId) found.prior_certificate_type_id = t("field.required");
    if (!tuition.trim()) found.tuition_annual = t("field.required");
    else if (amount === null || Number(amount) <= 0) found.tuition_annual = t("money.invalid");
    setProblems(found);
    if (!file || amount === null || Object.keys(found).length > 0) return;
    if (!online) {
      void keep(draft?.values.unanswered ?? false);
      return;
    }
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    form.append("program_id", programId);
    form.append("admission_year_id", yearId);
    if (old) form.append("study_start_year_id", startId);
    form.append("prior_certificate_type_id", certificateId);
    form.append("tuition_annual", amount);
    upload.mutate(form);
  }

  return (
    <form onSubmit={submit} noValidate className={CARD} aria-labelledby="rosters-upload">
      <h2 id="rosters-upload" className="m-0 text-lg font-semibold text-heading">
        {t("rosters.upload")}
      </h2>
      <p className="m-0 text-base text-muted">{t("rosters.uploadHint")}</p>
      {isGeneral(failure) && <Alert tone="danger">{failure.message}</Alert>}
      {kept === "lost" && <Alert tone="warning">{t("rosters.draftNotKept")}</Alert>}
      {!online && kept !== "lost" && !saved && <Alert tone="warning">{t("rosters.offline")}</Alert>}
      {draft && (
        <div className="grid justify-items-start gap-2">
          <Alert tone={saved ? "success" : "info"}>
            {t(saved ? "rosters.draftKept" : "rosters.draftRestored")}{" "}
            {t(online ? "rosters.draftSendNow" : "rosters.draftSendLater")} {t("draft.number")}{" "}
            {draft.number} · <bdi>{draft.values.file.name}</bdi> · {t("draft.savedAt")}{" "}
            {formatDateTime(draft.savedAt)} · {t("draft.until")} {formatDateTime(draft.expiresAt)}.
          </Alert>
          {draft.values.unanswered && (
            <Alert tone="warning">{t("rosters.draftMaybeArrived")}</Alert>
          )}
          <Button variant="secondary" onClick={() => void discard()}>
            {t("draft.discard")}
          </Button>
        </div>
      )}
      <SelectField
        id="rosters-kind"
        label={t("rosters.kind")}
        hint={t(old ? "rosters.kindHint.old" : "rosters.kindHint.new")}
        value={kind}
        onChange={(event) => {
          setKind(event.target.value === "old" ? "old" : "new");
          setChosenYear("");
          setChosenStart("");
        }}
      >
        <option value="new">{t("rosters.kind.new")}</option>
        <option value="old">{t("rosters.kind.old")}</option>
      </SelectField>
      {old && years.data && cohorts.length === 0 && (
        <Alert tone="warning">{t("rosters.noClosedYears")}</Alert>
      )}
      {/* Asked only once the departments say there is a choice, so no field moves. */}
      {!departments.isPending && !onlyDepartment && (
        <SelectField
          id="rosters-department"
          label={t("programs.department")}
          value={departmentId}
          onChange={(event) => {
            setChosenDepartment(event.target.value);
            setProgramId("");
          }}
        >
          <option value="">{t("programNew.chooseDepartment")}</option>
          {departments.data?.map((entry) => (
            <option key={entry.id} value={entry.id}>
              {entry.name}
            </option>
          ))}
        </SelectField>
      )}
      <SelectField
        id="rosters-program"
        label={t("enrollment.program")}
        value={programId}
        onChange={(event) => setProgramId(event.target.value)}
        error={fieldError("program_id")}
      >
        <option value="">
          {t(departmentId ? "admit.chooseProgram" : "admit.chooseDepartmentFirst")}
        </option>
        {programs.data?.results
          .filter((program) => program.is_active)
          .map((program) => (
            <option key={program.id} value={program.id}>
              {program.name} ({program.degree_label})
            </option>
          ))}
      </SelectField>
      <SelectField
        id="rosters-year"
        label={t("enrollment.admissionYear")}
        hint={t(old ? "rosters.yearHint.old" : "rosters.yearHint")}
        value={yearId}
        onChange={(event) => {
          setChosenYear(event.target.value);
          setChosenStart("");
        }}
        error={fieldError("admission_year_id")}
      >
        <option value="">{t("admit.chooseYear")}</option>
        {cohorts.map((year) => (
          <option key={year.id} value={year.id}>
            {year.name}
          </option>
        ))}
      </SelectField>
      {old && (
        <SelectField
          id="rosters-study-start"
          label={t("rosters.studyStart")}
          hint={t("rosters.studyStartHint")}
          value={startId}
          onChange={(event) => setChosenStart(event.target.value)}
          error={fieldError("study_start_year_id")}
        >
          <option value="">{t("admit.chooseYear")}</option>
          {starts.map((year) => (
            <option key={year.id} value={year.id}>
              {year.name}
            </option>
          ))}
        </SelectField>
      )}
      <SelectField
        id="rosters-certificate"
        label={t("student.certificateType")}
        hint={t("rosters.certificateHint")}
        value={certificateId}
        onChange={(event) => setCertificateId(event.target.value)}
        error={fieldError("prior_certificate_type_id")}
      >
        <option value="">{t("admit.chooseCertificate")}</option>
        {certificates.data?.map((kind) => (
          <option key={kind.id} value={kind.id}>
            {kind.name} ({currencyName(kind.currency)})
          </option>
        ))}
      </SelectField>
      {certificate && (
        <MoneyField
          id="rosters-tuition"
          label={t("rosters.tuition")}
          hint={t(tariff ? "rosters.tuitionFromTariff" : "rosters.tuitionNoTariff")}
          currency={certificate.currency}
          value={tuition}
          onChange={(event) => {
            setTuitionTyped(true);
            setTuition(event.target.value);
          }}
          error={fieldError("tuition_annual")}
        />
      )}
      <FileField
        id="rosters-file"
        accept=".xlsx"
        label={t("rosters.file")}
        hint={old ? t("rosters.fileHint.old") : t("rosters.fileHint")}
        file={file}
        onChange={setFile}
        error={fieldError("file")}
      />
      {/* A file input cannot be filled from a draft: the kept file is named beside it. */}
      {draft && file?.name === draft.values.file.name && (
        <p className="m-0 text-sm text-muted">
          {t("rosters.draftFile")}: <bdi>{file.name}</bdi>
        </p>
      )}
      <div>
        <Button type="submit" busy={upload.isPending}>
          {t(online ? "rosters.send" : "rosters.keepDraft")}
        </Button>
      </div>
    </form>
  );
}

/** The lists uploaded so far, and the upload. */
export function RostersPage() {
  const rosters = useRosters();

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("rosters.title")}</h1>
      <p className="m-0 text-base text-muted">{t("rosters.intro")}</p>
      <TemplateDownload />
      <div>
        <ButtonLink to="/rosters/semester-corrections">{t("semesterFile.open")}</ButtonLink>
      </div>
      <Upload />
      <section aria-labelledby="rosters-uploaded" className={CARD}>
        <h2 id="rosters-uploaded" className="m-0 text-lg font-semibold text-heading">
          {t("rosters.uploaded")}
        </h2>
        {rosters.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
        {rosters.error && <Alert tone="danger">{rosters.error.message}</Alert>}
        {rosters.data?.length === 0 && <p className="m-0 text-muted">{t("rosters.none")}</p>}
        {rosters.data && rosters.data.length > 0 && (
          <ul aria-labelledby="rosters-uploaded" className="m-0 grid list-none gap-2 p-0">
            {rosters.data.map((roster) => (
              <li key={roster.id} className="grid gap-1 border-t border-line pt-2">
                <span className="flex flex-wrap items-center gap-2">
                  <Link to={`/rosters/${roster.id}`} className="text-link">
                    <bdi>{roster.file_name}</bdi>
                  </Link>
                  <StatusBadge status={ROSTER_STATE[roster.status]} />
                </span>
                <span className="text-sm text-muted">
                  {roster.kind_label} · {roster.program_name} · {roster.admission_year_name} ·{" "}
                  {roster.uploaded_by} ·{" "}
                  {formatDateTime(roster.uploaded_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

/**
 * Sends the posting again and again while the server says there are lines left: each
 * request works for under a minute and answers with how far it got.
 */
function usePosting(rosterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const step = () => api<RosterDetail>(`/rosters/${rosterId}/post/`, { method: "POST" });
      let roster = await step();
      queryClient.setQueryData([...rostersKey, "one", rosterId], roster);
      while (roster.status === "ready") {
        roster = await step();
        queryClient.setQueryData([...rostersKey, "one", rosterId], roster);
      }
      return roster;
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: rostersKey });
      await queryClient.invalidateQueries({ queryKey: ["students"] });
    },
  });
}

function Posting({ roster }: { roster: RosterDetail }) {
  const posting = usePosting(roster.id);
  const [confirming, setConfirming] = useState(false);
  const { summary } = roster;
  const old = roster.kind === "old";
  return (
    <div className="grid gap-2">
      <p className="m-0 text-base text-muted">
        {t(old ? "rosters.readyHint.old" : "rosters.readyHint")}
      </p>
      <div>
        <Button busy={posting.isPending} onClick={() => setConfirming(true)}>
          {t("rosters.post")}
        </Button>
      </div>
      {posting.isPending && (
        <p className="m-0 text-base text-muted" role="status">
          {t("rosters.working")} {formatCount(summary.opened)} / {formatCount(summary.rows)}
        </p>
      )}
      {posting.error && <Alert tone="danger">{posting.error.message}</Alert>}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("rosters.post")}
        description={t(old ? "rosters.postConfirm.old" : "rosters.postConfirm")}
        confirmLabel={t("rosters.post")}
        onConfirm={() => {
          setConfirming(false);
          posting.mutate();
        }}
      />
    </div>
  );
}

function Found({ row }: { row: RosterRow }) {
  return (
    <span className="grid gap-1">
      <Outcome row={row} />
      {row.notes.length > 0 && (
        <ul className="m-0 grid list-none gap-1 p-0">
          {row.notes.map((note, index) => (
            <li key={index} className="text-warning-text">
              {note.message}
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

function Outcome({ row }: { row: RosterRow }) {
  if (row.problems.length > 0) {
    return (
      <ul className="m-0 grid list-none gap-1 p-0">
        {row.problems.map((problem, index) => (
          <li key={index} className="text-danger-text">
            {problem.message}
          </li>
        ))}
      </ul>
    );
  }
  if (row.outcome === "") {
    return null;
  }
  return (
    <span className="flex flex-wrap items-center gap-2">
      <StatusBadge status={ROW_OUTCOME[row.outcome]} />
      {row.student_id !== null && (
        <Link to={`/students/${row.student_id}`} className="text-link">
          <Latin>{row.system_no}</Latin>
        </Link>
      )}
      {row.refusal && <span>{row.refusal.message}</span>}
    </span>
  );
}

function Flagged({ rows }: { rows: RosterRow[] }) {
  if (rows.length === 0) {
    return <p className="m-0 text-muted">{t("rosters.nothingFlagged")}</p>;
  }
  return (
    <TableScroll label={t("rosters.flagged")}>
      <table className="w-full border-collapse text-base">
        <caption className="sr-only">{t("rosters.flagged")}</caption>
        <thead>
          <tr className="text-sm text-muted">
            <th scope="col" className={CELL}>
              {t("rosters.line")}
            </th>
            <th scope="col" className={CELL}>
              {t("student.nameAr")}
            </th>
            <th scope="col" className={CELL}>
              {t("student.universityNo")}
            </th>
            <th scope="col" className={CELL}>
              {t("rosters.found")}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.row_no}>
              <th scope="row" className={`${CELL} font-normal`}>
                <Latin>{row.row_no}</Latin>
              </th>
              <td className={CELL}>{row.name_ar}</td>
              <td className={CELL}>
                <Latin>{row.university_no}</Latin>
                {row.current_semester !== null && (
                  <span className="block text-sm text-muted">
                    {t("rosters.semester")}: <Latin>{row.current_semester}</Latin>
                  </span>
                )}
              </td>
              <td className={CELL}>
                <Found row={row} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function RosterBody({ roster, uploadedNow }: { roster: RosterDetail; uploadedNow: boolean }) {
  const { summary } = roster;
  return (
    <>
      {uploadedNow && roster.status !== "posted" && (
        <Alert tone={roster.status === "problems" ? "warning" : "success"}>
          {t(roster.status === "problems" ? "rosters.uploadedProblems" : "rosters.uploadedReady")}
        </Alert>
      )}
      <section aria-labelledby="rosters-about" className={CARD}>
        <h2 id="rosters-about" className="m-0 flex flex-wrap items-center gap-2 text-lg font-semibold text-heading">
          {t("rosters.about")}
          <StatusBadge status={ROSTER_STATE[roster.status]} />
        </h2>
        <Facts>
          <Fact label={t("rosters.kind")}>{roster.kind_label}</Fact>
          <Fact label={t("enrollment.program")}>
            {roster.program_name} (<Latin>{roster.department_code}</Latin>)
          </Fact>
          <Fact label={t("enrollment.admissionYear")}>{roster.admission_year_name}</Fact>
          {roster.term_label !== null && (
            <Fact label={t("rosters.term")}>
              {roster.term_label} {roster.admission_year_name}
            </Fact>
          )}
          {roster.study_start_year_name !== null && (
            <Fact label={t("rosters.studyStart")}>{roster.study_start_year_name}</Fact>
          )}
          <Fact label={t("student.certificateType")}>{roster.certificate_name}</Fact>
          <Fact label={t("rosters.tuition")}>
            <Money amount={roster.tuition_annual} currency={roster.currency} />
          </Fact>
          <Fact label={t("rosters.uploadedBy")}>
            {roster.uploaded_by} · {formatDateTime(roster.uploaded_at)}
          </Fact>
          {roster.posted_at && (
            <Fact label={t("rosters.postedBy")}>
              {roster.posted_by} · {formatDateTime(roster.posted_at)}
            </Fact>
          )}
        </Facts>
      </section>

      <section aria-labelledby="rosters-counts" className={CARD}>
        <h2 id="rosters-counts" className="m-0 text-lg font-semibold text-heading">
          {t("rosters.counts")}
        </h2>
        <Facts>
          <Fact label={t("rosters.count.rows")}>{formatCount(summary.rows)}</Fact>
          {summary.with_problems > 0 && (
            <Fact label={t("rosters.count.problems")}>{formatCount(summary.with_problems)}</Fact>
          )}
          {summary.with_notes > 0 && (
            <Fact label={t("rosters.count.notes")}>{formatCount(summary.with_notes)}</Fact>
          )}
          <Fact label={t("rosters.count.onFile")}>{formatCount(summary.on_file)}</Fact>
          {roster.status === "posted" ? (
            <Fact label={t("rosters.count.opened")}>{formatCount(summary.opened)}</Fact>
          ) : (
            <Fact label={t("rosters.count.left")}>{formatCount(summary.left)}</Fact>
          )}
          {summary.refused > 0 && (
            <Fact label={t("rosters.count.refused")}>{formatCount(summary.refused)}</Fact>
          )}
        </Facts>
      </section>

      {roster.status === "problems" && <Alert tone="danger">{t("rosters.problemsHint")}</Alert>}
      {roster.status === "ready" && summary.with_notes > 0 && (
        <Alert tone="warning">{t("rosters.notesHint")}</Alert>
      )}
      {roster.status === "ready" && <Posting roster={roster} />}
      {roster.status === "posted" && (
        <Alert tone="success">
          {t(roster.kind === "old" ? "rosters.postedHint.old" : "rosters.postedHint")}{" "}
          <Link to="/students" className="font-semibold text-success-text">
            {t("rosters.openStudents")}
          </Link>
        </Alert>
      )}

      <section aria-labelledby="rosters-flagged" className={CARD}>
        <h2 id="rosters-flagged" className="m-0 text-lg font-semibold text-heading">
          {t("rosters.flagged")}: {formatCount(roster.flagged.length)}
        </h2>
        <Flagged rows={roster.flagged} />
      </section>
    </>
  );
}

/** One list: what was found in it, whether it was posted, and the lines to look at. */
export function RosterPage() {
  const rosterId = Number(useParams().id);
  const { uploaded } = useArrival<"uploaded">();
  const roster = useRoster(rosterId);

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {roster.data ? <bdi>{roster.data.file_name}</bdi> : t("rosters.one")}
      </h1>
      {roster.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {roster.error && <Alert tone="danger">{roster.error.message}</Alert>}
      {roster.data && <RosterBody roster={roster.data} uploadedNow={Boolean(uploaded)} />}
      <Link to="/rosters" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
