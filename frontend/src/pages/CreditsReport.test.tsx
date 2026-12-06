import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT } from "../test/students";

const ACCOUNTANT = ["students.read", "payments.collect"];
const REPORT = "/reports/credits/";
const STUDENTS = "/reports/credits/students/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const CREDITS = {
  extracted_at: EXTRACTED,
  department: null,
  rows: [
    { admin_status: "active", admin_status_label: "نشط", currency: "SDG", students: 1, amount: "25000.00" },
    { admin_status: "withdrawn", admin_status_label: "منسحب", currency: "SDG", students: 2, amount: "50000.00" },
    { admin_status: "active", admin_status_label: "نشط", currency: "USD", students: 2, amount: "40.00" },
  ],
  totals: [
    { currency: "SDG", students: 3, amount: "75000.00" },
    { currency: "USD", students: 2, amount: "40.00" },
  ],
};

const EMPTY_COLLECTION = {
  extracted_at: EXTRACTED,
  since: "2026-12-05",
  until: "2026-12-05",
  department: null,
  totals: [],
  collectors: [],
  fees: [],
  credited: [],
  methods: [],
  change: [],
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(CREDITS));
  server.on("GET", "/reports/collection/", () => json(EMPTY_COLLECTION));
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.credits") });
}

async function shown() {
  return within(await screen.findByRole("table", { name: t("reports.credits") }));
}

describe("the credit students hold", () => {
  it("counts the holders by standing, each currency apart, every count opening them", async () => {
    finance();
    renderApp("/reports");
    const table = await shown();

    expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    expect(table.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.standing"),
      t("reports.holders"),
      t("reports.held"),
    ]);
    const [, active, left, dollars, poundsTotal, dollarsTotal] = table.getAllByRole("row") as HTMLElement[];
    expect(active).toHaveTextContent(/^نشط125,000 ج\.س$/);
    expect(dollars).toHaveTextContent(/^نشط240 دولار$/);
    expect(within(left as HTMLElement).getByRole("link", { name: "منسحب · ج.س: 2" })).toHaveAttribute(
      "href",
      "/reports/credits/students?status=withdrawn&currency=SDG",
    );
    expect(left).toHaveTextContent("50,000 ج.س");
    expect(poundsTotal).toHaveTextContent(`${t("reports.total")} · ج.س375,000 ج.س`);
    expect(
      within(dollarsTotal as HTMLElement).getByRole("link", { name: `${t("reports.total")} · دولار: 2` }),
    ).toHaveAttribute("href", "/reports/credits/students?currency=USD");
  });

  it("is narrowed to a department, and so is every count", async () => {
    const server = finance();
    const narrowed = `${REPORT}?department=2`;
    server.on("GET", narrowed, () =>
      json({ ...CREDITS, department: 2, rows: [CREDITS.rows[0]], totals: [{ currency: "SDG", students: 1, amount: "25000.00" }] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "2");
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.department")}: ${BA.name}`,
      ),
    );
    expect(within(section()).getByRole("link", { name: "نشط · ج.س: 1" })).toHaveAttribute(
      "href",
      "/reports/credits/students?department=2&status=active&currency=SDG",
    );
  });

  it("says when no student holds credit", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...CREDITS, rows: [], totals: [] }));
    renderApp("/reports");
    expect(await within(await screen.findByRole("region", { name: t("reports.credits") })).findByText(t("reports.noCredits"))).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.credits") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not collect", async () => {
    const server = finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.credits") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const HOLDER = {
  enrollment: 201,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  admin_status: "withdrawn",
  admin_status_label: "منسحب",
  held: "50000.00",
  currency: "SDG",
  last_moved_at: "2026-11-30T09:00:00Z",
};

describe("the holders behind a number", () => {
  it("names the standing and currency and lists each holder with the credit and its last move", async () => {
    const server = finance();
    serveList(server, STUDENTS, [HOLDER, { ...HOLDER, enrollment: 202, student: 102, name_ar: "طالب تجريبي 2", held: "100.00" }], "department=1&status=withdrawn&currency=SDG");
    renderApp("/reports/credits/students?department=1&status=withdrawn&currency=SDG");

    const table = await screen.findByRole("table", { name: t("reports.creditsBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.creditsBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.department")}: ${IT.name} · ${t("reports.standing")}: منسحب · ${t("reports.currency")}: ج.س`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 2`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.held"),
      t("reports.lastMoved"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(
      `طالب تجريبي 1METC-2026-0001 · علوم الحاسوب${t("enrollment.withdrawn")}`,
    );
    const [held, moved] = within(row as HTMLElement).getAllByRole("cell");
    expect(held).toHaveTextContent(/^50,000 ج\.س$/);
    expect(moved).toHaveTextContent(formatDate("2026-11-30T09:00:00Z"));
  });

  it("carries no badge for an active holder, and names only the currency it was opened by", async () => {
    const server = finance();
    serveList(server, STUDENTS, [{ ...HOLDER, admin_status: "active", admin_status_label: "نشط", currency: "USD", held: "10.00" }], "currency=USD");
    renderApp("/reports/credits/students?currency=USD");
    const table = await screen.findByRole("table", { name: t("reports.creditsBehind") });
    expect(within(table).getAllByRole("rowheader")[0]).toHaveTextContent(/^طالب تجريبي 1METC-2026-0001 · علوم الحاسوب$/);
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(`${t("reports.currency")}: دولار`);
  });

  it("says when no holder matches", async () => {
    const server = finance();
    serveList(server, STUDENTS, [], "status=graduated");
    renderApp("/reports/credits/students?status=graduated");
    expect(await screen.findByText(t("reports.noCredits"))).toBeVisible();
  });
});
