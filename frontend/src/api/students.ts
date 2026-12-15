import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api, apiFile } from "./client";
import type { Schemas } from "./client";

export type StudentBrief = Schemas["StudentBrief"];
export type Student = Schemas["Student"];
export type Enrollment = Schemas["Enrollment"];
export type CertificateType = Schemas["CertificateType"];
export type Statement = Schemas["Statement"];
export type TermStatement = Schemas["TermStatement"];
export type Charge = Schemas["Charge"];
export type Examinee = Schemas["ExternalExaminee"];

/** The years the enrollment sits as an external examinee in now: no term of them is studied. */
export function examineeYears(enrollment: Enrollment): Set<number> {
  return new Set(
    enrollment.examinee_years.filter((row) => !row.ends_on).map((row) => row.year.id),
  );
}

export const fileKey = (id: number) => ["students", "file", id] as const;
export const statementKey = (enrollmentId: number) =>
  ["students", "statement", enrollmentId] as const;

/** One file with the enrollments the reader may see. Commands answer with the same shape. */
export function useStudent(id: number) {
  return useQuery({
    queryKey: fileKey(id),
    queryFn: () => api<Student>(`/students/${id}/`),
  });
}

/** What an enrollment owes, term by term, in its one currency. */
export function useStatement(enrollmentId: number) {
  return useQuery({
    queryKey: statementKey(enrollmentId),
    queryFn: () => api<Statement>(`/fees/enrollments/${enrollmentId}/statement/`),
  });
}

/** The kinds of prior certificate. The kind chosen at admission fixes the student's currency. */
export function useCertificateTypes() {
  return useQuery({
    queryKey: ["certificate-types"],
    queryFn: () => api<CertificateType[]>("/students/certificate-types/"),
  });
}

type AdminStatus = NonNullable<Enrollment["admin_status"]>;

const ADMIN_STATUS: Record<Exclude<AdminStatus, "active">, StatusKey> = {
  frozen: "enrollment.frozen",
  withdrawn: "enrollment.withdrawn",
  graduated: "enrollment.graduated",
  financially_suspended: "enrollment.financially_suspended",
  transferred: "enrollment.transferred",
};

/** The badge for an enrollment's administrative state. An active one carries none. */
export function adminStatusKey(status: AdminStatus | undefined): StatusKey | null {
  return status === undefined || status === "active" ? null : ADMIN_STATUS[status];
}

/** Every state an enrollment may be in, in the order the list offers them. */
export const STANDINGS: AdminStatus[] = [
  "active",
  "frozen",
  "withdrawn",
  "financially_suspended",
  "graduated",
  "transferred",
];

/** The badge of a row in the student list, where every enrollment says how it stands. */
export function standingKey(status: AdminStatus | undefined): StatusKey {
  return adminStatusKey(status) ?? "enrollment.active";
}

type PaymentStatus = NonNullable<Schemas["Registration"]["payment_status"]>;

export const PAYMENT_STATUS: Record<PaymentStatus, StatusKey> = {
  unregistered: "payment.unregistered",
  registered: "payment.registered",
  fully_registered: "payment.fully_registered",
};

type AcademicDecision = Schemas["Registration"]["academic_decision"];

/** The academic decision on a registration, as the status guide words and colours it. */
export const ACADEMIC_STATUS: Record<NonNullable<AcademicDecision>, StatusKey> = {
  pending_review: "registration.pending_review",
  approved: "registration.approved",
  repeat: "registration.repeat",
  suspended_academic: "registration.suspended_academic",
  cancelled: "registration.cancelled",
};

/**
 * The whole list under its filters, every page at once, as an Excel file saved through the
 * browser. The server writes it and keeps the export in the audit log.
 */
export async function downloadStudents(filters: Record<string, string>): Promise<void> {
  const query = new URLSearchParams(filters).toString();
  const file = await apiFile(`/fees/students/export/${query ? `?${query}` : ""}`);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = `metc-students-${new Date().toISOString().slice(0, 10)}.xlsx`;
  link.click();
  URL.revokeObjectURL(link.href);
}
