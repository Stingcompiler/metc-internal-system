import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const REPORT = "/reports/status-changes/";
const BEHIND = "/reports/status-changes/decisions/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const SCIENCE = { department: 1, department_name: IT.name, program: 7, program_name: "علوم الحاسوب" };
const BUSINESS = { department: 2, department_name: BA.name, program: 11, program_name: "المحاسبة" };
const NONE = { frozen: 0, unfrozen: 0, voluntary: 0, death: 0, dropout: 0, returned: 0 };

const CHANGES = {
  extracted_at: EXTRACTED,
  since: null,
  until: null,
  department: null,
  rows: [
    { ...BUSINESS, ...NONE, death: 1 },
    { ...SCIENCE, frozen: 3, unfrozen: 1, voluntary: 2, death: 0, dropout: 1, returned: 1 },
  ],
  frozen: 3,
  unfrozen: 1,
  voluntary: 2,
  death: 1,
  dropout: 1,
  returned: 1,
};

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", REPORT, () => json(CHANGES));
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
  return screen.getByRole("region", { name: t("reports.statusChanges") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.statusChanges") });
  return section();
}

describe("the freezes and withdrawals report", () => {
  it("counts each program's approved changes, every number opening its decisions", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.days")}: ${t("reports.allDays")} · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    expect(within(report).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.program"),
      t("reports.changes.frozen"),
      t("reports.changes.unfrozen"),
      t("reports.changes.voluntary"),
      t("reports.changes.death"),
      t("reports.changes.dropout"),
      t("reports.changes.returned"),
    ]);
    const rows = within(report).getAllByRole("row") as HTMLElement[];
    expect(rows).toHaveLength(4);
    expect(rows[1]).toHaveTextContent("المحاسبة");
    expect(within(rows[1] as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["0", "0", "0", "1", "0", "0"]);
    // A zero opens nothing.
    expect(within(rows[1] as HTMLElement).getAllByRole("link")).toHaveLength(1);

    const science = rows[2] as HTMLElement;
    const opens = (label: string, count: string) =>
      within(science).getByRole("link", { name: `علوم الحاسوب · ${label}: ${count}` }).getAttribute("href");
    expect(opens(t("reports.changes.frozen"), "3")).toBe("/reports/status-changes/decisions?program=7&change=frozen");
    expect(opens(t("reports.changes.unfrozen"), "1")).toBe("/reports/status-changes/decisions?program=7&change=unfrozen");
    expect(opens(t("reports.changes.voluntary"), "2")).toBe("/reports/status-changes/decisions?program=7&change=voluntary");
    expect(opens(t("reports.changes.dropout"), "1")).toBe("/reports/status-changes/decisions?program=7&change=dropout");
    expect(opens(t("reports.changes.returned"), "1")).toBe("/reports/status-changes/decisions?program=7&change=returned");

    const totals = rows[3] as HTMLElement;
    expect(within(totals).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["3", "1", "2", "1", "1", "1"]);
    expect(
      within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("reports.changes.death")}: 1` }),
    ).toHaveAttribute("href", "/reports/status-changes/decisions?change=death");
  });

  it("is narrowed to days and a department, and its numbers keep them", async () => {
    const server = registry();
    const narrowed = `${REPORT}?from=2026-11-01&to=2026-11-30&department=1`;
    server.on("GET", narrowed, () =>
      json({ ...CHANGES, since: "2026-11-01", until: "2026-11-30", department: 1, rows: [CHANGES.rows[1]] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.type(within(section()).getByLabelText(t("reports.from")), "2026-11-01");
    await user.type(within(section()).getByLabelText(t("reports.to")), "2026-11-30");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");

    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() =>
      expect(line).toHaveTextContent(
        `${t("reports.days")}: ${formatDate("2026-11-01")} – ${formatDate("2026-11-30")} · ${t("reports.department")}: ${IT.name}`,
      ),
    );
    expect(
      within(section()).getByRole("link", { name: `علوم الحاسوب · ${t("reports.changes.frozen")}: 3` }),
    ).toHaveAttribute("href", "/reports/status-changes/decisions?from=2026-11-01&to=2026-11-30&department=1&program=7&change=frozen");
  });

  it("says when nothing changed in the days", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...CHANGES, ...NONE, rows: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.statusChanges") })).findByText(t("reports.noStatusChanges")),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.statusChanges") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.statusChanges") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const LEAVER = {
  id: 1,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  enrollment: 201,
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  kind: "withdrawal",
  kind_label: "انسحاب",
  cause: "voluntary",
  cause_label: "انسحاب اختياري",
  term: { id: 9, year_name: "2026-2027", half_label: "الفصل الأول" },
  timing: "before",
  timing_label: "قبل الحد الفاصل",
  reason: "ظروف عائلية",
  reference: "",
  approved_at: "2026-11-20T09:00:00Z",
};

const DIED = {
  ...LEAVER,
  id: 2,
  student: 102,
  name_ar: "طالب تجريبي 2",
  cause: "death",
  cause_label: "وفاة",
  term: null,
  timing: "",
  timing_label: "—",
  reason: "توفي الطالب",
  reference: "خطاب الأسرة 12",
};

describe("the decisions behind a number", () => {
  it("names the days, the program and the change, and shows each decision with its reason", async () => {
    const server = registry();
    serveList(server, BEHIND, [LEAVER], "from=2026-11-01&program=7&change=voluntary");
    renderApp("/reports/status-changes/decisions?from=2026-11-01&program=7&change=voluntary");

    const table = await screen.findByRole("table", { name: t("reports.changesBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.changesBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.days")}: ${formatDate("2026-11-01")} – … · ${t("reports.program")}: علوم الحاسوب · ${t("reports.changes.voluntary")}`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 1`);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(row).toHaveTextContent("انسحاب اختياري");
    expect(row).toHaveTextContent("قبل الحد الفاصل");
    expect(within(row as HTMLElement).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    expect(row).toHaveTextContent(formatDateTime("2026-11-20T09:00:00Z"));
    // No reference was written, so none is named.
    expect(row).not.toHaveTextContent(t("reports.reference"));
  });

  it("shows a death without a term, with its reference", async () => {
    const server = registry();
    serveList(server, BEHIND, [DIED], "change=death");
    renderApp("/reports/status-changes/decisions?change=death");

    const table = await screen.findByRole("table", { name: t("reports.changesBehind") });
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.days")}: ${t("reports.allDays")} · ${t("reports.changes.death")}`,
    );
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(row).toHaveTextContent(`${t("reports.reference")}: خطاب الأسرة 12`);
    expect(row).toHaveTextContent("وفاة");
    expect(row).not.toHaveTextContent("قبل الحد الفاصل");
    // No term, and no timing beside it.
    expect(within(row as HTMLElement).getAllByRole("cell")[2]).toHaveTextContent(/^—$/);
  });

  it("says when no decision matches", async () => {
    const server = registry();
    serveList(server, BEHIND, [], "change=returned");
    renderApp("/reports/status-changes/decisions?change=returned");
    expect(await screen.findByText(t("reports.noChanges"))).toBeVisible();
  });
});
