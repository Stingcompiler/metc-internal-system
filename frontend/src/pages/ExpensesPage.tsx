import { Link } from "react-router";

import { t } from "../i18n";
import { usePermissions } from "../session/useMe";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

/** Where spending starts: what finance pays, and the kinds it is paid under. */
export function ExpensesPage() {
  const { can } = usePermissions();
  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{t("expenses.title")}</h1>
      <p className="m-0 text-muted">{t("expenses.intro")}</p>
      <section aria-labelledby="expenses-requests" className={CARD}>
        <h2 id="expenses-requests" className="m-0 text-lg font-semibold text-heading">
          {t("expenses.requests")}
        </h2>
        <p className="m-0 text-sm text-muted">{t("expenses.requestsIntro")}</p>
        <Link to="/expenses/requests" className="text-base text-link">
          {t("expenseRequests.title")}
        </Link>
        <Link to="/expenses/requests/new" className="text-base text-link">
          {t("expenseRequests.new")}
        </Link>
        <Link to="/expenses/vouchers" className="text-base text-link">
          {t("expenseVouchers.title")}
        </Link>
      </section>
      <section aria-labelledby="expenses-setup" className={CARD}>
        <h2 id="expenses-setup" className="m-0 text-lg font-semibold text-heading">
          {t("expenses.setup")}
        </h2>
        <Link to="/expenses/types" className="text-base text-link">
          {t("expenseTypes.title")}
        </Link>
        {!can("expenses.types") && (
          <p className="m-0 text-sm text-muted">{t("expenseTypes.readOnly")}</p>
        )}
      </section>
    </>
  );
}
