import { useQuery } from "@tanstack/react-query";

import { parseAmount } from "../design/format";
import { t } from "../i18n";
import { api, ApiError } from "./client";
import type { Schemas } from "./client";

export type Year = Schemas["Year"];

/** How a year reads in the status guide: open, closed, or a year the college did not study. */
export function yearStatus(year: Year): "year.open" | "year.closed" | "year.notStudied" {
  if (!year.studied) return "year.notStudied";
  return year.status === "open" ? "year.open" : "year.closed";
}
export type Term = Schemas["Term"];
export type Program = Schemas["Program"];
export type Tariff = Schemas["Tariff"];
export type Amount = Schemas["Amount"];
/** A department as the chief registrar manages it: stopped ones too, its programs counted. */
export type DepartmentEntry = Schemas["DepartmentEntry"];

/** Every list of departments starts with this key, so adding or changing one refreshes them all. */
export const departmentsKey = ["departments"] as const;
export const departmentDirectoryKey = [...departmentsKey, "directory"] as const;

export function useDepartmentDirectory() {
  return useQuery({
    queryKey: departmentDirectoryKey,
    queryFn: () => api<DepartmentEntry[]>("/college/departments/directory/"),
  });
}
export type Promotion = Schemas["Promotion"];
export type PromotionRow = Schemas["PromotionRow"];
export type YearClose = Schemas["YearClose"];

/** The currencies students are charged in, in the order amounts are sent and shown. */
export const CHARGING = ["SDG", "USD"] as const;
export type Charging = (typeof CHARGING)[number];

/** Years are few and shared by the college, so the whole list is read at once. */
export function useYears() {
  return useQuery({ queryKey: ["years"], queryFn: () => api<Year[]>("/college/years/") });
}

/** Who moving the year's first term on would move, and who would stay and why. Nothing changes. */
export function usePromotionPreview(yearId: number) {
  return useQuery({
    queryKey: ["years", yearId, "promotion"],
    queryFn: () => api<Promotion>(`/college/years/${yearId}/promotion/`),
  });
}

export type BetweenYears = Schemas["BetweenYears"];
export type ArrivalRow = Schemas["ArrivalRow"];

/**
 * Last year's students as moving them into this year would meet them: who could move on,
 * with the semester they would go to and the one they would repeat, and who stays and why.
 */
export function useBetweenYearsPreview(yearId: number) {
  return useQuery({
    queryKey: ["years", yearId, "between"],
    queryFn: () => api<BetweenYears>(`/college/years/${yearId}/promotion-between/`),
  });
}

/** What closing the year would meet: open permits stop it; the rest is shown. */
export function useYearClosePreview(yearId: number, enabled = true) {
  return useQuery({
    queryKey: ["years", yearId, "close"],
    queryFn: () => api<YearClose>(`/college/years/${yearId}/close/`),
    enabled,
  });
}

/** What was typed in each currency's field, as the rows the API takes, or null if any is not an amount. */
export function amountRows(typed: Record<Charging, string>): Amount[] | null {
  const rows: Amount[] = [];
  for (const currency of CHARGING) {
    const amount = parseAmount(typed[currency]);
    if (amount === null) {
      return null;
    }
    rows.push({ currency, amount });
  }
  return rows;
}

/** What is wrong with the typed amounts, by currency, before anything is sent. */
export function amountProblems(typed: Record<Charging, string>): Partial<Record<Charging, string>> {
  const found: Partial<Record<Charging, string>> = {};
  for (const currency of CHARGING) {
    if (!typed[currency].trim()) {
      found[currency] = t("field.required");
    } else if (parseAmount(typed[currency]) === null) {
      found[currency] = t("money.invalid");
    }
  }
  return found;
}

/**
 * The server's message for one currency's amount. Amounts go as a list, so an error
 * comes back under the row's place in it: `registration_fee.1.amount`.
 */
export function amountError(
  failure: ApiError | null,
  field: string,
  currency: Charging,
): string | undefined {
  return failure?.fieldErrors[`${field}.${CHARGING.indexOf(currency)}.amount`]?.[0];
}

/** True when the refusal is about the request as a whole and belongs above the form. */
export function isGeneral(failure: ApiError | null): failure is ApiError {
  return failure !== null && Object.keys(failure.fieldErrors).length === 0;
}
