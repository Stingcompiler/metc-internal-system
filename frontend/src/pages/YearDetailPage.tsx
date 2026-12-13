import { CalendarRange, ChevronsUp, FileStack, Lock } from "lucide-react";
import { Link, useParams } from "react-router";

import { useCertificateKinds } from "../api/certificates";
import { useYears, yearStatus } from "../api/college";
import type { Year } from "../api/college";
import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { ButtonLink } from "../ui/ButtonLink";
import { Fact, Facts } from "../ui/Facts";
import { Money } from "../ui/Money";
import { StatusBadge } from "../ui/StatusBadge";
import { Tile, Tiles } from "../ui/Tiles";
import { useArrival } from "../ui/useArrival";
import { FeeAmounts } from "./YearFeePage";

function Day({ iso }: { iso: string | null | undefined }) {
  return <>{iso ? formatDate(iso) : t("year.notSet")}</>;
}

/** The flat withdrawal fee in force today, before the cutoff and after it, in each currency. */
export function WithdrawalFeeFacts({ year }: { year: Year }) {
  const { before, after } = year.withdrawal_fee;
  if (before.length === 0 && after.length === 0) {
    return <p className="m-0 text-muted">{t("withdrawalFee.none")}</p>;
  }
  return (
    <Facts>
      <Fact label={t("withdrawalFee.before")}>
        <span className="flex flex-wrap gap-x-4">
          {before.map((fee) => (
            <Money key={fee.currency} amount={fee.amount} currency={fee.currency} />
          ))}
        </span>
      </Fact>
      <Fact label={t("withdrawalFee.after")}>
        <span className="flex flex-wrap gap-x-4">
          {after.map((fee) => (
            <Money key={fee.currency} amount={fee.amount} currency={fee.currency} />
          ))}
        </span>
      </Fact>
    </Facts>
  );
}

/**
 * The fee of each kind of certificate in a year: every kind in use, and any other that
 * still has a fee here. A kind without a fee asks for none until the chief registrar sets it.
 */
function CertificateFees({ year, open }: { year: Year; open: boolean }) {
  const kinds = useCertificateKinds();
  const priced = new Map(year.certificate_fees.map((fee) => [fee.certificate_kind, fee]));
  const shown = (kinds.data ?? []).filter((kind) => kind.is_active || priced.has(kind.id));

  return (
    <section
      aria-labelledby="year-certificate-fees"
      className="grid gap-2 card"
    >
      <h2 id="year-certificate-fees" className="m-0 text-lg font-semibold text-heading">
        {t("certificateFee.heading")}
      </h2>
      {kinds.error && <Alert tone="danger">{kinds.error.message}</Alert>}
      {kinds.data && shown.length === 0 && (
        <p className="m-0 text-muted">{t("certificateFee.noKinds")}</p>
      )}
      {shown.length > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("certificateFee.heading")}>
          {shown.map((kind) => (
            <li key={kind.id} className="grid gap-1 border-t border-line pt-2">
              <span className="font-semibold">{kind.name}</span>
              <FeeAmounts amounts={priced.get(kind.id)?.amounts ?? []} none="certificateFee.none" />
              {open && (
                <ButtonLink
                  to={`/college/years/${year.id}/certificate-fee/${kind.id}`}
                  aria-label={`${t("certificateFee.change")}: ${kind.name}`}
                >
                  {t("certificateFee.change")}
                </ButtonLink>
              )}
            </li>
          ))}
        </ul>
      )}
      <Link to="/college/certificate-kinds" className="text-base text-link">
        {t("certificateKinds.title")}
      </Link>
    </section>
  );
}

