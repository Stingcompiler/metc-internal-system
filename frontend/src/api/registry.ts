import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "./client";
import { api } from "./client";

export type StudentCounts = Schemas["StudentCounts"];
export type RegistrationCount = Schemas["RegistrationCount"];
export type RegistrationBehind = Schemas["RegistrationBehind"];
export type RegistrationPayment = RegistrationBehind["payment_status"];

/** How far a term is paid, in the order the registry reads it. */
export const REGISTRATION_PAYMENTS: RegistrationPayment[] = [
  "unregistered",
  "registered",
  "fully_registered",
];

/** Who studies a term, by department, program and semester, and how far each has paid. */
export function useStudentCounts(filters: Record<string, string>) {
  const query = new URLSearchParams(filters).toString();
  return useQuery({
    queryKey: ["reports", "students", query],
    queryFn: () => api<StudentCounts>(`/reports/students/${query ? `?${query}` : ""}`),
  });
}

/** Where one number of the counts opens: the registrations it is made of. */
export function registrationsBehind(filters: Record<string, string>): string {
  return `/reports/students/registrations?${new URLSearchParams(filters).toString()}`;
}
