import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const LIST = "/reports/pending-documents/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const WAITING = {
  enrollment: 201,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  admission_year_name: "2026-2027",
  admission_path: "regular",
  admission_path_label: "قبول جديد",
  docs_note: "أصل الشهادة",
  admin_status: "active",
  admin_status_label: "نشط",
  created_at: "2026-11-15T09:00:00Z",
};

const FROZEN = {
  ...WAITING,
  enrollment: 202,
  student: 102,
  name_ar: "طالب تجريبي 2",
  docs_note: "صورة الجواز",
  admin_status: "frozen",
  admin_status_label: "مجمَّد",
  created_at: "2026-11-30T09:00:00Z",
};

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json([YEAR]));
  serveList(server, LIST, [WAITING, FROZEN]);
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.pendingDocuments") });
}

describe("files awaiting an admission document", () => {
  it("lists each file the longest admitted first, with the paper awaited and the student's state", async () => {
    registry();
    renderApp("/reports");
    const table = await screen.findByRole("table", { name: t("reports.pendingDocuments") });

    expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.count")}: 2`,
    );
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.missingDocument"),
      t("reports.admittedOn"),
    ]);
    const [waiting, frozen] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(waiting as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(within(waiting as HTMLElement).getAllByRole("cell")[0]).toHaveTextContent(/^أصل الشهادة$/);
    expect(waiting).toHaveTextContent(formatDate("2026-11-15T09:00:00Z"));
    expect(within(waiting as HTMLElement).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    expect(waiting).toHaveTextContent("قبول جديد");
    // An active student carries no badge; one frozen since says so.
    expect(waiting).not.toHaveTextContent(t("enrollment.frozen"));
    expect(frozen).toHaveTextContent("صورة الجواز");
    expect(frozen).toHaveTextContent(t("enrollment.frozen"));
  });

  it("is narrowed to a department", async () => {
    const server = registry();
    serveList(server, LIST, [WAITING], "department=1");
    const user = userEvent.setup();
    renderApp("/reports");
    await screen.findByRole("table", { name: t("reports.pendingDocuments") });

    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() =>
      expect(line).toHaveTextContent(`${t("reports.department")}: ${IT.name} · ${t("reports.count")}: 1`),
    );
    expect(within(section()).getAllByRole("row")).toHaveLength(2);
  });

  it("says when no file waits", async () => {
    const server = registry();
    serveList(server, LIST, []);
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.pendingDocuments") })).findByText(
        t("reports.noPendingDocuments"),
      ),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", listPath(LIST, "", 0), () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.pendingDocuments") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.pendingDocuments") })).toBeNull();
    expect(server.callsTo("GET", LIST)).toHaveLength(0);
  });
});
