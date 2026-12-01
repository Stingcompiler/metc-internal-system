import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Schemas } from "../api/client";
import { t } from "../i18n";
import { usePermissions } from "../session/useMe";
import { AccountBadges } from "../ui/AccountBadges";
import { Alert } from "../ui/Alert";
import { Field } from "../ui/Field";

export function AccountsPage() {
  const { can } = usePermissions();
  const [term, setTerm] = useState("");
  const search = term.trim();
  const accounts = useQuery({
    queryKey: ["accounts", search],
    queryFn: () =>
      api<Schemas["PaginatedStaffAccountList"]>(
        `/identity/users/${search ? `?${new URLSearchParams({ search }).toString()}` : ""}`,
      ),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-bold text-heading">{t("accounts.title")}</h1>
        {can("accounts.manage") && (
          <Link
            to="/accounts/new"
            className="inline-flex min-h-11 items-center rounded-control bg-primary px-4 text-base font-semibold text-on-primary no-underline"
          >
            {t("accounts.new")}
          </Link>
        )}
      </div>

      <Field
        id="accounts-search"
        label={t("accounts.search")}
        type="search"
        value={term}
        onChange={(event) => setTerm(event.target.value)}
      />

      {accounts.error && <Alert tone="danger">{accounts.error.message}</Alert>}
      {accounts.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {accounts.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("accounts.count")}: {accounts.data.count.toLocaleString("ar-SD-u-nu-arab")}
        </p>
      )}
      {accounts.data?.count === 0 && <p className="m-0 text-muted">{t("accounts.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0">
        {accounts.data?.results.map((account) => (
          <li key={account.id}>
            <Link
              to={`/accounts/${account.id}`}
              className="flex min-h-14 flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-surface p-3 text-ink no-underline"
            >
              <span>
                <span className="block font-semibold">{account.full_name}</span>
                <bdi dir="ltr" className="block text-sm text-muted">
                  {account.email}
                </bdi>
              </span>
              <AccountBadges account={account} />
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
