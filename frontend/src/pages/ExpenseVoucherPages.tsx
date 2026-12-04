import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { expenseVouchersKey, useExpenseVoucher } from "../api/expenses";
import type { ExpenseVoucher } from "../api/expenses";
import { usePagedList } from "../api/paging";
import { formatCount, formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Fact, Facts, Latin } from "../ui/Facts";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { useArrival } from "../ui/useArrival";

const CARD = "grid gap-3 rounded-control border border-line bg-surface p-4";

function title(voucher: ExpenseVoucher): string {
  return `${t("expenseVouchers.one")} ${formatCount(voucher.number)}`;
}

export function ExpenseVouchersPage() {
  const vouchers = usePagedList<ExpenseVoucher>(
    [...expenseVouchersKey, "list"],
    "/expenses/vouchers/",
    {},
  );

  return (
    <>
      <h1 ref={vouchers.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
        {t("expenseVouchers.title")}
      </h1>
      <p className="m-0 text-muted">{t("expenseVouchers.intro")}</p>

      {vouchers.error && <Alert tone="danger">{vouchers.error.message}</Alert>}
      {vouchers.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {vouchers.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("expenseVouchers.count")}: {formatCount(vouchers.data.count)}
        </p>
      )}
      {vouchers.data?.count === 0 && <p className="m-0 text-muted">{t("expenseVouchers.none")}</p>}

      {vouchers.data && vouchers.data.count > 0 && (
        <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("expenseVouchers.list")}>
          {vouchers.data.results.map((voucher) => (
            <li key={voucher.id}>
              <Link
                to={`/expenses/vouchers/${voucher.id}`}
                className="grid gap-1 rounded-control border border-line bg-surface p-3 text-ink no-underline"
              >
                <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">{title(voucher)}</span>
                  <Money amount={voucher.amount} currency={voucher.currency} />
                </span>
                <span className="text-sm text-muted">
                  {voucher.payee} · {voucher.type_name} · {formatDate(voucher.business_date)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Pager page={vouchers.page} pages={vouchers.pages} onPage={vouchers.goTo} />
      <Link to="/expenses" className="text-base text-link">
        {t("common.back")}
      </Link>
    </>
  );
}

export function ExpenseVoucherPage() {
  const id = Number(useParams().id);
  const arrival = useArrival<"paid">();
  const { can } = usePermissions();
  const voucher = useExpenseVoucher(id);

  if (voucher.isPending) {
    return <p className="m-0 text-muted">{t("common.loading")}</p>;
  }
  if (voucher.error) {
    const missing = voucher.error instanceof ApiError && voucher.error.status === 404;
    return (
      <>
        <Alert tone="danger">{missing ? t("expenseVouchers.notFound") : voucher.error.message}</Alert>
        <Link to="/expenses/vouchers" className="text-base text-link">
          {t("common.back")}
        </Link>
      </>
    );
  }
  const found = voucher.data;

  return (
    <>
      <h1 className="m-0 text-xl font-bold text-heading">{title(found)}</h1>
      {arrival.paid && <Alert tone="success">{t("expenseVouchers.paid")}</Alert>}

      <section aria-labelledby="voucher-facts" className={CARD}>
        <h2 id="voucher-facts" className="m-0 text-lg font-semibold text-heading">
          {t("expenseVouchers.details")}
        </h2>
        <Facts>
          <Fact label={t("expenseRequests.amount")}>
            <span className="text-xl font-bold">
              <Money amount={found.amount} currency={found.currency} />
            </span>
          </Fact>
          <Fact label={t("expenseRequests.payee")}>{found.payee}</Fact>
          <Fact label={t("expenseRequests.purpose")}>{found.purpose}</Fact>
          <Fact label={t("expenseRequests.type")}>{found.type_name}</Fact>
          <Fact label={t("expenseRequests.reference")}>
            <Latin>{found.approval_reference}</Latin>
          </Fact>
          <Fact label={t("expenseVouchers.request")}>
            <Link to={`/expenses/requests/${found.request}`} className="text-link">
              {t("expenseRequests.one")} {formatCount(found.request_number)}
            </Link>{" "}
            · {t("expenseRequests.version")} {formatCount(found.version)}
          </Fact>
          <Fact label={t("expenseVouchers.day")}>
            {can("treasury.read") ? (
              <Link to={`/treasury/sessions/${found.session_id}`} className="text-link">
                {formatDate(found.business_date)}
              </Link>
            ) : (
              formatDate(found.business_date)
            )}
          </Fact>
          {found.note && <Fact label={t("expenseRequests.note")}>{found.note}</Fact>}
          <Fact label={t("expenseVouchers.paidBy")}>
            {found.paid_by} · {formatDateTime(found.paid_at)}
          </Fact>
        </Facts>
      </section>

      <Link to="/expenses/vouchers" className="text-base text-link">
        {t("expenseVouchers.backToList")}
      </Link>
    </>
  );
}