export function YearDetailPage() {
  const id = Number(useParams().id);
  const { created, closed, suspended, feeSaved, examFeeSaved, certificateFeeSaved } = useArrival<
    "created" | "closed" | "suspended" | "feeSaved" | "examFeeSaved" | "certificateFeeSaved"
  >();
  const years = useYears();
  const year = years.data?.find((candidate) => candidate.id === id);

  if (years.isPending) {
    return <p className="m-0 text-muted" role="status">{t("common.loading")}</p>;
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

  if (!year.studied) {
    return (
      <>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
            <bdi dir="ltr" className="font-latin">
              {year.name}
            </bdi>
          </h1>
          <StatusBadge status={yearStatus(year)} />
        </div>
        {created && <Alert tone="success">{t("yearNotStudied.done")}</Alert>}
        <Alert tone="neutral">
          {t("yearNotStudied.note")}
          <span className="block">
            {t("yearNotStudied.reasonIs")}: {year.not_studied_reason}
          </span>
          <span className="block">
            {t("year.closeReference")}: {year.close_reference}
            {year.closed_at && <> · {formatDateTime(year.closed_at)}</>}
          </span>
        </Alert>
        <Link to="/college" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading wide:text-2xl">
          <bdi dir="ltr" className="font-latin">
            {year.name}
          </bdi>
        </h1>
        <StatusBadge status={yearStatus(year)} />
      </div>
      {created && <Alert tone="success">{t("year.created")}</Alert>}
      {closed && <Alert tone="success">{t("year.closedDone")}</Alert>}
      {suspended && <Alert tone="warning">{t("year.closedSuspended")}</Alert>}
      {feeSaved && <Alert tone="success">{t("withdrawalFee.saved")}</Alert>}
      {examFeeSaved && <Alert tone="success">{t("examFee.saved")}</Alert>}
      {certificateFeeSaved && <Alert tone="success">{t("certificateFee.saved")}</Alert>}
      {!open && (
        <Alert tone="neutral">
          {t("year.closedNote")}
          {year.close_reference && (
            <>
              {" "}
              {t("year.closeReference")}: {year.close_reference}
              {year.closed_at && <> · {formatDateTime(year.closed_at)}</>}
            </>
          )}
        </Alert>
      )}

      <section
        aria-labelledby="year-fee"
        className="grid gap-2 card"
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
          <ButtonLink to={`/college/years/${year.id}/fee`}>
            {t("year.changeFee")}
          </ButtonLink>
        )}
      </section>

      <section
        aria-labelledby="year-exam-fee"
        className="grid gap-2 card"
      >
        <h2 id="year-exam-fee" className="m-0 text-lg font-semibold text-heading">
          {t("examFee.heading")}
        </h2>
        <FeeAmounts amounts={year.exam_fee} none="examFee.none" />
        {open && (
          <ButtonLink to={`/college/years/${year.id}/exam-fee`}>
            {t("examFee.change")}
          </ButtonLink>
        )}
      </section>

      <section
        aria-labelledby="year-withdrawal-fee"
        className="grid gap-2 card"
      >
        <h2 id="year-withdrawal-fee" className="m-0 text-lg font-semibold text-heading">
          {t("withdrawalFee.heading")}
        </h2>
        <WithdrawalFeeFacts year={year} />
        {open && (
          <ButtonLink to={`/college/years/${year.id}/withdrawal-fee`}>
            {t("withdrawalFee.change")}
          </ButtonLink>
        )}
      </section>

      <CertificateFees year={year} open={open} />

      <section
        aria-labelledby="year-terms"
        className="grid gap-3 card"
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
                <ButtonLink
                  to={`/college/years/${year.id}/terms/${term.half}`}
                  aria-label={`${t("year.setDates")}: ${term.half_label}`}
                >
                  {t("year.setDates")}
                </ButtonLink>
              )}
            </li>
          ))}
        </ul>
      </section>

      {open && (
        <section
          aria-labelledby="year-actions"
          className="grid gap-2 card"
        >
          <h2 id="year-actions" className="m-0 text-lg font-semibold text-heading">
            {t("year.actions")}
          </h2>
          <Tiles>
            <Tile to={`/college/years/${year.id}/promotion`} icon={ChevronsUp}>
              {t("promotion.title")}
            </Tile>
            <Tile to={`/college/years/${year.id}/promotion-between`} icon={CalendarRange}>
              {t("between.title")}
            </Tile>
            <Tile to={`/college/years/${year.id}/permit-batches`} icon={FileStack}>
              {t("batch.title")}
            </Tile>
            <Tile to={`/college/years/${year.id}/close`} icon={Lock}>
              {t("close.title")}
            </Tile>
          </Tiles>
        </section>
      )}

      <Link to="/college" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}
