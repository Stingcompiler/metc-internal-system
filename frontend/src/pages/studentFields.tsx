import type { Schemas } from "../api/client";
import { t } from "../i18n";
import type { MessageKey } from "../i18n";
import { Field } from "../ui/Field";
import { SelectField } from "../ui/SelectField";

/** What a field of a student form needs from the page that owns the typed values. */
export interface Bound {
  value: string;
  onChange: (event: { target: { value: string } }) => void;
  error: string | undefined;
}

export const IDENTITY_FIELDS = [
  "name_ar",
  "name_en",
  "birth_date",
  "nationality",
  "id_document_kind",
  "id_document_no",
  "university_no",
] as const;
export type IdentityName = (typeof IDENTITY_FIELDS)[number];
/** The university number comes later for most students; everything else is asked for. */
export const IDENTITY_REQUIRED: IdentityName[] = IDENTITY_FIELDS.filter(
  (name) => name !== "university_no",
);

export const CONTACT_FIELDS = [
  "phone",
  "email",
  "guardian_name",
  "guardian_phone",
  "guardian_address",
  "guardian_occupation",
] as const;
export type ContactName = (typeof CONTACT_FIELDS)[number];
export const CONTACT_REQUIRED: ContactName[] = ["phone", "guardian_name", "guardian_phone"];

const ID_KINDS: { value: Schemas["IdDocumentKindEnum"]; label: MessageKey }[] = [
  { value: "national_id", label: "idKind.national_id" },
  { value: "passport", label: "idKind.passport" },
];

/** The fields that are required and were left empty, each with the word to show under it. */
export function missing<Name extends string>(
  typed: Record<Name, string>,
  required: readonly Name[],
): Partial<Record<Name, string>> {
  const found: Partial<Record<Name, string>> = {};
  for (const name of required) {
    if (!typed[name].trim()) found[name] = t("field.required");
  }
  return found;
}

/** Who the student is. The same fields at admission and in a documented correction. */
export function IdentityFields({ bind }: { bind: (name: IdentityName) => Bound }) {
  return (
    <>
      <Field
        id="student-name-ar"
        label={t("student.nameAr")}
        autoComplete="off"
        {...bind("name_ar")}
      />
      <Field
        id="student-name-en"
        label={t("student.nameEn")}
        autoComplete="off"
        dir="ltr"
        {...bind("name_en")}
      />
      <Field
        id="student-birth-date"
        label={t("student.birthDate")}
        type="date"
        {...bind("birth_date")}
      />
      <Field
        id="student-nationality"
        label={t("student.nationality")}
        autoComplete="off"
        {...bind("nationality")}
      />
      <SelectField id="student-id-kind" label={t("student.idKind")} {...bind("id_document_kind")}>
        <option value="">{t("admit.chooseIdKind")}</option>
        {ID_KINDS.map((kind) => (
          <option key={kind.value} value={kind.value}>
            {t(kind.label)}
          </option>
        ))}
      </SelectField>
      <Field
        id="student-id-no"
        label={t("student.idNo")}
        autoComplete="off"
        dir="ltr"
        {...bind("id_document_no")}
      />
      <Field
        id="student-university-no"
        label={t("student.universityNo")}
        hint={t("common.optional")}
        autoComplete="off"
        dir="ltr"
        {...bind("university_no")}
      />
    </>
  );
}

/** How to reach the student and the guardian. The same fields at admission and afterwards. */
export function ContactFields({ bind }: { bind: (name: ContactName) => Bound }) {
  return (
    <>
      <Field
        id="student-phone"
        label={t("student.phone")}
        type="tel"
        autoComplete="off"
        dir="ltr"
        {...bind("phone")}
      />
      <Field
        id="student-email"
        label={t("student.email")}
        hint={t("common.optional")}
        type="email"
        autoComplete="off"
        dir="ltr"
        {...bind("email")}
      />
      <Field
        id="student-guardian-name"
        label={t("student.guardianName")}
        autoComplete="off"
        {...bind("guardian_name")}
      />
      <Field
        id="student-guardian-phone"
        label={t("student.guardianPhone")}
        type="tel"
        autoComplete="off"
        dir="ltr"
        {...bind("guardian_phone")}
      />
      <Field
        id="student-guardian-address"
        label={t("student.guardianAddress")}
        hint={t("common.optional")}
        autoComplete="off"
        {...bind("guardian_address")}
      />
      <Field
        id="student-guardian-occupation"
        label={t("student.guardianOccupation")}
        hint={t("common.optional")}
        autoComplete="off"
        {...bind("guardian_occupation")}
      />
    </>
  );
}
