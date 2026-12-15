import { Download, Printer } from "lucide-react";
import { useState } from "react";

import { downloadStudents } from "../api/students";
import { t } from "../i18n";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ButtonLink } from "../ui/ButtonLink";

/** The list as it is narrowed now, every page of it: as one Excel file, or a page to print. */
export function StudentsExport({ filters }: { filters: Record<string, string> }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string>();
  return (
    <>
      <Button
        variant="secondary"
        busy={busy}
        onClick={() => {
          setFailed(undefined);
          setBusy(true);
          downloadStudents(filters)
            .catch((error: unknown) =>
              setFailed(error instanceof Error ? error.message : t("error.unexpected")),
            )
            .finally(() => setBusy(false));
        }}
      >
        <Download aria-hidden="true" className="size-4" />
        {t("students.excel")}
      </Button>
      <ButtonLink
        to={`/students/print${Object.keys(filters).length ? `?${new URLSearchParams(filters).toString()}` : ""}`}
        variant="secondary"
      >
        <Printer aria-hidden="true" className="size-4" />
        {t("students.print")}
      </ButtonLink>
      {failed && (
        <div className="basis-full">
          <Alert tone="danger">{failed}</Alert>
        </div>
      )}
    </>
  );
}
