import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter, formatDate, formatDateTime, formatMonth } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT } from "../test/students";

const ACCOUNTANT = ["students.read", "payments.collect"];
const REPORT = "/reports/receipts/";
const RECEIPTS = "/reports/receipts/list/";
const EXTRACTED = "2026-12-13T10:30:00Z";
const WEEK = "from=2026-12-12&to=2026-12-18";
const NEXT_WEEK = "from=2026-12-19&to=2026-12-25";
const PAGE = `/reports/receipts?period=week&${WEEK}`;

const SUMMARY = {
  extracted_at: EXTRACTED,
  since: "2026-12-12",
  until: "2026-12-18",
  by: "day",
  totals: [
    { currency: "SDG", receipts: 2, amount: "700000.00" },
    { currency: "USD", receipts: 1, amount: "350.00" },
  ],
  spans: [
    { start: "2026-12-13", currency: "SDG", receipts: 1, amount: "350000.00" },
    { start: "2026-12-13", currency: "USD", receipts: 1, amount: "350.00" },
    { start: "2026-12-12", currency: "SDG", receipts: 1, amount: "350000.00" },
  ],
  collectors: [
    { id: 8, name: "المدير المالي" },
    { id: 9, name: "محاسب تقانة المعلومات" },
  ],
};

const RECEIPT = {
  id: 41,
  number: 260041,
  business_date: "2026-12-13",
  posted_at: "2026-12-13T09:00:00Z",
  source: "direct",
  source_label: "مباشر",
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  program_name: "علوم الحاسوب",
  received_by_name: "المدير المالي",
  total: "350.00",
  credited: "0.00",
  currency: "USD",
  fees: ["رسوم التسجيل", "رسوم الدراسة"],
  methods: ["تحويل بنكي"],
};

const EMPTY = { ...SUMMARY, totals: [], spans: [], collectors: [] };

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/treasury/currencies/", () =>
    json([
      { code: "SDG", name: "جنيه سوداني", is_base: true },
      { code: "USD", name: "دولار أمريكي", is_base: false },
    ]),
  );
  return server;
}

/** Serves one period: its summary and its receipts. */
function serve(server: FakeServer, filters: string, summary: unknown, rows: unknown[], by = "day") {
  server.on("GET", `${REPORT}?${filters}&by=${by}`, () => json(summary));
  serveList(server, RECEIPTS, rows, filters);
}

function rowsOf(name: string): HTMLElement[] {
  return within(screen.getByRole("table", { name })).getAllByRole("row").slice(1) as HTMLElement[];
}

