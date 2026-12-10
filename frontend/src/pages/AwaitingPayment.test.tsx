import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const LIST = "/reports/awaiting-payment/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const FROZEN = {
  id: 1,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  enrollment: 201,
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  kind: "freeze",
  kind_label: "تجميد",
  term: { id: 9, year_name: "2026-2027", half_label: "الفصل الأول" },
  timing: "before",
  timing_label: "قبل الحد الفاصل",
  reason: "ظروف صحية",
  requested_at: "2026-11-25T09:00:00Z",
  requested_by_name: "مسجل تقانة المعلومات",
  permit: { id: 41, number: 260041, total: "100.00", currency: "USD", expires_on: "2026-12-02", expired: true },
};

const LEAVING = {
  ...FROZEN,
  id: 2,
  student: 102,
  name_ar: "طالب تجريبي 2",
  kind: "withdrawal",
  kind_label: "انسحاب",
  reason: "ظروف عائلية",
  requested_at: "2026-12-05T08:00:00Z",
  permit: { id: 42, number: 260042, total: "20000.00", currency: "SDG", expires_on: "2026-12-05", expired: false },
};

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json([YEAR]));
  serveList(server, LIST, [FROZEN, LEAVING]);
  server.on("GET", "/reports/status-changes/", () =>
    json({ extracted_at: EXTRACTED, since: null, until: null, department: null, rows: [], frozen: 0, unfrozen: 0, voluntary: 0, death: 0, dropout: 0, returned: 0 }),
  );
  server.on("GET", "/reports/moves/", () =>
    json({ extracted_at: EXTRACTED, year: null, department: null, rows: [], moved_within: 0, moved_in: 0, repeating: 0, pending_review: 0, suspended: 0 }),
  );
  server.on("GET", "/reports/students/", () =>
    json({ extracted_at: EXTRACTED, term: null, department: null, rows: [], unregistered: 0, registered: 0, fully_registered: 0, students: 0 }),
  );
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  server.on("GET", "/reports/discount-delegations/", () => json({ extracted_at: EXTRACTED, in_force_only: true, delegations: [] }));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.awaiting") });
}

describe("requests awaiting payment", () => {
  it("lists each request the longest waiting first, with the permit it waits on", async () => {
    registry();
    renderApp("/reports");
    const table = await screen.findByRole("table", { name: t("reports.awaiting") });

    expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.request")}: ${t("reports.allRequests")} · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.count")}: 2`,
    );
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.request"),
      t("reports.reason"),
      t("reports.requestedAt"),
      t("reports.permit"),
    ]);
    const [frozen, leaving] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(frozen as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(frozen).toHaveTextContent("تجميد");
    expect(frozen).toHaveTextContent("قبل الحد الفاصل");
    expect(within(frozen as HTMLElement).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    expect(frozen).toHaveTextContent("ظروف صحية");
    expect(frozen).toHaveTextContent(formatDateTime("2026-11-25T09:00:00Z"));
    expect(frozen).toHaveTextContent(`${t("reports.requestedBy")}: مسجل تقانة المعلومات`);
    expect(within(frozen as HTMLElement).getByRole("link", { name: "260041" })).toHaveAttribute("href", "/permits/41");
    expect(frozen).toHaveTextContent(`${t("permit.expiresOn")}: ${formatDate("2026-12-02")}`);
    // Its last day has passed: it is to be cancelled or replaced.
    expect(frozen).toHaveTextContent(t("permit.expired"));
    expect(frozen).not.toHaveTextContent(t("permit.issued"));

    expect(frozen).toHaveTextContent("100 دولار");
    expect(leaving).toHaveTextContent("انسحاب");
    expect(leaving).toHaveTextContent("20,000 ج.س");
    expect(leaving).toHaveTextContent(t("permit.issued"));
    expect(leaving).not.toHaveTextContent(t("permit.expired"));
  });

  it("is narrowed to a kind and a department", async () => {
    const server = registry();
    serveList(server, LIST, [FROZEN], "kind=freeze&department=1");
    const user = userEvent.setup();
    renderApp("/reports");
    await screen.findByRole("table", { name: t("reports.awaiting") });

    const kinds = within(section()).getByLabelText(t("reports.request"));
    expect(within(kinds).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("reports.allRequests"),
      t("reports.freezes"),
      t("reports.withdrawals"),
    ]);
    await user.selectOptions(kinds, "freeze");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");

    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() =>
      expect(line).toHaveTextContent(
        `${t("reports.request")}: ${t("reports.freezes")} · ${t("reports.department")}: ${IT.name} · ${t("reports.count")}: 1`,
      ),
    );
    expect(within(section()).getAllByRole("row")).toHaveLength(2);
  });

  it("says when nothing waits", async () => {
    const server = registry();
    serveList(server, LIST, []);
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.awaiting") })).findByText(t("reports.noAwaiting")),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", listPath(LIST, "", 0), () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.awaiting") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.awaiting") })).toBeNull();
    expect(server.callsTo("GET", LIST)).toHaveLength(0);
  });
});
