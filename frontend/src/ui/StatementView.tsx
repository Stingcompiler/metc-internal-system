import type { ReactNode } from "react";

import { ACADEMIC_STATUS, PAYMENT_STATUS } from "../api/students";
import type { Charge, Statement, TermStatement } from "../api/students";
import { formatCount, formatPercent } from "../design/format";
import { t } from "../i18n";
import { Latin } from "./Facts";
import { Money } from "./Money";
import { StatusBadge } from "./StatusBadge";

interface Sums {
  net: string;
  paid: string;
  remaining: string;
}

/** Owed, paid and left, each amount with its currency. They wrap rather than squeeze. */
function Figures({ sums, currency }: { sums: Sums; currency: string }) {
  return (
    <dl className="m-0 flex flex-wrap gap-x-5 gap-y-1 text-sm">
      <div>
        <dt className="text-muted">{t("statement.net")}</dt>
        <dd className="m-0">
          <Money amount={sums.net} currency={currency} />
        </dd>
      </div>
      <div>
        <dt className="text-muted">{t("statement.paid")}</dt>
        <dd className="m-0">
          <Money amount={sums.paid} currency={currency} />
        </dd>
      </div>
      <div>
        <dt className="text-muted">{t("statement.remaining")}</dt>
        <dd className="m-0 font-semibold">
          <Money amount={sums.remaining} currency={currency} />
        </dd>
      </div>
    </dl>
  );
}

function ChargeLine({ charge }: { charge: Charge }) {
  // Amounts stay text: "0.00" is how the server writes no discount.
  const discounted = charge.discount !== "0.00";
  return (
    <li className="grid gap-1 border-t border-line pt-2">
      <span className="font-semibold">{charge.fee_label}</span>
      {discounted && (
        <span className="flex flex-wrap gap-x-5 text-sm text-muted">
          <span>
            {t("statement.original")}: <Money amount={charge.original} currency={charge.currency} />
          </span>
          <span>
            {t("statement.discount")}
            {charge.discount_given && <> {formatPercent(charge.discount_given.percent)}</>}:{" "}
            <Money amount={charge.discount} currency={charge.currency} />
          </span>
          {charge.discount_given && <span>{charge.discount_given.reason}</span>}
        </span>
      )}
      <Figures sums={charge} currency={charge.currency} />
    </li>
  );
}

/** What may be done to a term from the file, drawn under its total; nothing by default. */
type TermAction = (entry: TermStatement) => ReactNode;

interface TermBlockProps {
  entry: TermStatement;
  enrollmentId: number;
  currency: string;
  action?: TermAction;
}

function TermBlock({ entry, enrollmentId, currency, action }: TermBlockProps) {
  const { term, registration } = entry;
  // Two enrollments of one student may share a term on the same page.
  const headingId = `statement-${enrollmentId}-term-${term.id}`;
  return (
    <section aria-labelledby={headingId} className="grid gap-2 rounded-control bg-canvas p-3">
      <h4 id={headingId} className="m-0 text-base font-semibold text-heading">
        {term.half_label} <Latin>{term.year_name}</Latin>
      </h4>
      {registration ? (
        <p className="m-0 flex flex-wrap items-center gap-2 text-sm">
          <span>
            {t("statement.semester")} {formatCount(registration.semester_no)} ·{" "}
            {t("enrollment.level")} {formatCount(registration.level_no)}
          </span>
          {/* A review still awaited, or a repeat, is said; an approved one goes without saying. */}
          {registration.academic_decision !== "approved" && (
            <StatusBadge status={ACADEMIC_STATUS[registration.academic_decision ?? "approved"]} />
          )}
          <StatusBadge status={PAYMENT_STATUS[registration.payment_status ?? "unregistered"]} />
        </p>
      ) : (
        <p className="m-0 text-sm text-muted">{t("statement.noRegistration")}</p>
      )}
      <ul className="m-0 grid list-none gap-2 p-0">
        {entry.charges.map((charge) => (
          <ChargeLine key={charge.id} charge={charge} />
        ))}
      </ul>
      <div className="grid gap-1 border-t border-line pt-2">
        <span className="text-sm font-semibold">{t("statement.termTotal")}</span>
        <Figures sums={entry} currency={currency} />
      </div>
      {action?.(entry)}
    </section>
  );
}

/** What one enrollment owes, term by term. Every amount is in the enrollment's currency. */
export function StatementView({ statement, action }: { statement: Statement; action?: TermAction }) {
  // "0.00" is how the server writes no credit: only credit still held is shown.
  const credit = statement.credit !== "0.00" && (
    <div className="grid gap-1 rounded-control border border-line p-3">
      <span className="flex flex-wrap items-center gap-x-3 text-base">
        <span className="font-semibold">{t("statement.credit")}</span>
        <Money amount={statement.credit} currency={statement.currency} />
      </span>
      <span className="text-sm text-muted">{t("statement.creditHint")}</span>
      {statement.credit_held !== "0.00" && (
        <span className="text-sm">
          {t("statement.creditHeld")}:{" "}
          <Money amount={statement.credit_held} currency={statement.currency} />.{" "}
          {t("statement.creditHeldHint")}
        </span>
      )}
    </div>
  );
  if (statement.terms.length === 0) {
    return (
      <div className="grid gap-3">
        <p className="m-0 text-muted">{t("statement.empty")}</p>
        {credit}
      </div>
    );
  }
  return (
    <div className="grid gap-3">
      {statement.terms.map((entry) => (
        <TermBlock
          key={entry.term.id}
          entry={entry}
          enrollmentId={statement.enrollment_id}
          currency={statement.currency}
          action={action}
        />
      ))}
      <div className="grid gap-1">
        <span className="text-base font-semibold">{t("statement.total")}</span>
        <Figures sums={statement} currency={statement.currency} />
      </div>
      {credit}
    </div>
  );
}
