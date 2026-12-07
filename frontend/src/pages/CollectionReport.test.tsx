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
const REPORT = "/reports/collection/";
const RECEIPTS = "/reports/collection/receipts/";
const EXTRACTED = "2026-12-05T10:30:00Z";
const DAY = "2026-12-05";

const COLLECTION = {
  extracted_at: EXTRACTED,
  since: DAY,
  until: DAY,
  department: null,
  totals: [
    { currency: "SDG", receipts: 2, amount: "700000.00" },
    { currency: "USD", receipts: 1, amount: "350.00" },
  ],
  collectors: [
    { collector: 8, collector_name: "المدير المالي", currency: "USD", receipts: 1, amount: "350.00" },
    { collector: 9, collector_name: "محاسب تقانة المعلومات", currency: "SDG", receipts: 2, amount: "700000.00" },
  ],
  fees: [
    { fee_type: "registration", fee_label: "رسوم التسجيل", currency: "SDG", amount: "100000.00" },
    { fee_type: "tuition", fee_label: "رسوم الدراسة", currency: "USD", amount: "300.00" },
  ],
  credited: [{ currency: "USD", amount: "10.00" }],
  methods: [
    {
      method: "bank",
      method_label: "تحويل بنكي",
      bank_account: 3,
      bank_account_name: "بنك الخرطوم · حساب الدولار",
      currency: "USD",
      amount: "360.00",
    },
    { method: "cash", method_label: "نقد", bank_account: null, bank_account_name: "", currency: "SDG", amount: "602500.00" },
  ],
  change: [{ currency: "SDG", amount: "2500.00" }],
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(COLLECTION));
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.collection") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.collection") });
  return section();
}

function rowsOf(name: string): HTMLElement[] {
  return within(within(section()).getByRole("table", { name })).getAllByRole("row").slice(1) as HTMLElement[];
}

const BEHIND = `/reports/collection/receipts?from=${DAY}&to=${DAY}`;

