import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { ADMISSION_DRAFT, draftKey, dropDraft, keepDraft, OLD_STUDENT_DRAFT, readDraft } from "../api/drafts";
import type { Draft } from "../api/drafts";
import type { Schemas } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import type { Program, Tariff } from "../api/college";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import { useCertificateTypes } from "../api/students";
import type { Student } from "../api/students";
import { formatCount, formatDateTime, parseAmount } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { Field } from "../ui/Field";
import { currencyName } from "../ui/Money";
import { MoneyField } from "../ui/MoneyField";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";
import { ContactFields, IdentityFields } from "./studentFields";

const PATHS: { value: Schemas["AdmissionPathEnum"]; label: MessageKey }[] = [
  { value: "regular", label: "path.regular" },
  { value: "transfer", label: "path.transfer" },
  { value: "bridging", label: "path.bridging" },
];
const LEVELS = [1, 2, 3, 4, 5];

/** What the registrar types. Choices and dates are text too, empty until made. */
const BLANK = {
  program_id: "",
  prior_certificate_type_id: "",
  prior_certificate_date: "",
  admission_path: "regular",
  prior_qualification: "",
  entry_level_no: "1",
  entry_decision_reference: "",
  name_ar: "",
  name_en: "",
  birth_date: "",
  nationality: "",
  id_document_kind: "",
  id_document_no: "",
  university_no: "",
  phone: "",
  email: "",
  guardian_name: "",
  guardian_phone: "",
  guardian_address: "",
  guardian_occupation: "",
  docs_note: "",
  tuition_annual: "",
};
type Typed = typeof BLANK;
type Name = keyof Typed;

const ALWAYS_REQUIRED: Name[] = [
  "program_id",
  "prior_certificate_type_id",
  "prior_certificate_date",
  "name_ar",
  "name_en",
  "birth_date",
  "nationality",
  "id_document_kind",
  "id_document_no",
  "phone",
  "guardian_name",
  "guardian_phone",
];
// A transfer or bridging student enters by a decision, and the decision is written down.
const REQUIRED_BY_DECISION: Name[] = ["prior_qualification", "entry_decision_reference"];

/**
 * What a draft of the admission keeps on the device: everything typed but the identity
 * document's number, which never leaves the form (plan §11: the passport is not stored).
 */
type Kept = {
  typed: Omit<Typed, "id_document_no">;
  department: string;
  year: string;
  docsComplete: boolean;
  /** An old student's form only: the year study began, and each past term's semester. */
  studyStart?: string;
  past?: Past;
  /** A new student's form only: the term to register in at once, and the semester chosen. */
  term?: string;
  semester?: string;
};
/** The terms studied before the system: a term's id to the semester studied in it. */
type Past = Record<string, string>;

function keptOf(
  typed: Typed,
  department: string,
  year: string,
  docsComplete: boolean,
  studyStart: string,
  past: Past,
  term: string,
  semester: string,
): Kept {
  const rest: Partial<Typed> = { ...typed };
  delete rest.id_document_no;
  return {
    typed: rest as Kept["typed"],
    department,
    year,
    docsComplete,
    studyStart,
    past,
    term,
    semester,
  };
}

/** The semesters a term can hold: the odd ones in a year's first half, the even in its second. */
function semestersOf(half: number, last: number): number[] {
  const all = [];
  for (let semester = half; semester <= last; semester += 2) all.push(semester);
  return all;
}

const FIELDSET = "m-0 grid gap-4 card";
const LEGEND = "px-1 text-lg font-semibold text-heading";

/** The same form for a student who studied before the system: with the terms already studied. */
export function OldStudentPage() {
  return <StudentNewPage old />;
}

/** Opens the admission form on this account's draft, if the device keeps one. */
export function StudentNewPage({ old = false }: { old?: boolean }) {
  const me = useAccount();
  const queryClient = useQueryClient();
  const scope = old ? OLD_STUDENT_DRAFT : ADMISSION_DRAFT;
  const draft = useQuery({
    queryKey: draftKey(scope, me.id),
    queryFn: () => readDraft<Kept>(scope, me.id),
    staleTime: Infinity,
    gcTime: 0,
  });
  // A fresh form is a new form: nothing the old one held survives starting again.
  const [round, setRound] = useState(0);

  if (draft.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
  }
  return (
    <AdmitForm
      key={round}
      old={old}
      scope={scope}
      restored={round === 0 ? (draft.data ?? null) : null}
      onStartOver={async () => {
        await dropDraft(scope);
        queryClient.setQueryData(draftKey(scope, me.id), null);
        setRound((before) => before + 1);
      }}
    />
  );
}

