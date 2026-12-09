import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { usePagedList } from "../api/paging";
import { PERMIT_STATE } from "../api/permits";
import type { Permit, PermitState } from "../api/permits";
import { formatCount, formatDate } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Latin } from "../ui/Facts";
import { Field } from "../ui/Field";
import { Money } from "../ui/Money";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";
import { StatusBadge } from "../ui/StatusBadge";

const STATES: PermitState[] = ["issued", "expired", "collected", "replaced", "cancelled"];

/** One permit in a list: whose it is, for how much, and where it stands. */
export function PermitRow({ permit }: { permit: Permit }) {
  return (
    <Link
      to={`/permits/${permit.id}`}
      className="grid gap-1 card [--card-p:0.75rem] text-ink no-underline"
    >
      <span className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">
          {t("permit.title")} <Latin>{permit.number}</Latin>
        </span>
        <Money amount={permit.total} currency={permit.currency} />
      </span>
      <span className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <span>
          {permit.student.name_ar} · <Latin>{permit.student.system_no}</Latin>
        </span>
        <span>
          {t("permit.expiresOn")}: {formatDate(permit.expires_on)}
        </span>
        <StatusBadge status={PERMIT_STATE[permit.state]} />
      </span>
    </Link>
  );
}

export function PermitsPage() {
  const [typed, setTyped] = useState("");
  const [sought, setSought] = useState("");
  const [state, setState] = useState("");

  const filters: Record<string, string> = {};
  if (sought) filters.q = sought;
  if (state) filters.state = state;
  const permits = usePagedList<Permit>(["permits", "list"], "/permits/", filters);
  const narrowed = Boolean(sought || state);

  function search(event: FormEvent) {
    event.preventDefault();
    setSought(typed.trim());
  }

  return (
    <>
      <h1 ref={permits.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("permits.title")}
      </h1>

      <div className="grid gap-1">
        <form role="search" onSubmit={search} className="flex flex-wrap items-end gap-2">
          <Field
            id="permits-search"
            label={t("permits.search")}
            type="search"
            autoComplete="off"
            aria-describedby="permits-search-hint"
            className="min-w-0 flex-1 basis-56"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
          <Button type="submit" variant="secondary">
            {t("common.search")}
          </Button>
        </form>
        <p id="permits-search-hint" className="m-0 text-sm text-muted">
          {t("permits.searchHint")}
        </p>
      </div>
      <SelectField
        id="permits-state"
        label={t("permits.state")}
        value={state}
        onChange={(event) => setState(event.target.value)}
      >
        <option value="">{t("permits.allStates")}</option>
        {STATES.map((entry) => (
          <option key={entry} value={entry}>
            {t(PERMIT_STATE[entry])}
          </option>
        ))}
      </SelectField>

      {permits.error && <Alert tone="danger">{permits.error.message}</Alert>}
      {permits.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {permits.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("permits.count")}: {formatCount(permits.data.count)}
        </p>
      )}
      {permits.data?.count === 0 && (
        <p className="m-0 text-muted">{t(narrowed ? "permits.noMatch" : "permits.none")}</p>
      )}

      <ul className="m-0 grid list-none gap-2 p-0" aria-label={t("permits.list")}>
        {permits.data?.results.map((permit) => (
          <li key={permit.id}>
            <PermitRow permit={permit} />
          </li>
        ))}
      </ul>
      <Pager page={permits.page} pages={permits.pages} onPage={permits.goTo} />
    </>
  );
}
