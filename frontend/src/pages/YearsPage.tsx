import { Link } from "react-router";

import { useYears } from "../api/college";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";

const PRIMARY_LINK =
  "inline-flex min-h-11 items-center rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline";

export function YearsPage() {
  const years = useYears();

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">{t("years.title")}</h1>
        <Link to="/college/years/new" className={PRIMARY_LINK}>
          {t("years.new")}
        </Link>
      </div>
      <p className="m-0 text-base text-muted">{t("years.intro")}</p>
      <div className="flex flex-wrap gap-x-6 gap-y-2">
        <Link to="/college/programs" className="text-base text-link">
          {t("years.programs")}
        </Link>
        <Link to="/college/certificate-kinds" className="text-base text-link">
          {t("certificateKinds.title")}
        </Link>
      </div>

      {years.error && <Alert tone="danger">{years.error.message}</Alert>}
      {years.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {years.data?.length === 0 && <p className="m-0 text-muted">{t("years.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("years.list")}>
        {years.data?.map((year) => (
          <li key={year.id}>
            <Link
              to={`/college/years/${year.id}`}
              className="grid gap-1 rounded-control border border-line bg-surface p-3 text-ink no-underline"
            >
              <span className="flex flex-wrap items-center justify-between gap-2">
                <bdi dir="ltr" className="font-latin text-lg font-semibold">
                  {year.name}
                </bdi>
                <StatusBadge status={year.status === "open" ? "year.open" : "year.closed"} />
              </span>
              <span className="flex flex-wrap gap-x-3 text-sm text-muted">
                <span>{t("years.fee")}:</span>
                {year.registration_fee.map((fee) => (
                  <Money key={fee.currency} amount={fee.amount} currency={fee.currency} />
                ))}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
