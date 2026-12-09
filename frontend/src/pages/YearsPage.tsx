import { Award, BookOpen, Building2 } from "lucide-react";
import { Link } from "react-router";

import { useYears } from "../api/college";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { ButtonLink } from "../ui/ButtonLink";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { Tile, Tiles } from "../ui/Tiles";


export function YearsPage() {
  const years = useYears();

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">{t("years.title")}</h1>
        <ButtonLink to="/college/years/new" variant="primary">
          {t("years.new")}
        </ButtonLink>
      </div>
      <p className="m-0 text-base text-muted">{t("years.intro")}</p>
      <Tiles>
        <Tile to="/college/departments" icon={Building2}>
          {t("departments.title")}
        </Tile>
        <Tile to="/college/programs" icon={BookOpen}>
          {t("years.programs")}
        </Tile>
        <Tile to="/college/certificate-kinds" icon={Award}>
          {t("certificateKinds.title")}
        </Tile>
      </Tiles>

      {years.error && <Alert tone="danger">{years.error.message}</Alert>}
      {years.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {years.data?.length === 0 && <p className="m-0 text-muted">{t("years.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("years.list")}>
        {years.data?.map((year) => (
          <li key={year.id}>
            <Link
              to={`/college/years/${year.id}`}
              className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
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
