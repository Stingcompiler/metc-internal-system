import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../api/client";
import type { Schemas } from "../api/client";
import { isGeneral, useYears } from "../api/college";
import type { Program, Tariff } from "../api/college";
import { pagePath } from "../api/paging";
import type { Listing } from "../api/paging";
import { useCertificateTypes } from "../api/students";
import type { Student } from "../api/students";
import { formatCount } from "../design/format";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { useAccount } from "../session/SessionProvider";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { CheckField } from "../ui/CheckField";
import { Field } from "../ui/Field";
import { currencyName, Money } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";

const PATHS: { value: Schemas["AdmissionPathEnum"]; label: MessageKey }[] = [
  { value: "regular", label: "path.regular" },
  { value: "transfer", label: "path.transfer" },
  { value: "bridging", label: "path.bridging" },
];
const ID_KINDS: { value: Schemas["IdDocumentKindEnum"]; label: MessageKey }[] = [
  { value: "national_id", label: "idKind.national_id" },
  { value: "passport", label: "idKind.passport" },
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

const FIELDSET = "m-0 grid gap-4 rounded-control border border-line bg-surface p-4";
const LEGEND = "px-1 text-lg font-semibold text-heading";

export function StudentNewPage() {
  const me = useAccount();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [typed, setTyped] = useState<Typed>(BLANK);
  const [chosenDepartment, setChosenDepartment] = useState("");
  const [chosenYear, setChosenYear] = useState("");
  const [docsComplete, setDocsComplete] = useState(true);
  const [problems, setProblems] = useState<Partial<Record<string, string>>>({});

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
  // The tuition this admission will fix: the program's price for this cohort in this currency.
  const priced = Boolean(typed.program_id && yearId && certificate && tariffs.data);
  const tariff = tariffs.data?.find(
    (row) => String(row.cohort_year.id) === yearId && row.currency === certificate?.currency,
  );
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
          // A new admission starts at the first level and carries no decision.
          entry_level_no: byDecision ? Number(typed.entry_level_no) : 1,
          prior_qualification: byDecision ? typed.prior_qualification : "",
          entry_decision_reference: byDecision ? typed.entry_decision_reference : "",
          docs_complete: docsComplete,
          docs_note: docsComplete ? "" : typed.docs_note,
        },
      }),
    onSuccess: async (student) => {
      await queryClient.invalidateQueries({ queryKey: ["students"] });
      await navigate(`/students/${student.id}`, { replace: true, state: { admitted: true } });
    },
  });
  const failure = admit.error instanceof ApiError ? admit.error : null;
  const existing = failure?.currentState.student_id;

  function set(name: Name, value: string) {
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
      <h1 className="m-0 text-xl font-bold text-heading">{t("admit.title")}</h1>
      <p className="m-0 text-base text-muted">{t("admit.intro")}</p>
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
          {!onlyDepartment && (
            <SelectField
              id="admit-department"
              label={t("programs.department")}
              value={departmentId}
              onChange={(event) => {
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
            onChange={(event) => setChosenYear(event.target.value)}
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
          {priced &&
            (tariff ? (
              <Alert tone="info">
                {t("admit.tuitionFixed")}:{" "}
                <Money amount={tariff.annual_amount} currency={tariff.currency} />
              </Alert>
            ) : (
              <Alert tone="warning">{t("admit.noTariff")}</Alert>
            ))}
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
          <Field
            id="admit-name-ar"
            label={t("student.nameAr")}
            autoComplete="off"
            {...text("name_ar")}
          />
          <Field
            id="admit-name-en"
            label={t("student.nameEn")}
            autoComplete="off"
            dir="ltr"
            {...text("name_en")}
          />
          <Field
            id="admit-birth-date"
            label={t("student.birthDate")}
            type="date"
            {...text("birth_date")}
          />
          <Field
            id="admit-nationality"
            label={t("student.nationality")}
            autoComplete="off"
            {...text("nationality")}
          />
          <SelectField id="admit-id-kind" label={t("student.idKind")} {...text("id_document_kind")}>
            <option value="">{t("admit.chooseIdKind")}</option>
            {ID_KINDS.map((kind) => (
              <option key={kind.value} value={kind.value}>
                {t(kind.label)}
              </option>
            ))}
          </SelectField>
          <Field
            id="admit-id-no"
            label={t("student.idNo")}
            autoComplete="off"
            dir="ltr"
            {...text("id_document_no")}
          />
          <Field
            id="admit-university-no"
            label={t("student.universityNo")}
            hint={t("common.optional")}
            autoComplete="off"
            dir="ltr"
            {...text("university_no")}
          />
        </fieldset>

        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("student.contact")}</legend>
          <Field
            id="admit-phone"
            label={t("student.phone")}
            type="tel"
            autoComplete="off"
            dir="ltr"
            {...text("phone")}
          />
          <Field
            id="admit-email"
            label={t("student.email")}
            hint={t("common.optional")}
            type="email"
            autoComplete="off"
            dir="ltr"
            {...text("email")}
          />
          <Field
            id="admit-guardian-name"
            label={t("student.guardianName")}
            autoComplete="off"
            {...text("guardian_name")}
          />
          <Field
            id="admit-guardian-phone"
            label={t("student.guardianPhone")}
            type="tel"
            autoComplete="off"
            dir="ltr"
            {...text("guardian_phone")}
          />
          <Field
            id="admit-guardian-address"
            label={t("student.guardianAddress")}
            hint={t("common.optional")}
            autoComplete="off"
            {...text("guardian_address")}
          />
          <Field
            id="admit-guardian-occupation"
            label={t("student.guardianOccupation")}
            hint={t("common.optional")}
            autoComplete="off"
            {...text("guardian_occupation")}
          />
        </fieldset>

        <fieldset className={FIELDSET}>
          <legend className={LEGEND}>{t("enrollment.docs")}</legend>
          <CheckField
            id="admit-docs-complete"
            label={t("enrollment.docsComplete")}
            checked={docsComplete}
            onChange={(event) => setDocsComplete(event.target.checked)}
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
