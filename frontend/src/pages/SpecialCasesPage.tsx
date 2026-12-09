import { useState } from "react";

import { usePagedList } from "../api/paging";
import { STANDINGS, standingKey } from "../api/students";
import type { StudentBrief } from "../api/students";
import { formatCount } from "../design/format";
import { STATUS } from "../design/status";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Pager } from "../ui/Pager";
import { StudentRows } from "./StudentRows";

/** Every state but the ordinary one: these are the students an office follows up. */
const CASES = STANDINGS.filter((one) => one !== "active");

export function SpecialCasesPage() {
  const [chosen, setChosen] = useState(CASES[0]!);
  const students = usePagedList<StudentBrief>(["students", "special"], "/students/", {
    status: chosen,
  });

  return (
    <>
      <h1 ref={students.top} tabIndex={-1} className="m-0 text-xl font-bold text-heading wide:text-2xl">
        {t("special.title")}
      </h1>
      <p className="m-0 text-muted">{t("special.intro")}</p>

      <div role="group" aria-label={t("special.which")} className="flex flex-wrap gap-2">
        {CASES.map((one) => (
          <Button
            key={one}
            variant={one === chosen ? "primary" : "secondary"}
            aria-pressed={one === chosen}
            onClick={() => setChosen(one)}
          >
            {t(STATUS[standingKey(one)].label)}
          </Button>
        ))}
      </div>

      {students.error && <Alert tone="danger">{students.error.message}</Alert>}
      {students.isPending && <p className="m-0 text-muted" role="status">{t("common.loading")}</p>}
      {students.data && (
        <p className="m-0 text-sm text-muted" role="status">
          {t("students.count")}: {formatCount(students.data.count)}
        </p>
      )}
      {students.data?.count === 0 && <p className="m-0 text-muted">{t("special.none")}</p>}

      <StudentRows students={students.data?.results} />
      <Pager page={students.page} pages={students.pages} onPage={students.goTo} />
    </>
  );
}
