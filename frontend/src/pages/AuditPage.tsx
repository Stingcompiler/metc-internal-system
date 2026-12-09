import { useState } from "react";

import type { Schemas } from "../api/client";
import { usePagedList } from "../api/paging";
import { formatCount, formatDateTime } from "../design/format";
import { t } from "../i18n";
import type { Permission } from "../session/useMe";
import { usePermissions } from "../session/useMe";
import { Alert } from "../ui/Alert";
import { Field } from "../ui/Field";
import { Pager } from "../ui/Pager";
import { SelectField } from "../ui/SelectField";

/** One audit trail per office. The server decides who reads which; this only offers them. */
const TRAILS = [
  {
    key: "registry",
    needs: "audit.registry",
    path: "/audit/registry/",
    title: "audit.title",
    intro: "audit.intro",
  },
  {
    key: "finance",
    needs: "audit.finance",
    path: "/audit/finance/",
    title: "audit.financeTitle",
    intro: "audit.financeIntro",
  },
  {
    key: "access",
    needs: "audit.access",
    path: "/audit/access/",
    title: "audit.accessTitle",
    intro: "audit.accessIntro",
  },
] as const satisfies readonly { needs: Permission; [more: string]: string }[];

export const AUDIT_PERMISSIONS: Permission[] = TRAILS.map((trail) => trail.needs);

export function AuditPage() {
  const { can } = usePermissions();
  const open = TRAILS.filter((trail) => can(trail.needs));
  const [chosen, setChosen] = useState<string>("");
  const trail = open.find((one) => one.key === chosen) ?? open[0] ?? TRAILS[0];
  const [term, setTerm] = useState("");
  const search = term.trim();
  const events = usePagedList<Schemas["AuditEvent"]>(
    ["audit", trail.key],
    trail.path,
    search ? { search } : {},
  );

  return (
    <>
      <h1 ref={events.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t(trail.title)}
      </h1>
      <p className="m-0 text-muted">{t(trail.intro)}</p>

      {open.length > 1 && (
        <SelectField
          id="audit-trail"
          label={t("audit.which")}
          value={trail.key}
          onChange={(event) => setChosen(event.target.value)}
        >
          {open.map((one) => (
            <option key={one.key} value={one.key}>
              {t(one.title)}
            </option>
          ))}
        </SelectField>
      )}

      <Field
        id="audit-search"
        label={t("audit.search")}
        type="search"
        value={term}
        onChange={(event) => setTerm(event.target.value)}
      />

      {events.error && <Alert tone="danger">{events.error.message}</Alert>}
      {events.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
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
              <span>{event.actor?.full_name ?? t("audit.system")}</span>
              <time dateTime={event.at}>{formatDateTime(event.at)}</time>
            </span>
          </li>
        ))}
      </ul>
      <Pager page={events.page} pages={events.pages} onPage={events.goTo} />
    </>
  );
}
