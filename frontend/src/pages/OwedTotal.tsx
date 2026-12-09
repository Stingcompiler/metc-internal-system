import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { t } from "../i18n";
import { Money } from "../ui/Money";

/**
 * What the whole list owes, currency by currency: every page of it, not the one shown. It
 * is asked beside the list, so a slow sum never holds the names back, and when it cannot
 * be read the list stands without it.
 */
export function OwedTotal({ filters }: { filters: Record<string, string> }) {
  // The order changes nothing in a sum.
  const narrowing = new URLSearchParams(filters);
  narrowing.delete("order");
  const asked = narrowing.toString();
  const total = useQuery({
    queryKey: ["students", "owed-total", asked],
    queryFn: () =>
      api<Schemas["OwedTotal"][]>(`/fees/students/owed-total/${asked ? `?${asked}` : ""}`),
  });
  if (!total.data) {
    return null;
  }
  return (
    <p className="m-0 flex flex-wrap items-center gap-x-2 font-semibold text-heading" role="status">
      {total.data.length === 0 ? (
        <span className="font-normal text-muted">{t("filters.nothingOwed")}</span>
      ) : (
        <>
          <span>{t("filters.total")}:</span>
          {total.data.map((row, index) => (
            <span key={row.currency}>
              {index > 0 && <span aria-hidden> · </span>}
              <Money amount={row.owed} currency={row.currency} />
            </span>
          ))}
        </>
      )}
    </p>
  );
}
