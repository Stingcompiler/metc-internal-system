import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import type { Receipt } from "../api/receipts";
import { formatCount, formatDate } from "../design/format";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";

export function ReceiptsPage() {
  const { can } = usePermissions();
  const [typed, setTyped] = useState("");
  const [sought, setSought] = useState("");
  const filters: Record<string, string> = sought ? { q: sought } : {};
  const receipts = usePagedList<Receipt>(["receipts", "list"], "/payments/receipts/", filters);

  function search(event: FormEvent) {
    event.preventDefault();
    setSought(typed.trim());
  }

  return (
    <>
      <h1 ref={receipts.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("receipts.title")}
      </h1>
      <Link to="/receipts/paper" className="text-base text-link">
        {t("receipts.paper")}
      </Link>
      {can("payments.prior") && (
        <Link to="/receipts/prior" className="text-base text-link">
          {t("prior.listTitle")}
        </Link>
      )}
      <div className="grid gap-1">
        <form role="search" onSubmit={search} className="flex flex-wrap items-end gap-2">
          <Field
            id="receipts-search"
            label={t("receipts.search")}
            type="search"
            autoComplete="off"
            aria-describedby="receipts-search-hint"
            className="min-w-0 flex-1 basis-56"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
          <Button type="submit" variant="secondary">
            {t("common.search")}
          </Button>
        </form>
        <p id="receipts-search-hint" className="m-0 text-sm text-muted">
          {t("receipts.searchHint")}
        </p>
      </div>

      {receipts.error && <Alert tone="danger">{receipts.error.message}</Alert>}
      {receipts.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {receipts.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("receipts.count")}: {formatCount(receipts.data.count)}
        </p>
      )}
      {receipts.data?.count === 0 && (
        <p className="m-0 text-muted">{t(sought ? "receipts.noMatch" : "receipts.none")}</p>
      )}

      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("receipts.list")}>
        {receipts.data?.results.map((receipt) => (
          <li key={receipt.id}>
            <Link
              to={`/receipts/${receipt.id}`}
              className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
            >
              <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="font-semibold">
                  {t("receipt.title")} <Latin>{receipt.number}</Latin>
                </span>
                <Money amount={receipt.total} currency={receipt.currency} />
              </span>
              <span className="text-sm text-muted">
                {receipt.student.name_ar} · <Latin>{receipt.student.system_no}</Latin> ·{" "}
                {formatDate(receipt.business_date)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <Pager page={receipts.page} pages={receipts.pages} onPage={receipts.goTo} />
    </>
  );
}
