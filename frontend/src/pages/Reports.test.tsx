import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const REGISTRAR = ["students.read", "students.write"];
const ACADEMIC = ["certificates.decide"];

const REPORT = "/reports/certificates/";
const KINDS = [
  { id: 1, name: "كشف درجات", needs_passport: false, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "شهادة تخرج", needs_passport: true, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
];
const DEPARTMENTS = [
  { id: 7, name: "تقانة المعلومات" },
  { id: 8, name: "إدارة الأعمال" },
];
const EXTRACTED = "2026-12-05T10:30:00Z";
const OLDEST = "2026-11-20T08:00:00Z";

type Status = { status: string; status_label: string; waits_on: string; waits_on_label: string; count: number; oldest_since: string | null };

const STATUSES: Status[] = [
  { status: "submitted", status_label: "قيد إعداد المسجل", waits_on: "registry", waits_on_label: "التسجيل", count: 2, oldest_since: "2026-12-01T08:00:00Z" },
  { status: "finance_review", status_label: "بانتظار خلو الطرف", waits_on: "finance", waits_on_label: "المالية", count: 0, oldest_since: null },
  { status: "academic_review", status_label: "بانتظار الاعتماد العلمي", waits_on: "academic", waits_on_label: "الشؤون العلمية", count: 3, oldest_since: OLDEST },
  { status: "delivered", status_label: "سُلِّمت", waits_on: "", waits_on_label: "", count: 4, oldest_since: "2026-10-01T08:00:00Z" },
];

function report(kind: number | null = null, department: number | null = null, statuses = STATUSES) {
  return { extracted_at: EXTRACTED, kind, department, statuses };
}

function reports(permissions: string[]): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/certificate-kinds/", () => json(KINDS));
  server.on("GET", "/college/departments/", () => json(DEPARTMENTS));
  server.on("GET", REPORT, () => json(report()));
  return server;
}

async function table() {
  return screen.findByRole("table", { name: t("reports.certificates") });
}

function rowOf(scope: HTMLElement, label: string) {
  return within(scope).getByRole("rowheader", { name: label }).closest("tr") as HTMLElement;
}