describe("the day's collection", () => {
  it("totals each currency apart, every count opening its receipts", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.businessDays")}: ${formatDate(DAY)} · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const [pounds, dollars] = rowsOf(t("reports.collection"));
    expect(pounds).toHaveTextContent(/^ج\.س2700,000 ج\.س$/);
    expect(dollars).toHaveTextContent(/^دولار1350 دولار$/);
    expect(
      within(pounds as HTMLElement).getByRole("link", { name: `${t("reports.receipts")} · ج.س: 2` }),
    ).toHaveAttribute("href", `${BEHIND}&currency=SDG`);
  });

  it("splits it by employee and by fee, with what went to a student's credit", async () => {
    finance();
    renderApp("/reports");
    await shown();

    const [manager, accountant] = rowsOf(t("reports.byCollector"));
    expect(manager).toHaveTextContent(/^المدير المالي1350 دولار$/);
    expect(within(accountant as HTMLElement).getByRole("link", { name: "محاسب تقانة المعلومات: 700,000 ج.س" })).toHaveAttribute(
      "href",
      `${BEHIND}&collector=9&currency=SDG`,
    );

    const [registration, tuition, credited] = rowsOf(t("reports.byFee"));
    expect(registration).toHaveTextContent(/^رسوم التسجيل100,000 ج\.س$/);
    expect(within(tuition as HTMLElement).getByRole("link", { name: "رسوم الدراسة: 300 دولار" })).toHaveAttribute(
      "href",
      `${BEHIND}&fee=tuition&currency=USD`,
    );
    expect(credited).toHaveTextContent(`${t("reports.credited")}10 دولار`);
    expect(within(credited as HTMLElement).getByRole("link")).toHaveAttribute("href", `${BEHIND}&credited=1&currency=USD`);
  });

  it("shows what came in cash and into each bank account, and the change handed back", async () => {
    finance();
    renderApp("/reports");
    await shown();

    const [bank, cash, change] = rowsOf(t("reports.byMethod"));
    expect(bank).toHaveTextContent(/^بنك الخرطوم · حساب الدولار360 دولار$/);
    expect(within(bank as HTMLElement).getByRole("link")).toHaveAttribute(
      "href",
      `${BEHIND}&method=bank&currency=USD&account=3`,
    );
    expect(cash).toHaveTextContent(`${t("reports.cash")}602,500 ج.س`);
    expect(within(cash as HTMLElement).getByRole("link")).toHaveAttribute("href", `${BEHIND}&method=cash&currency=SDG`);
    expect(change).toHaveTextContent(`${t("reports.changeHandedBack")}2,500 ج.س`);
    expect(within(change as HTMLElement).getByRole("link")).toHaveAttribute("href", `${BEHIND}&change=1&currency=SDG`);
  });

  it("is narrowed to days and a department, and every number keeps them", async () => {
    const server = finance();
    const narrowed = `${REPORT}?from=2026-12-01&to=2026-12-04&department=2`;
    server.on("GET", narrowed, () =>
      json({ ...COLLECTION, since: "2026-12-01", until: "2026-12-04", department: 2 }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.type(within(section()).getByLabelText(t("reports.from")), "2026-12-01");
    await user.type(within(section()).getByLabelText(t("reports.to")), "2026-12-04");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "2");
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() =>
      expect(line).toHaveTextContent(
        `${t("reports.businessDays")}: ${formatDate("2026-12-01")} – ${formatDate("2026-12-04")} · ${t("reports.department")}: ${BA.name}`,
      ),
    );
    const [pounds] = rowsOf(t("reports.collection"));
    expect(within(pounds as HTMLElement).getByRole("link")).toHaveAttribute(
      "href",
      "/reports/collection/receipts?from=2026-12-01&to=2026-12-04&department=2&currency=SDG",
    );
  });

  it("says when nothing was collected", async () => {
    const server = finance();
    server.on("GET", REPORT, () =>
      json({ ...COLLECTION, totals: [], collectors: [], fees: [], credited: [], methods: [], change: [] }),
    );
    renderApp("/reports");
    const report = await screen.findByRole("region", { name: t("reports.collection") });
    expect(await within(report).findByText(t("reports.noCollection"))).toBeVisible();
    expect(within(report).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.collection") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not collect", async () => {
    const server = finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.collection") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const RECEIPT = {
  id: 41,
  number: 260041,
  business_date: DAY,
  posted_at: "2026-12-05T09:00:00Z",
  source: "direct",
  source_label: "مباشر",
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  program_name: "علوم الحاسوب",
  received_by_name: "المدير المالي",
  total: "350.00",
  credited: "10.00",
  currency: "USD",
};

describe("the receipts behind a number", () => {
  it("names the days and lists each receipt with its student, collector and amount", async () => {
    const server = finance();
    serveList(server, RECEIPTS, [RECEIPT, { ...RECEIPT, id: 42, number: 260042, source: "emergency", credited: "0.00" }], `from=${DAY}&to=${DAY}&currency=USD&credited=1`);
    renderApp(`${BEHIND}&credited=1&currency=USD`);

    const table = await screen.findByRole("table", { name: t("reports.collectedBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.collectedBehind") })).toBeVisible();
    // One day is named once, not as a range.
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.businessDays")}: ${formatDate(DAY)}`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 2`);
    const [row, paper] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "260041" })).toHaveAttribute("href", "/receipts/41");
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(row).toHaveTextContent("المدير المالي");
    expect(row).toHaveTextContent(`350 دولار${t("reports.credited")}: 10 دولار`);
    expect(row).not.toHaveTextContent(t("reports.paperReceipt"));
    expect(paper).toHaveTextContent(`${formatDate(DAY)} · ${t("reports.paperReceipt")}`);
    expect(paper).not.toHaveTextContent(t("reports.credited"));
  });

  it("says when no receipt matches", async () => {
    const server = finance();
    serveList(server, RECEIPTS, [], "from=2026-12-01&to=2026-12-04");
    renderApp("/reports/collection/receipts?from=2026-12-01&to=2026-12-04");
    expect(await screen.findByText(t("reports.noCollection"))).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${formatDate("2026-12-01")} – ${formatDate("2026-12-04")}`,
    );
  });
});
