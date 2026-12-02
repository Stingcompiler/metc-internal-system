import { Link, useLocation, useParams } from "react-router";

import { useYears } from "../api/college";
import { formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";

function Day({ iso }: { iso: string | null | undefined }) {
  return <>{iso ? formatDate(iso) : t("year.notSet")}</>;
}

export function YearDetailPage() {
  const id = Number(useParams().id);
  const created = Boolean((useLocation().state as { created?: boolean } | null)?.created);
  const years = useYears();
  const year = years.data?.find((candidate) => candidate.id === id);

  if (years.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (years.error) {
    return <Alert tone="danger">{years.error.message}</Alert>;
  }
  if (!year) {
    return (
      <>
        <Alert tone="danger">{t("years.notFound")}</Alert>
        <Link to="/college" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const open = year.status === "open";

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        </h1>
        <StatusBadge status={open ? "year.open" : "year.closed"} />
      </div>
      {created && <Alert tone="success">{t("year.created")}</Alert>}
      {!open && <Alert tone="neutral">{t("year.closedNote")}</Alert>}

      <section
        aria-labelledby="year-fee"
        className="grid gap-2 rounded-control border border-line bg-surface p-4"
      >
        <h2 id="year-fee" className="m-0 text-lg font-semibold text-heading">
          {t("years.fee")}
        </h2>
        <p className="m-0 flex flex-wrap gap-x-4 text-lg">
          {year.registration_fee.map((fee) => (
            <Money key={fee.currency} amount={fee.amount} currency={fee.currency} />
          ))}
        </p>
        {open && (
          <Link to={`/college/years/${year.id}/fee`} className="text-base text-link">
            {t("year.changeFee")}
          </Link>
        )}
      </section>

      <section
        aria-labelledby="year-terms"
        className="grid gap-3 rounded-control border border-line bg-surface p-4"
      >
        <h2 id="year-terms" className="m-0 text-lg font-semibold text-heading">
          {t("year.terms")}
        </h2>
        <p className="m-0 text-sm text-muted">{t("year.cutoffNote")}</p>
        <ul className="m-0 grid list-none gap-3 p-0">
          {year.terms.map((term) => (
            <li key={term.id} className="grid gap-1 border-t border-line pt-3">
              <span className="font-semibold">{term.half_label}</span>
              <span className="text-sm text-muted">
                {t("year.start")}: <Day iso={term.actual_start} />
              </span>
              <span className="text-sm text-muted">
                {t("year.cutoff")}: <Day iso={term.effective_cutoff} />
              </span>
              {open && (
                <Link
                  to={`/college/years/${year.id}/terms/${term.half}`}
                  className="text-base text-link"
                  aria-label={`${t("year.setDates")}: ${term.half_label}`}
                >
                  {t("year.setDates")}
                </Link>
              )}
            </li>
          ))}
        </ul>
      </section>

      <Link to="/college" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
