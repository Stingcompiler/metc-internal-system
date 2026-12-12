import { FilePlus, FileText, Receipt, Tags } from "lucide-react";

import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Tile, Tiles } from "../ui/Tiles";

const CARD = "grid gap-3 card";

/** Where spending starts: what finance pays, and the kinds it is paid under. */
export function ExpensesPage() {
  const { can } = usePermissions();
  // The dean reads what is asked to be paid; only finance prepares it and keeps its kinds.
  const spends = can("expenses.spend");
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("expenses.title")}</h1>
      <p className="m-0 text-muted">{t("expenses.intro")}</p>
      <section aria-labelledby="expenses-requests" className={CARD}>
        <h2 id="expenses-requests" className="m-0 text-lg font-semibold text-heading">
          {t("expenses.requests")}
        </h2>
        <p className="m-0 text-sm text-muted">{t("expenses.requestsIntro")}</p>
        <Tiles>
          <Tile to="/expenses/requests" icon={FileText}>
            {t("expenseRequests.title")}
          </Tile>
          {spends && (
            <Tile to="/expenses/requests/new" icon={FilePlus}>
              {t("expenseRequests.new")}
            </Tile>
          )}
          <Tile to="/expenses/vouchers" icon={Receipt}>
            {t("expenseVouchers.title")}
          </Tile>
        </Tiles>
      </section>
      {spends && (
      <section aria-labelledby="expenses-setup" className={CARD}>
        <h2 id="expenses-setup" className="m-0 text-lg font-semibold text-heading">
          {t("expenses.setup")}
        </h2>
        <Tiles>
          <Tile to="/expenses/types" icon={Tags}>
            {t("expenseTypes.title")}
          </Tile>
        </Tiles>
        {!can("expenses.types") && (
          <p className="m-0 text-sm text-muted">{t("expenseTypes.readOnly")}</p>
        )}
      </section>
      )}
    </>
  );
}
