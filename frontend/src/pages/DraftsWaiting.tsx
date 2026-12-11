import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import {
  ADMISSION_DRAFT,
  draftsKey,
  isRegistrationDraft,
  liveDrafts,
  OLD_STUDENT_DRAFT,
  ROSTER_DRAFT,
} from "../api/drafts";
import type { Draft, RosterValues } from "../api/drafts";
import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { useAccount } from "../session/SessionProvider";

/** Where a draft's form is, and what to call it in the list. */
function place(draft: Draft<unknown>): { to: string; name: string } | null {
  if (isRegistrationDraft(draft)) {
    const { student, enrollmentId, termLabel } = draft.values;
    return {
      to: `/students/${student.id}/enrollments/${enrollmentId}/register`,
      name: `${t("drafts.registration")}: ${student.name} (${student.number}) · ${termLabel}`,
    };
  }
  if (draft.scope === ADMISSION_DRAFT) {
    return { to: "/students/new", name: t("drafts.admission") };
  }
  if (draft.scope === OLD_STUDENT_DRAFT) {
    return { to: "/students/old/new", name: t("drafts.oldStudent") };
  }
  if (draft.scope === ROSTER_DRAFT) {
    const { file } = (draft as Draft<RosterValues>).values;
    return { to: "/rosters", name: `${t("drafts.roster")}: ${file.name}` };
  }
  return null;
}

/**
 * What this account prepared on this device and has not sent: each leads back to its form,
 * where the employee sends it. Nothing here was taken by the server, and nothing is sent
 * without the employee (plan §11).
 */
export function DraftsWaiting() {
  const me = useAccount();
  const drafts = useQuery({
    queryKey: draftsKey(me.id),
    queryFn: () => liveDrafts(me.id),
    staleTime: 0,
    gcTime: 0,
  });
  const waiting = (drafts.data ?? [])
    .map((draft) => ({ draft, place: place(draft) }))
    .sort((one, other) => one.draft.startedAt.localeCompare(other.draft.startedAt));
  if (waiting.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby="drafts-waiting" className="grid gap-2 card">
      <h2 id="drafts-waiting" className="m-0 text-lg font-bold text-heading">
        {t("drafts.title")}
      </h2>
      <p className="m-0 text-sm text-muted">{t("drafts.hint")}</p>
      <ul className="m-0 grid list-none gap-2 p-0">
        {waiting.map(({ draft, place: found }) =>
          found ? (
            <li key={draft.scope} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <span>
                {found.name}
                <span className="text-sm text-muted">
                  {" "}
                  · {t("draft.number")} {draft.number} · {t("draft.savedAt")}{" "}
                  {formatDateTime(draft.savedAt)}
                </span>
              </span>
              <Link to={found.to} className="font-semibold text-link underline">
                {t("drafts.open")}
              </Link>
            </li>
          ) : null,
        )}
      </ul>
    </section>
  );
}