describe("the certificate tracking report", () => {
  it("counts each status, says whom it waits on and since when, and opens each count", async () => {
    reports(REGISTRAR);
    renderApp("/reports");

    const shown = await table();
    expect(
      within(shown)
        .getAllByRole("rowheader")
        .map((cell) => cell.textContent),
    ).toEqual([...STATUSES.map((one) => one.status_label), t("reports.total")]);

    const waiting = rowOf(shown, "بانتظار الاعتماد العلمي");
    expect(waiting).toHaveTextContent("الشؤون العلمية");
    expect(waiting).toHaveTextContent(formatDateTime(OLDEST));
    expect(within(waiting).getByRole("link", { name: "بانتظار الاعتماد العلمي: ٣" })).toHaveAttribute(
      "href",
      "/certificates?status=academic_review&order=waiting",
    );
    // Nothing waits on an office once a request is delivered: no office, no age.
    const delivered = rowOf(shown, "سُلِّمت");
    expect(delivered).not.toHaveTextContent(formatDateTime("2026-10-01T08:00:00Z"));
    // A status with none in it has nothing to open.
    expect(within(rowOf(shown, "بانتظار خلو الطرف")).queryByRole("link")).toBeNull();
    expect(rowOf(shown, t("reports.total"))).toHaveTextContent("٩");

    const line = screen.getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(t("reports.allKinds"));
    expect(line).toHaveTextContent(t("reports.allDepartments"));
    expect(line).toHaveTextContent(formatDateTime(EXTRACTED));
  });

  it("asks again for one kind and one department, and carries them to the list", async () => {
    const server = reports(REGISTRAR);
    server.on("GET", `${REPORT}?kind=2`, () => json(report(2)));
    server.on("GET", `${REPORT}?kind=2&department=8`, () =>
      json(report(2, 8, STATUSES.map((one) => ({ ...one, count: one.status === "submitted" ? 1 : 0 })))),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await table();

    await user.selectOptions(screen.getByLabelText(t("certificates.kind")), "شهادة تخرج");
    await user.selectOptions(screen.getByLabelText(t("reports.department")), "إدارة الأعمال");

    const link = await screen.findByRole("link", { name: "قيد إعداد المسجل: ١" });
    expect(link).toHaveAttribute("href", "/certificates?status=submitted&kind=2&department=8&order=waiting");
    expect(rowOf(await table(), t("reports.total"))).toHaveTextContent("١");
    const line = screen.getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent("شهادة تخرج");
    expect(line).toHaveTextContent("إدارة الأعمال");
    expect(server.callsTo("GET", `${REPORT}?kind=2&department=8`)).toHaveLength(1);
  });

  it("gives academic affairs the way to what awaits its decision, and no one else", async () => {
    reports(ACADEMIC);
    const { unmount } = renderApp("/reports");
    expect(await screen.findByRole("link", { name: t("reports.awaitingMyDecision") })).toHaveAttribute(
      "href",
      "/certificates?status=academic_review&order=waiting",
    );
    unmount();

    reports(REGISTRAR);
    renderApp("/reports");
    await table();
    expect(screen.queryByRole("link", { name: t("reports.awaitingMyDecision") })).toBeNull();
  });

  it("prints the page as it stands", async () => {
    reports(REGISTRAR);
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    const user = userEvent.setup();
    renderApp("/reports");
    await table();

    await user.click(screen.getByRole("button", { name: t("reports.print") }));
    expect(print).toHaveBeenCalledOnce();
    // The choices stay on screen; the printed line says what they were.
    expect(screen.getByLabelText(t("certificates.kind")).closest("[data-print='hide']")).not.toBeNull();
    print.mockRestore();
  });

  it("says why when the report cannot be read", async () => {
    const server = reports(REGISTRAR);
    server.on("GET", REPORT, () => apiError(403, "FORBIDDEN", "لا تملك قراءة هذا التقرير"));
    renderApp("/reports");
    expect(await screen.findByText("لا تملك قراءة هذا التقرير")).toBeInTheDocument();
  });

  it("is not in the way of those with no certificate work", async () => {
    reports(["treasury.read"]);
    renderApp("/reports");
    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    expect(within(nav).queryByRole("link", { name: t("nav.reports") })).toBeNull();
    expect(screen.queryByRole("heading", { level: 1, name: t("reports.title") })).toBeNull();
  });
});

describe("the list a report opens", () => {
  const REQUEST = {
    id: 4,
    number: 17,
    system_no: "2024-0001",
    name_ar: "منى أحمد علي",
    kind_name: "كشف درجات",
    status: "academic_review",
    status_label: "بانتظار الاعتماد العلمي",
    waits_on: "academic",
    waits_on_label: "الشؤون العلمية",
    waiting_since: OLDEST,
    created_at: "2026-11-01T08:00:00Z",
  };

  it("keeps the report's filters, the longest waiting first, and lets them go", async () => {
    const server = reports(ACADEMIC);
    serveList(server, "/certificates/requests/", [REQUEST], "status=academic_review&kind=1&order=waiting");
    serveList(server, "/certificates/requests/", [REQUEST]);
    const user = userEvent.setup();
    renderApp("/certificates?status=academic_review&kind=1&order=waiting");

    const list = await screen.findByRole("list", { name: t("certificates.list") });
    expect(list).toHaveTextContent(`${t("certificates.since")} ${formatDateTime(OLDEST)}`);
    expect(screen.getByText(t("certificates.fromReportWaiting"), { exact: false })).toBeInTheDocument();
    expect(screen.getByLabelText(t("certificates.shown"))).toHaveValue("academic_review");

    await user.click(screen.getByRole("link", { name: t("certificates.showAll") }));
    await waitFor(() =>
      expect(server.callsTo("GET", listPath("/certificates/requests/"))).toHaveLength(1),
    );
    expect(screen.queryByText(t("certificates.fromReportWaiting"), { exact: false })).toBeNull();
    expect(screen.getByLabelText(t("certificates.shown"))).toHaveValue("all");
  });

  it("keeps the other filters when the status is changed by hand", async () => {
    const server = reports(ACADEMIC);
    serveList(server, "/certificates/requests/", [REQUEST], "status=academic_review&kind=1&order=waiting");
    serveList(server, "/certificates/requests/", [], "status=eligible&kind=1&order=waiting");
    const user = userEvent.setup();
    renderApp("/certificates?status=academic_review&kind=1&order=waiting");
    await screen.findByRole("list", { name: t("certificates.list") });

    await user.selectOptions(screen.getByLabelText(t("certificates.shown")), "eligible");
    expect(await screen.findByText(t("certificates.none"))).toBeInTheDocument();
    expect(
      server.callsTo("GET", listPath("/certificates/requests/", "status=eligible&kind=1&order=waiting")),
    ).toHaveLength(1);
  });
});
