import { useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type { Schemas } from "./client";

/** A kind of expense finance pays: a row it keeps, never deleted, only put out of use. */
export type ExpenseType = Schemas["ExpenseType"];

export const expenseTypesKey = ["expenses", "types"] as const;

export function useExpenseTypes() {
  return useQuery({
    queryKey: expenseTypesKey,
    queryFn: () => api<ExpenseType[]>("/expenses/types/"),
  });
}
