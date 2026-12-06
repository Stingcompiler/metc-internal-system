import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { useReceipt } from "../api/receipts";
import { formatDate, formatDateTime, formatRate, sumAmounts } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

export function ReceiptPage() {
  const id = Number(useParams().id);
  const { collected } = useArrival<"collected">();
  const { can } = usePermissions();
  const receipt = useReceipt(id);

  if (receipt.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (receipt.error) {
    // A receipt of another department is answered as if it were not there.
    const missing = receipt.error instanceof ApiError && receipt.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("receipt.notFound") : receipt.error.message}</Alert>
        <Link to="/receipts" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const found = receipt.data;

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">
          {t("receipt.title")} <Latin>{found.number}</Latin>
        </h1>
        {/* A reprint is the same receipt, under the same number. */}
        <span data-print="hide">
          <Button variant="secondary" onClick={() => window.print()}>
            {t("receipt.print")}
          </Button>
        </span>
      </div>
      {collected && (
        <div data-print="hide">
          <Alert tone="success">{t("receipt.collectedDone")}</Alert>
        </div>
      )}

      <section aria-labelledby="receipt-facts" className={CARD}>
        <h2 id="receipt-facts" className="m-0 text-lg font-semibold text-heading">
          {t("receipt.details")}
        </h2>
        <Facts>
          <Fact label={t("permit.student")}>
            <Link to={`/students/${found.student.id}`} className="text-link">
              {found.student.name_ar}
            </Link>{" "}
            · <Latin>{found.student.system_no}</Latin>
          </Fact>
          <Fact label={t("enrollment.program")}>
            {found.program_name} · {found.department_name}
          </Fact>
          <Fact label={t("receipt.total")}>
            <span className="text-xl font-bold">
              {/* What came in: the permit, what a transfer brought over it, and the change. */}
              <Money
                amount={sumAmounts([found.total, found.credited, found.change?.equivalent ?? "0.00"])}
                currency={found.currency}
              />
            </span>
          </Fact>
          <Fact label={t("receipt.permit")}>
            <Link to={`/permits/${found.permit_id}`} className="text-link">
              {t("permit.title")} <Latin>{found.permit_number}</Latin>
            </Link>
          </Fact>
          <Fact label={t("receipt.businessDate")}>
            {found.session_id !== null && can("treasury.read") ? (
              <Link to={`/treasury/sessions/${found.session_id}`} className="text-link">
                {formatDate(found.business_date)}
              </Link>
            ) : (
              formatDate(found.business_date)
            )}
          </Fact>
          <Fact label={t("receipt.receivedBy")}>
            {found.received_by}
            {found.posted_at && <> · {formatDateTime(found.posted_at)}</>}
          </Fact>
        </Facts>
      </section>

      <section aria-labelledby="receipt-parts" className={CARD}>
        <h2 id="receipt-parts" className="m-0 text-lg font-semibold text-heading">
          {t("receipt.parts")}
        </h2>
        <ul className="m-0 grid list-none gap-1 p-0">
          {found.parts.map((part) => (
            <li
              key={`${part.method}-${part.currency}`}
              className="flex flex-wrap justify-between gap-x-4"
            >
              <span>
                {part.method_label}
                {part.bank_account && (
                  <>
                    {" "}
                    · {part.bank_account} · {t("receipt.reference")} <Latin>{part.reference}</Latin>
                  </>
                )}
                {part.rate && part.equivalent && (
                  <>
                    {" "}
                    · {t("receipt.atRate")} {formatRate(part.rate)} · {t("receipt.worth")}{" "}
                    <Money amount={part.equivalent} currency={found.currency} />
                  </>
                )}
              </span>
              <Money amount={part.amount} currency={part.currency} />
            </li>
          ))}
        </ul>
        {found.change && (
          <p className="m-0 border-t border-line pt-2">
            {t("receipt.change")}:{" "}
            <Money amount={found.change.amount} currency={found.change.currency} />
            {found.change.rate && (
              <>
                {" "}
                · {t("receipt.atRate")} {formatRate(found.change.rate)} · {t("receipt.worth")}{" "}
                <Money amount={found.change.equivalent} currency={found.currency} />
              </>
            )}
          </p>
        )}
        {found.credited !== "0.00" && (
          <p className="m-0 border-t border-line pt-2">
            {t("receipt.credited")}: <Money amount={found.credited} currency={found.currency} />
          </p>
        )}
      </section>

      <section aria-labelledby="receipt-allocations" className={CARD}>
        <h2 id="receipt-allocations" className="m-0 text-lg font-semibold text-heading">
          {t("receipt.allocations")}
        </h2>
        <ul className="m-0 grid list-none gap-2 p-0">
          {found.allocations.map((allocation) => (
            <li
              key={allocation.charge_id}
              className="flex flex-wrap items-baseline justify-between gap-x-4 border-t border-line pt-2"
            >
              <span>
                {allocation.fee_label} · {allocation.term.half_label}{" "}
                <Latin>{allocation.term.year_name}</Latin>
              </span>
              <Money amount={allocation.amount} currency={found.currency} />
            </li>
          ))}
        </ul>
        <p className="m-0 border-t border-line pt-2 font-semibold">
          {t("receipt.remainingNow")}:{" "}
          <Money amount={found.remaining_now} currency={found.currency} />
        </p>
      </section>

      <Link to="/receipts" className="text-base text-link" data-print="hide">
        {t("receipts.title")}
      </Link>
    </>
  );
}