describe("the receipts collected over a period", () => {
  it("shows the period's total in each currency, each day, and every receipt", async () => {
    const server = finance();
    serve(server, WEEK, SUMMARY, [RECEIPT, { ...RECEIPT, id: 42, number: 260042, source: "emergency" }]);
    renderApp(PAGE);

    expect(await screen.findByRole("heading", { level: 1, name: t("receiptsReport.title") })).toBeVisible();
    await screen.findByRole("table", { name: t("receiptsReport.totals") });
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.businessDays")}: ${formatDate("2026-12-12")} – ${formatDate("2026-12-18")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    // Two currencies are two totals, never one sum.
    expect(rowsOf(t("receiptsReport.totals")).map((row) => row.textContent)).toEqual([
      "ج.س2700,000 ج.س",
      "دولار1350 دولار",
    ]);
    const days = rowsOf(t("receiptsReport.byDay"));
    expect(days).toHaveLength(3);
    expect(days[0]).toHaveTextContent(`${formatDate("2026-12-13")}1350,000 ج.س`);
    expect(days[2]).toHaveTextContent(formatDate("2026-12-12"));

    const [row, paper] = rowsOf(t("receiptsReport.list"));
    expect(within(row as HTMLElement).getByRole("link", { name: "260041" })).toHaveAttribute("href", "/receipts/41");
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(row).toHaveTextContent("رسوم التسجيل، رسوم الدراسةتحويل بنكي");
    expect(row).toHaveTextContent("المدير المالي350 دولار");
    expect(paper).toHaveTextContent(t("reports.paperReceipt"));
    expect(screen.queryByText(t("receiptsReport.methodNote"))).toBeNull();
  });

  it("is today's when no period is asked for", async () => {
    const server = finance();
    const today = dayAfter(0);
    serve(server, `from=${today}&to=${today}`, { ...EMPTY, since: today, until: today }, []);
    renderApp("/reports/receipts");

    expect(await screen.findByText(t("receiptsReport.none"))).toBeVisible();
    expect(screen.getByRole("combobox", { name: t("period.label") })).toHaveValue("day");
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.businessDays")}: ${formatDate(today)} ·`,
    );
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("steps to the week after and the week before", async () => {
    const server = finance();
    serve(server, WEEK, SUMMARY, [RECEIPT]);
    serve(server, NEXT_WEEK, { ...EMPTY, since: "2026-12-19", until: "2026-12-25" }, []);
    const user = userEvent.setup();
    renderApp(PAGE);
    await screen.findByRole("table", { name: t("receiptsReport.totals") });

    await user.click(screen.getByRole("button", { name: t("period.after.week") }));

    expect(await screen.findByText(t("receiptsReport.none"))).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${formatDate("2026-12-19")} – ${formatDate("2026-12-25")}`,
    );
    await user.click(screen.getByRole("button", { name: t("period.before.week") }));
    expect(await screen.findByRole("table", { name: t("receiptsReport.totals") })).toBeVisible();
  });

  it("reads a year month by month", async () => {
    const server = finance();
    const year = "from=2026-01-01&to=2026-12-31";
    const monthly = {
      ...SUMMARY,
      since: "2026-01-01",
      until: "2026-12-31",
      by: "month",
      spans: [
        { start: "2026-12-01", currency: "SDG", receipts: 2, amount: "700000.00" },
        { start: "2026-11-01", currency: "USD", receipts: 1, amount: "350.00" },
      ],
    };
    serve(server, year, monthly, [RECEIPT], "month");
    renderApp(`/reports/receipts?period=year&${year}`);

    const months = await screen.findByRole("table", { name: t("receiptsReport.byMonth") });
    expect(within(months).getByRole("columnheader", { name: t("receiptsReport.month") })).toBeVisible();
    const [december, november] = within(months).getAllByRole("row").slice(1);
    expect(december).toHaveTextContent(`${formatMonth("2026-12-01")}2700,000 ج.س`);
    expect(november).toHaveTextContent(formatMonth("2026-11-01"));
    expect(screen.getByRole("button", { name: t("period.before.year") })).toBeVisible();
  });

  it("is narrowed by collector and by how the money came in, and says what a method counts", async () => {
    const server = finance();
    serve(server, WEEK, SUMMARY, [RECEIPT]);
    serve(server, `${WEEK}&collector=9`, { ...SUMMARY, totals: [SUMMARY.totals[0]] }, []);
    serve(server, `${WEEK}&collector=9&method=cash`, { ...SUMMARY, totals: [SUMMARY.totals[0]] }, []);
    const user = userEvent.setup();
    renderApp(PAGE);
    await screen.findByRole("table", { name: t("receiptsReport.totals") });

    await user.selectOptions(screen.getByRole("combobox", { name: t("reports.collector") }), "محاسب تقانة المعلومات");
    await waitFor(() => expect(rowsOf(t("receiptsReport.totals"))).toHaveLength(1));
    await user.selectOptions(screen.getByRole("combobox", { name: t("reports.method") }), t("reports.cash"));

    expect(await screen.findByText(t("receiptsReport.methodNote"))).toBeVisible();
    await waitFor(() =>
      expect(server.callsTo("GET", listPath(RECEIPTS, `${WEEK}&collector=9&method=cash`))).toHaveLength(1),
    );
    // The collector chosen stays chosen across the reload of the report.
    expect(screen.getByRole("combobox", { name: t("reports.collector") })).toHaveValue("9");
  });

  it("moves the other end when days chosen by hand would end before they start", async () => {
    const server = finance();
    serve(server, WEEK, SUMMARY, [RECEIPT]);
    serve(server, "from=2026-12-20&to=2026-12-20", { ...EMPTY, since: "2026-12-20", until: "2026-12-20" }, []);
    const user = userEvent.setup();
    renderApp(PAGE);
    await screen.findByRole("table", { name: t("receiptsReport.totals") });

    await user.selectOptions(screen.getByRole("combobox", { name: t("period.label") }), t("period.custom"));
    const from = screen.getByLabelText(t("reports.from"));
    expect(from).toHaveValue("2026-12-12");
    expect(screen.queryByRole("button", { name: t("period.after.week") })).toBeNull();
    fireEvent.change(from, { target: { value: "2026-12-20" } });

    await waitFor(() => expect(screen.getByLabelText(t("reports.to"))).toHaveValue("2026-12-20"));
    expect(await screen.findByText(t("receiptsReport.none"))).toBeVisible();
  });

  it("shows the server's refusal", async () => {
    const server = finance();
    server.on("GET", `${REPORT}?${WEEK}&by=day`, () => apiError(403, "ROLE_REQUIRED", "التحصيل للمدير المالي وموظفي الحسابات."));
    serveList(server, RECEIPTS, [], WEEK);
    renderApp(PAGE);
    expect(await screen.findByRole("alert")).toHaveTextContent("التحصيل للمدير المالي وموظفي الحسابات.");
  });

  it("is linked from the reports page for those who collect, and for no one else", async () => {
    finance();
    renderApp("/reports");
    const separate = await screen.findByRole("navigation", { name: t("reports.separate") });
    expect(within(separate).getByRole("link", { name: t("receiptsReport.title") })).toHaveAttribute("href", "/reports/receipts");
  });

  it("is not offered to a registrar", async () => {
    finance(["students.read", "reports.registry"]);
    renderApp("/reports");
    await screen.findByRole("heading", { level: 1, name: t("reports.title") });
    expect(screen.queryByRole("navigation", { name: t("reports.separate") })).toBeNull();
  });
});
