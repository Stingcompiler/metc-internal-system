import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime, formatMonth } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const MANAGER = ["students.read", "reports.budget"];
const REPORT = "/reports/budget/";
const VOUCHERS = "/reports/budget/vouchers/";
const EXTRACTED = "2026-12-06T10:30:00Z";

const line = (key: string, name: string, currency: string, amount: string, base: string | null) => ({
  key,
  name,
  currency,
  amount,
  base_amount: base,
  unrated: base === null ? 1 : 0,
});

const BUDGET = {
  extracted_at: EXTRACTED,
  since: "2026-12-01",
  until: "2026-12-31",
  base_currency: "SDG",
  revenue: [
    line("tuition", "رسوم الدراسة", "SDG", "600000.00", "600000.00"),
    line("tuition", "رسوم الدراسة", "USD", "300.00", "750000.00"),
    line("credited", "زاد على الإذن رصيداً للطالب", "USD", "10.00", "25000.00"),
  ],
  spending: [line("4", "قرطاسية", "USD", "40.00", "120000.00")],
  totals: [
    { currency: "SDG", revenue: "600000.00", spending: "0.00", net: "600000.00" },
    { currency: "USD", revenue: "310.00", spending: "40.00", net: "270.00" },
  ],
  base_revenue: "1375000.00",
  base_spending: "120000.00",
  base_net: "1255000.00",
};

const QUIET = {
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

function finance(permissions = MANAGER): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([]));
  server.on("GET", REPORT, () => json(BUDGET));
  for (const [path, body] of Object.entries(QUIET)) server.on("GET", path, () => json(body));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.budget") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.revenue") });
  return section();
}

describe("the monthly budget", () => {
  it("weighs the month's revenue by fee against its spending by kind, each also in pounds", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.month")}: ${formatMonth("2026-12-01")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const revenue = within(report).getByRole("table", { name: t("reports.revenue") });
    expect(within(revenue).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.line"),
      t("reports.amount"),
      t("reports.baseWorth"),
    ]);
    const [pounds, dollars, credited] = within(revenue).getAllByRole("row").slice(1) as HTMLElement[];
    expect(pounds).toHaveTextContent(/^رسوم الدراسة٦٠٠٬٠٠٠ ج\.س٦٠٠٬٠٠٠ ج\.س$/);
    expect(dollars).toHaveTextContent(/^رسوم الدراسة٣٠٠ دولار٧٥٠٬٠٠٠ ج\.س$/);
    expect(within(dollars as HTMLElement).getByRole("link", { name: "رسوم الدراسة: ٣٠٠ دولار" })).toHaveAttribute(
      "href",
      "/reports/collection/receipts?from=2026-12-01&to=2026-12-31&fee=tuition&currency=USD",
    );
    expect(
      within(credited as HTMLElement).getByRole("link", { name: "زاد على الإذن رصيداً للطالب: ١٠ دولار" }),
    ).toHaveAttribute("href", "/reports/collection/receipts?from=2026-12-01&to=2026-12-31&credited=1&currency=USD");

    const spending = within(report).getByRole("table", { name: t("reports.spending") });
    const [stationery] = within(spending).getAllByRole("row").slice(1) as HTMLElement[];
    expect(stationery).toHaveTextContent(/^قرطاسية٤٠ دولار١٢٠٬٠٠٠ ج\.س$/);
    expect(within(stationery as HTMLElement).getByRole("link", { name: "قرطاسية: ٤٠ دولار" })).toHaveAttribute(
      "href",
      "/reports/budget/vouchers?month=2026-12&type=4&currency=USD",
    );

    const totals = within(report).getByRole("table", { name: t("reports.budgetTotals") });
    expect(within(totals).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.currency"),
      t("reports.revenue"),
      t("reports.spending"),
      t("reports.net"),
    ]);
    expect(within(totals).getAllByRole("row")[2]).toHaveTextContent(/^دولار٣١٠ دولار٤٠ دولار٢٧٠ دولار$/);
    expect(within(report).getByLabelText(t("reports.inBase"))).toHaveTextContent(
      `${t("reports.inBase")}: ${t("reports.revenue")} ١٬٣٧٥٬٠٠٠ ج.س · ${t("reports.spending")} ١٢٠٬٠٠٠ ج.س · ${t("reports.net")} ١٬٢٥٥٬٠٠٠ ج.س`,
    );
  });

  it("says a line has no rate, and the month is not added up in pounds", async () => {
    const server = finance();
    server.on("GET", REPORT, () =>
      json({
        ...BUDGET,
        spending: [line("4", "قرطاسية", "USD", "40.00", null)],
        base_spending: null,
        base_net: null,
      }),
    );
    renderApp("/reports");
    const report = await shown();
    const spending = within(report).getByRole("table", { name: t("reports.spending") });
    expect(within(spending).getAllByRole("row")[1]).toHaveTextContent(`قرطاسية٤٠ دولار${t("reports.noRate")}`);
    expect(within(report).getByText(t("reports.baseUnknown"))).toBeVisible();
    expect(within(report).queryByLabelText(t("reports.inBase"))).toBeNull();
  });

  it("is read for the month chosen", async () => {
    const server = finance();
    server.on("GET", `${REPORT}?month=2026-11`, () =>
      json({ ...BUDGET, since: "2026-11-01", until: "2026-11-30" }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.type(within(section()).getByLabelText(t("reports.month")), "2026-11");
    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?month=2026-11`)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(formatMonth("2026-11-01")),
    );
  });

  it("says when the month had nothing", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...BUDGET, revenue: [], spending: [], totals: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.budget") })).findByText(t("reports.noBudget")),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.budget") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is the finance manager's alone", async () => {
    const server = finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.budget") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const VOUCHER = {
  id: 31,
  number: 12,
  business_date: "2026-12-04",
  type_name: "قرطاسية",
  payee: "شركة النيل",
  purpose: "أوراق الامتحانات",
  currency: "USD",
  amount: "40.00",
  approval_reference: "ع/٢٠٢٦/٢٠",
};

describe("the vouchers behind a spending number", () => {
  it("names what it was opened by and lists each voucher with its approval", async () => {
    const server = finance();
    serveList(server, VOUCHERS, [VOUCHER, { ...VOUCHER, id: 32, number: 13 }], "month=2026-12&type=4&currency=USD");
    renderApp("/reports/budget/vouchers?month=2026-12&type=4&currency=USD");

    const table = await screen.findByRole("table", { name: t("reports.budgetVouchers") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.budgetVouchers") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.month")}: ${formatMonth("2026-12-01")} · ${t("reports.expenseType")}: قرطاسية · ${t("reports.currency")}: دولار`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: ٢`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.voucher"),
      t("reports.expenseType"),
      t("reports.payee"),
      t("reports.amount"),
      t("reports.approvalRef"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "12" })).toHaveAttribute("href", "/expenses/vouchers/31");
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(`12${formatDate("2026-12-04")}`);
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "قرطاسية",
      "شركة النيلأوراق الامتحانات",
      "٤٠ دولار",
      "ع/٢٠٢٦/٢٠",
    ]);
  });

  it("says when no voucher matches", async () => {
    const server = finance();
    serveList(server, VOUCHERS, [], "month=2026-10");
    renderApp("/reports/budget/vouchers?month=2026-10");
    expect(await screen.findByText(t("reports.noVouchers"))).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.month")}: ${formatMonth("2026-10-01")}`,
    );
  });
});
