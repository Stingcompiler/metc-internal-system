import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import { ADMISSION_DRAFT, draftKey, dropDraft, keepDraft, readDraft } from "../api/drafts";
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
};

function keptOf(typed: Typed, department: string, year: string, docsComplete: boolean): Kept {
  const rest: Partial<Typed> = { ...typed };
  delete rest.id_document_no;
  return { typed: rest as Kept["typed"], department, year, docsComplete };
}

const FIELDSET = "m-0 grid gap-4 card";
const LEGEND = "px-1 text-lg font-semibold text-heading";

/** Opens the admission form on this account's draft, if the device keeps one. */
export function StudentNewPage() {
  const me = useAccount();
  const queryClient = useQueryClient();
  const draft = useQuery({
    queryKey: draftKey(ADMISSION_DRAFT, me.id),
    queryFn: () => readDraft<Kept>(ADMISSION_DRAFT, me.id),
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
      restored={round === 0 ? (draft.data ?? null) : null}
      onStartOver={async () => {
        await dropDraft(ADMISSION_DRAFT);
        queryClient.setQueryData(draftKey(ADMISSION_DRAFT, me.id), null);
        setRound((before) => before + 1);
      }}
    />
  );
}

function AdmitForm({
  restored,
  onStartOver,
}: {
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
    const values = keptOf(typed, chosenDepartment, chosenYear, docsComplete);
    const timer = window.setTimeout(() => {
      if (admitted.current) {
        return;
      }
      void keepDraft(ADMISSION_DRAFT, me.id, values).then((saved) => setKept(saved ?? "lost"));
    }, 400);
    return () => window.clearTimeout(timer);
  }, [touched, typed, chosenDepartment, chosenYear, docsComplete, me.id]);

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
  const yearId = chosenYear || (openYears.length === 1 ? String(openYears[0]?.id) : "");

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

  const admit = useMutation({
    mutationFn: () =>
      api<Student>("/students/", {
        method: "POST",
        body: {
          ...typed,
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
      await dropDraft(ADMISSION_DRAFT);
      queryClient.setQueryData(draftKey(ADMISSION_DRAFT, me.id), null);
      await queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { admitted: true } });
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
      if (!awaitingTariff) found.tuition_annual = t("field.required");
    }
    else if (tuition === null) found.tuition_annual = t("money.invalid");
    else if (Number(tuition) <= 0) found.tuition_annual = t("admit.tuitionPositive");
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

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("admit.title")}</h1>
      <p className="m-0 text-base text-muted">{t("admit.intro")}</p>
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
      {years.data && openYears.length === 0 && <Alert tone="warning">{t("admit.noOpenYear")}</Alert>}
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
              .filter((program) => program.is_active)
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
            {openYears.map((year) => (
              <option key={year.id} value={year.id}>
                {year.name}
              </option>
            ))}
          </SelectField>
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
          {t("admit.submit")}
        </Button>
      </form>
      <Link to="/students" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