function AdmitForm({
  old,
  scope,
  restored,
  onStartOver,
}: {
  old: boolean;
  scope: string;
  restored: Draft<Kept> | null;
  onStartOver: () => Promise<void>;
}) {
  const me = useAccount();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState<Typed>(() =>
    restored ? { ...BLANK, ...restored.values.typed } : BLANK,
  );
  const [chosenDepartment, setChosenDepartment] = useState(restored?.values.department ?? "");
  const [chosenYear, setChosenYear] = useState(restored?.values.year ?? "");
  const [docsComplete, setDocsComplete] = useState(restored?.values.docsComplete ?? true);
  const [studyStart, setStudyStart] = useState(restored?.values.studyStart ?? "");
  const [past, setPast] = useState<Past>(restored?.values.past ?? {});
  const [chosenTerm, setChosenTerm] = useState(restored?.values.term ?? "");
  const [chosenSemester, setChosenSemester] = useState(restored?.values.semester ?? "");
  const [problems, setProblems] = useState<Partial<Record<string, string>>>({});
  // Whether the registrar has typed anything since the form opened, and where it is kept.
  const [touched, setTouched] = useState(false);
  // Whether the registrar typed the tuition. Until then it follows the program's tariff.
  const [tuitionTyped, setTuitionTyped] = useState(Boolean(restored?.values.typed.tuition_annual));
  const [kept, setKept] = useState<Draft<Kept> | null | "lost">(restored);

  // Once the student is admitted the draft is gone for good: nothing typed before the
  // answer is kept after it, however long this form stays on screen.
  const admitted = useRef(false);

  // Every change is kept on the device a moment after typing stops.
  useEffect(() => {
    if (!touched) {
      return undefined;
    }
    const values = keptOf(
      typed,
      chosenDepartment,
      chosenYear,
      docsComplete,
      studyStart,
      past,
      chosenTerm,
      chosenSemester,
    );
    const timer = window.setTimeout(() => {
      if (admitted.current) {
        return;
      }
      void keepDraft(scope, me.id, values).then((saved) => setKept(saved ?? "lost"));
    }, 400);
    return () => window.clearTimeout(timer);
  }, [
    touched,
    typed,
    chosenDepartment,
    chosenYear,
    docsComplete,
    studyStart,
    past,
    chosenTerm,
    chosenSemester,
    scope,
    me.id,
  ]);

  // Where the device keeps nothing, leaving the page loses what was typed: the browser asks.
  useEffect(() => {
    if (kept !== "lost") {
      return undefined;
    }
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [kept]);

  const departments = useQuery({
    queryKey: ["departments", me.id],
    queryFn: () => api<Schemas["Department"][]>("/college/departments/"),
  });
  const years = useYears();
  const certificates = useCertificateTypes();

  // A registrar of one department, or a college with one open year, has nothing to choose.
  const onlyDepartment = departments.data?.length === 1 ? departments.data[0] : undefined;
  const departmentId = chosenDepartment || (onlyDepartment ? String(onlyDepartment.id) : "");
  const openYears = years.data?.filter((year) => year.status === "open") ?? [];
  // A new student enters an open year. An old one was admitted in any year, the latest first.
  const cohorts = old
    ? [...(years.data ?? [])].sort((a, b) => b.start_year - a.start_year)
    : openYears;
  const yearId = chosenYear || (!old && openYears.length === 1 ? String(openYears[0]?.id) : "");
  // The terms an old student may have studied: those of closed years, from the year study
  // began. A term of an open year is registered from the file, with what it makes due.
  const startedIn = years.data?.find((year) => String(year.id) === (studyStart || yearId));
  const pastYears = old
    ? (years.data ?? [])
        .filter(
          (year) =>
            // A year the college did not study in has no term anyone studied.
            year.status === "closed" &&
            year.studied &&
            (!startedIn || year.start_year >= startedIn.start_year),
        )
        .sort((a, b) => a.start_year - b.start_year)
    : [];
  const pastTerms = pastYears.flatMap((year) =>
    [...year.terms].sort((a, b) => a.half - b.half).map((term) => ({ ...term, year })),
  );
  const studied = pastTerms.filter((term) => past[String(term.id)] !== undefined);

  const programs = useQuery({
    queryKey: ["programs", "of-department", departmentId],
    queryFn: () =>
      api<Listing<Program>>(pagePath("/college/programs/", { department: departmentId })),
    enabled: departmentId !== "",
  });
  const tariffs = useQuery({
    queryKey: ["programs", "tariffs", Number(typed.program_id)],
    queryFn: () => api<Tariff[]>(`/college/programs/${typed.program_id}/tariffs/`),
    enabled: typed.program_id !== "",
  });
  const certificate = certificates.data?.find(
    (kind) => String(kind.id) === typed.prior_certificate_type_id,
  );
  // The program's price for this cohort in this currency: only where the typed tuition starts
  // (2026-12-10: the registrar prices each student by hand).
  const tariff = tariffs.data?.find(
    (row) => String(row.cohort_year.id) === yearId && row.currency === certificate?.currency,
  );
  const tariffAmount = tariff?.annual_amount ?? "";
  // Left empty while the tariff has not answered, the tuition is not sent and the server
  // takes the tariff, or names the tuition as missing if there is none.
  const awaitingTariff = !tuitionTyped && typed.program_id !== "" && tariffs.data === undefined;
  const tuitionBlank = !typed.tuition_annual.trim();
  useEffect(() => {
    if (!tuitionTyped) {
      setTyped((before) => ({ ...before, tuition_annual: tariffAmount }));
    }
  }, [tariffAmount, tuitionTyped]);
  const byDecision = typed.admission_path !== "regular";
  const lastSemester =
    programs.data?.results.find((program) => String(program.id) === typed.program_id)
      ?.last_semester_no ?? 10;

  // The student may be registered at once: in a term of an open year, from the year of
  // admission on, or for an old student from the year study began. The semester starts at the
  // entry level's own for that half of the year, or after the last past term of an old student.
  const admittedIn = openYears.find((year) => String(year.id) === yearId);
  const from = old ? startedIn : admittedIn;
  const nowTerms = openYears
    .filter((year) => from !== undefined && year.start_year >= from.start_year)
    .sort((a, b) => a.start_year - b.start_year)
    .flatMap((year) =>
      [...year.terms].sort((a, b) => a.half - b.half).map((term) => ({ ...term, year })),
    );
  // A term chosen for a year since changed is no term at all.
  const nowTerm = nowTerms.find((term) => String(term.id) === chosenTerm);
  const nowSemesters = nowTerm ? semestersOf(nowTerm.half, lastSemester) : [];
  const entryLevel = byDecision ? Number(typed.entry_level_no) : 1;
  const lastStudied = Math.max(0, ...studied.map((term) => Number(past[String(term.id)])));
  const entrySemester = !nowTerm
    ? 0
    : old
      ? lastStudied + 1
      : entryLevel * 2 - (nowTerm.half === 1 ? 1 : 0);
  const nowSemester = !nowTerm
    ? ""
    : nowSemesters.includes(Number(chosenSemester))
      ? chosenSemester
      : nowSemesters.includes(entrySemester)
        ? String(entrySemester)
        : "";

  /** Ticks a past term as studied, in the semester after the last one ticked before it. */
  function toggleTerm(id: number, half: number) {
    setTouched(true);
    setPast((before) => {
      const key = String(id);
      if (before[key] !== undefined) {
        const rest = { ...before };
        delete rest[key];
        return rest;
      }
      const at = pastTerms.findIndex((term) => term.id === id);
      const earlier = pastTerms
        .slice(0, at)
        .map((term) => Number(before[String(term.id)]))
        .filter((semester) => !Number.isNaN(semester));
      const next = earlier.length ? Math.max(...earlier) + 1 : half;
      const fits = semestersOf(half, lastSemester);
      return { ...before, [key]: String(fits.includes(next) ? next : (fits[0] ?? half)) };
    });
  }

  const admit = useMutation({
    mutationFn: () =>
      api<Student>(old ? "/students/old/" : "/students/", {
        method: "POST",
        body: {
          ...typed,
          ...(old
            ? {
                study_start_year_id: studyStart ? Number(studyStart) : null,
                registrations: studied.map((term) => ({
                  term_id: term.id,
                  semester_no: Number(past[String(term.id)]),
                })),
              }
            : {}),
          ...(nowTerm ? { term_id: nowTerm.id, semester_no: Number(nowSemester) } : {}),
          program_id: Number(typed.program_id),
          admission_year_id: Number(yearId),
          prior_certificate_type_id: Number(typed.prior_certificate_type_id),
          tuition_annual: tuitionBlank ? undefined : parseAmount(typed.tuition_annual),
          // A new admission starts at the first level and carries no decision.
          entry_level_no: byDecision ? Number(typed.entry_level_no) : 1,
          prior_qualification: byDecision ? typed.prior_qualification : "",
          entry_decision_reference: byDecision ? typed.entry_decision_reference : "",
          docs_complete: docsComplete,
          docs_note: docsComplete ? "" : typed.docs_note,
        },
      }),
    onSuccess: async (student) => {
      // Admitted, the draft has done its work. A refusal keeps it, to be corrected and sent.
      admitted.current = true;
      await dropDraft(scope);
      queryClient.setQueryData(draftKey(scope, me.id), null);
      await queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, {
        replace: true,
        state: {
          ...(old ? { openedOld: true } : { admitted: true }),
          registered: nowTerm !== undefined,
        },
      });
    },
  });
  const failure = admit.error instanceof ApiError ? admit.error : null;
  const existing = failure?.currentState.student_id;

  function set(name: Name, value: string) {
    setTouched(true);
    setTyped((before) => ({ ...before, [name]: value }));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: Record<string, string> = {};
    const required = byDecision ? [...ALWAYS_REQUIRED, ...REQUIRED_BY_DECISION] : ALWAYS_REQUIRED;
    for (const name of required) {
      if (!typed[name].trim()) found[name] = t("field.required");
    }
    if (!departmentId) found.department = t("field.required");
    if (!yearId) found.admission_year_id = t("field.required");
    if (!docsComplete && !typed.docs_note.trim()) found.docs_note = t("field.required");
    const tuition = parseAmount(typed.tuition_annual);
    if (tuitionBlank) {
      // An old student's tuition is always typed: the server takes no tariff in its place.
      if (old || !awaitingTariff) found.tuition_annual = t("field.required");
    }
    else if (tuition === null) found.tuition_annual = t("money.invalid");
    else if (Number(tuition) <= 0) found.tuition_annual = t("admit.tuitionPositive");
    if (old && studied.length === 0) found.registrations = t("old.termsRequired");
    if (nowTerm && !nowSemester) found.semester_no = t("field.required");
    setProblems(found);
    if (Object.keys(found).length === 0) {
      admit.mutate();
    }
  }

  const fieldError = (name: string) => problems[name] || failure?.fieldErrors[name]?.[0];
  const text = (name: Name) => ({
    value: typed[name],
    onChange: (event: { target: { value: string } }) => set(name, event.target.value),
    error: fieldError(name),
  });

  const registerNow = (
    <fieldset className={FIELDSET} aria-describedby="admit-term-hint">
      <legend className={LEGEND}>{t("admit.register")}</legend>
      <p id="admit-term-hint" data-field="full" className="m-0 text-base text-muted">
        {t(old ? "old.registerHint" : "admit.registerHint")}
      </p>
      <SelectField
        id="admit-term"
        label={t("register.term")}
        value={nowTerm ? chosenTerm : ""}
        onChange={(event) => {
          setTouched(true);
          setChosenTerm(event.target.value);
          setChosenSemester("");
        }}
        error={fieldError("term_id")}
      >
        <option value="">{t("admit.registerLater")}</option>
        {nowTerms.map((term) => (
          <option key={term.id} value={term.id}>
            {term.half_label} {term.year.name}
          </option>
        ))}
      </SelectField>
      {nowTerm && (
        <SelectField
          id="admit-semester"
          label={t("register.semester")}
          hint={t("register.semesterHint")}
          value={nowSemester}
          onChange={(event) => {
            setTouched(true);
            setChosenSemester(event.target.value);
          }}
          error={fieldError("semester_no")}
        >
          <option value="">{t("register.chooseSemester")}</option>
          {nowSemesters.map((semester) => (
            <option key={semester} value={semester}>
              {t("statement.semester")} {formatCount(semester)} · {t("enrollment.level")}{" "}
              {formatCount(Math.ceil(semester / 2))}
            </option>
          ))}
        </SelectField>
      )}
    </fieldset>
  );

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t(old ? "old.title" : "admit.title")}
      </h1>
      <p className="m-0 text-base text-muted">{t(old ? "old.intro" : "admit.intro")}</p>
      {restored && (
        <Alert tone="info">
          {t("draft.restored")} {restored.number} · {t("draft.savedAt")}{" "}
          {formatDateTime(restored.savedAt)}. {t("draft.retypeId")}{" "}
          <Button variant="secondary" className="mt-2" onClick={() => void onStartOver()}>
            {t("draft.startOver")}
          </Button>
        </Alert>
      )}
      {kept === "lost" ? (
        <Alert tone="warning">{t("draft.notKept")}</Alert>
      ) : (
        kept && (
          <p className="m-0 text-sm text-muted" role="note" aria-label={t("draft.kept")}>
            {t("draft.kept")} {kept.number} · {t("draft.until")} {formatDateTime(kept.expiresAt)}.{" "}
            {t("draft.idNotKept")}
          </p>
        )
      )}
      {!old && years.data && openYears.length === 0 && (
        <Alert tone="warning">{t("admit.noOpenYear")}</Alert>
      )}
      {Object.keys(problems).length > 0 && <Alert tone="danger">{t("form.fix")}</Alert>}
      {isGeneral(failure) && (
        <Alert tone="danger">
          {failure.message}
          {typeof existing === "number" && (
            <>
              {" "}
              <Link to={`/students/${existing}`} className="font-semibold text-danger-text">
                {t("admit.openExisting")}
              </Link>
            </>
          )}
        </Alert>
      )}
      <form onSubmit={submit} noValidate className="grid gap-4">
        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("enrollment.title")}</legend>
          {/* Asked only once the departments say there is a choice: a field shown while they
              load, then taken away for a registrar of one department, would move every field
              after it. */}
          {!departments.isPending && !onlyDepartment && (
            <SelectField
              id="admit-department"
              label={t("programs.department")}
              value={departmentId}
              onChange={(event) => {
                setTouched(true);
                setChosenDepartment(event.target.value);
                set("program_id", "");
              }}
              error={fieldError("department")}
            >
              <option value="">{t("programNew.chooseDepartment")}</option>
              {departments.data?.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.name}
                </option>
              ))}
            </SelectField>
          )}
          <SelectField id="admit-program" label={t("enrollment.program")} {...text("program_id")}>
            <option value="">
              {t(departmentId ? "admit.chooseProgram" : "admit.chooseDepartmentFirst")}
            </option>
            {programs.data?.results
              // A program the college stopped still has the students who studied in it.
              .filter((program) => old || program.is_active)
              .map((program) => (
                <option key={program.id} value={program.id}>
                  {program.name} ({program.degree_label})
                </option>
              ))}
          </SelectField>
          <SelectField
            id="admit-year"
            label={t("enrollment.admissionYear")}
            value={yearId}
            onChange={(event) => {
              setTouched(true);
              setChosenYear(event.target.value);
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
              id="admit-study-start"
              label={t("old.studyStart")}
              hint={t("old.studyStartHint")}
              value={studyStart}
              onChange={(event) => {
                setTouched(true);
                setStudyStart(event.target.value);
              }}
              error={fieldError("study_start_year_id")}
            >
              <option value="">{t("old.sameAsAdmission")}</option>
              {cohorts.map((year) => (
                <option key={year.id} value={year.id}>
                  {year.name}
                </option>
              ))}
            </SelectField>
          )}
          <SelectField
            id="admit-certificate"
            label={t("student.certificateType")}
            hint={t("admit.certificateHint")}
            {...text("prior_certificate_type_id")}
          >
            <option value="">{t("admit.chooseCertificate")}</option>
            {certificates.data?.map((kind) => (
              <option key={kind.id} value={kind.id}>
                {kind.name} ({currencyName(kind.currency)})
              </option>
            ))}
          </SelectField>
          <Field
            id="admit-certificate-date"
            label={t("student.certificateDate")}
            type="date"
            {...text("prior_certificate_date")}
          />
          {certificate && (
            <MoneyField
              id="admit-tuition"
              label={t("admit.tuition")}
              hint={t(tariff ? "admit.tuitionFromTariff" : "admit.tuitionNoTariff")}
              currency={certificate.currency}
              value={typed.tuition_annual}
              onChange={(event) => {
                setTuitionTyped(true);
                set("tuition_annual", event.target.value);
              }}
              error={fieldError("tuition_annual")}
            />
          )}
          <SelectField id="admit-path" label={t("enrollment.path")} {...text("admission_path")}>
            {PATHS.map((path) => (
              <option key={path.value} value={path.value}>
                {t(path.label)}
              </option>
            ))}
          </SelectField>
          {byDecision && (
            <>
              <SelectField
                id="admit-entry-level"
                label={t("enrollment.entryLevel")}
                {...text("entry_level_no")}
              >
                {LEVELS.map((level) => (
                  <option key={level} value={level}>
                    {formatCount(level)}
                  </option>
                ))}
              </SelectField>
              <Field
                id="admit-prior-qualification"
                label={t("enrollment.priorQualification")}
                autoComplete="off"
                {...text("prior_qualification")}
              />
              <Field
                id="admit-decision"
                label={t("enrollment.decisionReference")}
                autoComplete="off"
                {...text("entry_decision_reference")}
              />
            </>
          )}
        </fieldset>

        {!old && registerNow}

        {old && (
          <fieldset className={FIELDSET} aria-describedby="old-terms-hint">
            <legend className={LEGEND}>{t("old.terms")}</legend>
            <p id="old-terms-hint" data-field="full" className="m-0 text-base text-muted">
              {t("old.termsHint")}
            </p>
            {years.data && pastTerms.length === 0 && (
              <Alert tone="warning">{t("old.noClosedYear")}</Alert>
            )}
            {pastTerms.map((term) => {
              const semester = past[String(term.id)];
              const name = `${term.year.name} · ${term.half_label}`;
              return (
                <div key={term.id} data-field="full" className="grid gap-2 tablet:grid-cols-2">
                  <CheckField
                    id={`old-term-${term.id}`}
                    label={name}
                    checked={semester !== undefined}
                    onChange={() => toggleTerm(term.id, term.half)}
                  />
                  {semester !== undefined && (
                    <SelectField
                      id={`old-semester-${term.id}`}
                      label={`${t("old.semester")}: ${name}`}
                      value={semester}
                      onChange={(event) => {
                        setTouched(true);
                        setPast((before) => ({ ...before, [String(term.id)]: event.target.value }));
                      }}
                    >
                      {semestersOf(term.half, lastSemester).map((no) => (
                        <option key={no} value={no}>
                          {formatCount(no)}
                        </option>
                      ))}
                    </SelectField>
                  )}
                </div>
              );
            })}
            {problems.registrations && <Alert tone="danger">{problems.registrations}</Alert>}
          </fieldset>
        )}

        {old && registerNow}

        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("admit.student")}</legend>
          <IdentityFields bind={text} />
        </fieldset>

        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("student.contact")}</legend>
          <ContactFields bind={text} />
        </fieldset>

        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("enrollment.docs")}</legend>
          <CheckField
            id="admit-docs-complete"
            label={t("enrollment.docsComplete")}
            checked={docsComplete}
            onChange={(event) => {
              setTouched(true);
              setDocsComplete(event.target.checked);
            }}
          />
          {!docsComplete && (
            <TextAreaField id="admit-docs-note" label={t("admit.docsNote")} {...text("docs_note")} />
          )}
        </fieldset>

        <Button type="submit" busy={admit.isPending}>
          {t(old ? "old.submit" : "admit.submit")}
        </Button>
      </form>
      <Link to="/students" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
