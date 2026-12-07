import { useState } from "react";

import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";

export function RegistryAuditPage() {
  const [term, setTerm] = useState("");
  const search = term.trim();
  const events = usePagedList<Schemas["AuditEvent"]>(
    ["audit", "registry"],
    "/audit/registry/",
    search ? { search } : {},
  );

  return (
    <>
      <h1 ref={events.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading">
        {t("audit.title")}
      </h1>
      <p className="m-0 text-muted">{t("audit.intro")}</p>

      <Field
        id="audit-search"
        label={t("audit.search")}
        type="search"
        value={term}
        onChange={(event) => setTerm(event.target.value)}
      />

      {events.error && <Alert tone="danger">{events.error.message}</Alert>}
      {events.isPending && <p className="m-0 text-muted">{t("common.loading")}</p>}
      {events.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("audit.count")}: {formatCount(events.data.count)}
        </p>
      )}
      {events.data?.count === 0 && <p className="m-0 text-muted">{t("audit.none")}</p>}

      <ul className="m-0 grid list-none gap-2 p-0">
        {events.data?.results.map((event) => (
          <li key={event.id} className="card [--card-p:0.75rem]">
            <span className="block font-semibold text-ink">{event.summary}</span>
            <span className="flex flex-wrap justify-between gap-2 text-sm text-muted">
              <span>{event.actor.full_name}</span>
              <time dateTime={event.at}>{formatDateTime(event.at)}</time>
            </span>
          </li>
        ))}
      </ul>
      <Pager page={events.page} pages={events.pages} onPage={events.goTo} />
    </>
  );
}
