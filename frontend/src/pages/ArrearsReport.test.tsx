import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT } from "../test/students";

const ACCOUNTANT = ["students.read", "payments.collect"];
const REPORT = "/reports/arrears/";
const STUDENTS = "/reports/arrears/students/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const ARREARS = {
  extracted_at: EXTRACTED,
  department: null,
  status: null,
  fees: [
    { fee_type: "certificate", fee_label: "رسوم الشهادة", currency: "SDG", students: 1, amount: "40000.00" },
    { fee_type: "tuition", fee_label: "رسوم الدراسة", currency: "SDG", students: 2, amount: "600000.00" },
    { fee_type: "tuition", fee_label: "رسوم الدراسة", currency: "USD", students: 2, amount: "900.00" },
  ],
  totals: [
    { currency: "SDG", students: 2, amount: "640000.00" },
    { currency: "USD", students: 2, amount: "900.00" },
  ],
};

const QUIET = {
  "/reports/collection/": {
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
  },
  "/reports/credits/": { extracted_at: EXTRACTED, department: null, rows: [], totals: [] },
  "/reports/certificates/": { extracted_at: EXTRACTED, kind: null, department: null, statuses: [] },
  "/reports/certificate-decisions/": {
    extracted_at: EXTRACTED,
    kind: null,
    department: null,
    since: null,
    until: null,
    counts: [],
    returns: [],
    returns_total: 0,
  },
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(ARREARS));
  for (const [path, body] of Object.entries(QUIET)) server.on("GET", path, () => json(body));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.arrears") });
}

async function shown() {
  return within(await screen.findByRole("table", { name: t("reports.arrears") }));
}

describe("what students owe", () => {
  it("counts the debtors by fee, each currency apart, every count opening them", async () => {
    finance();
    renderApp("/reports");
    const table = await shown();

    expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.standing")}: ${t("reports.allStandings")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    expect(table.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.fee"),
      t("reports.holders"),
      t("reports.amount"),
    ]);
    const [, certificate, tuition, dollars, poundsTotal, dollarsTotal] = table.getAllByRole("row") as HTMLElement[];
    expect(certificate).toHaveTextContent(/^رسوم الشهادة140,000 ج\.س$/);
    expect(dollars).toHaveTextContent(/^رسوم الدراسة2900 دولار$/);
    expect(within(tuition as HTMLElement).getByRole("link", { name: "رسوم الدراسة · ج.س: 2" })).toHaveAttribute(
      "href",
      "/reports/arrears/students?fee=tuition&currency=SDG",
    );
    expect(poundsTotal).toHaveTextContent(`${t("reports.total")} · ج.س2640,000 ج.س`);
    expect(
      within(dollarsTotal as HTMLElement).getByRole("link", { name: `${t("reports.total")} · دولار: 2` }),
    ).toHaveAttribute("href", "/reports/arrears/students?currency=USD");
  });

  it("offers every standing, and is narrowed to one and a department, and so is every count", async () => {
    const server = finance();
    const narrowed = `${REPORT}?department=2&status=withdrawn`;
    server.on("GET", narrowed, () =>
      json({ ...ARREARS, department: 2, status: "withdrawn", fees: [ARREARS.fees[1]], totals: [ARREARS.totals[0]] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    const standing = within(section()).getByLabelText(t("reports.standing"));
    expect(within(standing).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("reports.allStandings"),
      t("reports.activeStanding"),
      t("enrollment.frozen"),
      t("enrollment.withdrawn"),
      t("enrollment.graduated"),
      t("enrollment.financially_suspended"),
      t("enrollment.transferred"),
    ]);
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "2");
    await user.selectOptions(standing, "withdrawn");
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.department")}: ${BA.name} · ${t("reports.standing")}: ${t("enrollment.withdrawn")}`,
      ),
    );
    expect(within(section()).getByRole("link", { name: "رسوم الدراسة · ج.س: 2" })).toHaveAttribute(
      "href",
      "/reports/arrears/students?department=2&status=withdrawn&fee=tuition&currency=SDG",
    );
  });

  it("names the active standing in words", async () => {
    const server = finance();
    server.on("GET", `${REPORT}?status=active`, () => json({ ...ARREARS, status: "active" }));
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();
    await user.selectOptions(within(section()).getByLabelText(t("reports.standing")), "active");
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.standing")}: ${t("reports.activeStanding")}`,
      ),
    );
  });

  it("says when no student owes", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...ARREARS, fees: [], totals: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.arrears") })).findByText(t("reports.noArrears")),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.arrears") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not collect", async () => {
    const server = finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.arrears") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const DEBTOR = {
  enrollment: 201,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  admin_status: "withdrawn",
  admin_status_label: "منسحب",
  owed: "350000.00",
  currency: "SDG",
  fee_label: "رسوم الدراسة",
  since: { id: 9, year_name: "2026-2027", half_label: "الفصل الأول" },
};

describe("the debtors behind a number", () => {
  it("names what it was opened by and lists each debtor with the debt and the oldest term owed", async () => {
    const server = finance();
    serveList(
      server,
      STUDENTS,
      [DEBTOR, { ...DEBTOR, enrollment: 202, student: 102, name_ar: "طالب تجريبي 2", owed: "1000.00" }],
      "department=1&status=withdrawn&fee=tuition&currency=SDG",
    );
    renderApp("/reports/arrears/students?department=1&status=withdrawn&fee=tuition&currency=SDG");

    const table = await screen.findByRole("table", { name: t("reports.arrearsBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.arrearsBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.department")}: ${IT.name} · ${t("reports.standing")}: ${t("enrollment.withdrawn")} · ${t("reports.fee")}: رسوم الدراسة · ${t("reports.currency")}: ج.س`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 2`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.owed"),
      t("reports.owingSince"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(
      `طالب تجريبي 1METC-2026-0001 · علوم الحاسوب${t("enrollment.withdrawn")}`,
    );
    const [owed, since] = within(row as HTMLElement).getAllByRole("cell");
    expect(owed).toHaveTextContent(/^350,000 ج\.س$/);
    expect(since).toHaveTextContent(/^الفصل الأول 2026-2027$/);
  });

  it("carries no badge for an active debtor, and names only what it was opened by", async () => {
    const server = finance();
    serveList(server, STUDENTS, [{ ...DEBTOR, admin_status: "active", admin_status_label: "نشط", fee_label: "" }], "status=active");
    renderApp("/reports/arrears/students?status=active");
    const table = await screen.findByRole("table", { name: t("reports.arrearsBehind") });
    expect(within(table).getAllByRole("rowheader")[0]).toHaveTextContent(/^طالب تجريبي 1METC-2026-0001 · علوم الحاسوب$/);
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.standing")}: ${t("reports.activeStanding")}`,
    );
  });

  it("says when no debtor matches", async () => {
    const server = finance();
    serveList(server, STUDENTS, [], "currency=USD");
    renderApp("/reports/arrears/students?currency=USD");
    expect(await screen.findByText(t("reports.noArrears"))).toBeVisible();
  });
});
