import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const OPERATOR = ["treasury.read", "treasury.keep"];
const REPORT = "/reports/transfers/";
const LIST = "/reports/transfers/list/";
const EXTRACTED = "2026-12-06T10:30:00Z";

const RUNNING = { id: 4, bank_name: "بنك الخرطوم", account_name: "حساب التشغيل", currency: "SDG" };
const FEES = { id: 3, bank_name: "بنك الخرطوم", account_name: "حساب الرسوم", currency: "SDG" };
const DOLLARS = { id: 5, bank_name: "بنك الادخار", account_name: "حساب الدولار", currency: "USD" };

const TRANSFERS = {
  extracted_at: EXTRACTED,
  since: "2026-12-01",
  until: "2026-12-06",
  moved: [
    { kind: "deposit", kind_label: "إيداع من الخزينة في البنك", currency: "SDG", count: 1, amount: "100000.00", unreconciled: 1 },
    { kind: "between", kind_label: "تحويل بين حسابين", currency: "SDG", count: 2, amount: "230000.00", unreconciled: 1 },
    { kind: "deposit", kind_label: "إيداع من الخزينة في البنك", currency: "USD", count: 1, amount: "40.00", unreconciled: 0 },
  ],
  accounts: [
    {
      account: RUNNING,
      is_active: true,
      balance: "180000.00",
      reconciled_through: "2026-12-03",
      bank_balance: "199000.00",
      ledger_balance: "200000.00",
      difference: "-1000.00",
      explanation: "عمولة لم تُسجَّل",
      unreconciled_rows: 2,
    },
    {
      account: DOLLARS,
      is_active: false,
      balance: "40.00",
      reconciled_through: null,
      bank_balance: null,
      ledger_balance: null,
      difference: null,
      explanation: "",
      unreconciled_rows: 1,
    },
  ],
};

function treasury(permissions = OPERATOR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", REPORT, () => json(TRANSFERS));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.transfers") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.movedMoney") });
  return section();
}

describe("reconciliation and transfers", () => {
  it("counts the money moved by kind in each currency, and what the bank has not matched opens its documents", async () => {
    treasury();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.businessDays")}: ${formatDate("2026-12-01")} – ${formatDate("2026-12-06")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const moved = within(report).getByRole("table", { name: t("reports.movedMoney") });
    expect(within(moved).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.movedKind"),
      t("reports.movedCount"),
      t("reports.amount"),
      t("reports.unreconciledCount"),
    ]);
    const [deposit, between, dollars] = within(moved).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(between as HTMLElement).getByRole("rowheader")).toHaveTextContent(/^تحويل بين حسابين · ج\.س$/);
    expect(within(between as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "2",
      "230,000 ج.س",
      "1",
    ]);
    expect(
      within(between as HTMLElement).getByRole("link", {
        name: `تحويل بين حسابين · ج.س · ${t("reports.movedCount")}: 2`,
      }),
    ).toHaveAttribute("href", "/reports/transfers/list?from=2026-12-01&to=2026-12-06&kind=between&currency=SDG");
    expect(
      within(deposit as HTMLElement).getByRole("link", {
        name: `إيداع من الخزينة في البنك · ج.س · ${t("reports.unreconciledCount")}: 1`,
      }),
    ).toHaveAttribute(
      "href",
      "/reports/transfers/list?from=2026-12-01&to=2026-12-06&kind=deposit&currency=SDG&unreconciled=1",
    );
    // Nothing to open where nothing waits.
    expect(within(dollars as HTMLElement).getAllByRole("link")).toHaveLength(1);
  });

  it("shows each bank account with its balance today and its last match with the bank", async () => {
    treasury();
    renderApp("/reports");
    const report = await shown();

    const accounts = within(report).getByRole("table", { name: t("reports.bankAccounts") });
    expect(within(accounts).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.bankAccount"),
      t("reports.balanceToday"),
      t("reports.reconciledThrough"),
      t("reports.reconciliationDifference"),
      t("reports.rowsAfter"),
    ]);
    const [running, dollars] = within(accounts).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(running as HTMLElement).getByRole("link", { name: "بنك الخرطوم · حساب التشغيل" })).toHaveAttribute(
      "href",
      "/treasury/banks/4/statement",
    );
    expect(within(running as HTMLElement).getByRole("link", { name: formatDate("2026-12-03") })).toHaveAttribute(
      "href",
      "/treasury/banks/4/reconciliations",
    );
    expect(within(running as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "180,000 ج.س",
      formatDate("2026-12-03"),
      `-1,000 ج.س${t("reports.bankAndLedger")}: 199,000 ج.س / 200,000 ج.سعمولة لم تُسجَّل`,
      "2",
    ]);
    expect(within(dollars as HTMLElement).getByRole("rowheader")).toHaveTextContent(
      `بنك الادخار · حساب الدولاردولار · ${t("banks.inactive")}`,
    );
    expect(within(dollars as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "40 دولار",
      t("reports.neverReconciled"),
      "",
      "1",
    ]);
  });

  it("is read for the days chosen, and its numbers open with them", async () => {
    const server = treasury();
    const narrowed = `${REPORT}?from=2026-11-01&to=2026-11-30`;
    server.on("GET", narrowed, () => json({ ...TRANSFERS, since: "2026-11-01", until: "2026-11-30" }));
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.type(within(section()).getByLabelText(t("reports.from")), "2026-11-01");
    await user.type(within(section()).getByLabelText(t("reports.to")), "2026-11-30");
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    await waitFor(() =>
      expect(
        within(section()).getByRole("link", {
          name: `تحويل بين حسابين · ج.س · ${t("reports.movedCount")}: 2`,
        }),
      ).toHaveAttribute("href", "/reports/transfers/list?from=2026-11-01&to=2026-11-30&kind=between&currency=SDG"),
    );
  });

  it("says when nothing moved and there is no account", async () => {
    const server = treasury();
    server.on("GET", REPORT, () => json({ ...TRANSFERS, moved: [], accounts: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.transfers") })).findByText(t("reports.noMoved")),
    ).toBeVisible();
    expect(within(section()).getByText(t("reports.noBankAccounts"))).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = treasury();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.transfers") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read the box", async () => {
    const server = serverFor(["certificates.decide"]);
    server.on("GET", "/reports/certificates/", () =>
      json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }),
    );
    server.on("GET", "/reports/certificate-decisions/", () =>
      json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
    );
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.transfers") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const DEPOSIT = {
  kind: "deposit",
  kind_label: "إيداع من الخزينة في البنك",
  id: 31,
  business_date: "2026-12-06",
  bank_date: "2026-12-06",
  session: 23,
  from_account: null,
  to_account: FEES,
  currency: "SDG",
  amount: "100000.00",
  received_amount: null,
  received_currency: null,
  reference: "إيداع 1",
  approval_reference: "",
  reconciled: false,
};

const ACROSS = {
  ...DEPOSIT,
  kind: "between",
  kind_label: "تحويل بين حسابين",
  id: 32,
  business_date: "2026-12-02",
  bank_date: "2026-12-04",
  session: null,
  from_account: FEES,
  to_account: DOLLARS,
  amount: "250000.00",
  received_amount: "100.00",
  received_currency: "USD",
  reference: "تحويل 7",
  reconciled: true,
};

const DRAWN = {
  ...DEPOSIT,
  kind: "withdrawal",
  kind_label: "سحب من البنك إلى الخزينة",
  id: 9,
  bank_date: null,
  from_account: RUNNING,
  to_account: null,
  amount: "50000.00",
  reference: "شيك 4",
  approval_reference: "ع/2026/41",
};

const BETWEEN = {
  ...ACROSS,
  id: 33,
  to_account: RUNNING,
  amount: "30000.00",
  received_amount: "30000.00",
  received_currency: "SDG",
  reference: "تحويل 3",
  reconciled: false,
};

describe("the documents behind a transfers number", () => {
  it("names what it was opened by and lists each document with its two sides", async () => {
    const server = treasury();
    const filters = "from=2026-12-01&to=2026-12-06&kind=deposit&currency=SDG&unreconciled=1";
    serveList(server, LIST, [DEPOSIT], filters);
    renderApp(`/reports/transfers/list?${filters}`);

    const table = await screen.findByRole("table", { name: t("reports.transfersBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.transfersBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.businessDays")}: ${formatDate("2026-12-01")} – ${formatDate("2026-12-06")} · ${t("reports.movedKind")}: إيداع من الخزينة في البنك · ${t("reports.currency")}: ج.س · ${t("reports.unreconciledOnly")}`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 1`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.document"),
      t("reports.day"),
      t("reports.movedFrom"),
      t("reports.movedTo"),
      t("reports.amount"),
      t("banks.reconcile"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(/^إيداع من الخزينة في البنكإيداع 1$/);
    expect(within(row as HTMLElement).getByRole("link", { name: t("banks.fromBox") })).toHaveAttribute(
      "href",
      "/treasury/sessions/23",
    );
    expect(within(row as HTMLElement).getByRole("link", { name: "بنك الخرطوم · حساب الرسوم" })).toHaveAttribute(
      "href",
      "/treasury/banks/3/statement",
    );
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      formatDate("2026-12-06"),
      t("banks.fromBox"),
      "بنك الخرطوم · حساب الرسوم",
      "100,000 ج.س",
      t("transfer.pending"),
    ]);
  });

  it("keeps the bank's day, what arrived in another currency, and the withdrawal's approval", async () => {
    const server = treasury();
    serveList(server, LIST, [ACROSS, DRAWN, BETWEEN]);
    renderApp("/reports/transfers/list");

    const table = await screen.findByRole("table", { name: t("reports.transfersBehind") });
    expect(screen.queryByLabelText(t("reports.filters"))).toBeNull();
    const [across, drawn, between] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(across as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      `${formatDate("2026-12-02")}${t("reports.bankDate")}: ${formatDate("2026-12-04")}`,
      "بنك الخرطوم · حساب الرسوم",
      "بنك الادخار · حساب الدولار",
      `250,000 ج.س${t("reports.received")}: 100 دولار`,
      t("reports.matched"),
    ]);
    expect(within(drawn as HTMLElement).getByRole("rowheader")).toHaveTextContent(
      `سحب من البنك إلى الخزينةشيك 4 · ${t("reports.approvalRef")}: ع/2026/41`,
    );
    expect(within(drawn as HTMLElement).getByRole("link", { name: t("banks.fromBox") })).toHaveAttribute(
      "href",
      "/treasury/sessions/23",
    );
    expect(within(drawn as HTMLElement).getAllByRole("cell")[0]).toHaveTextContent(
      new RegExp(`^${formatDate("2026-12-06")}$`),
    );
    // In one currency what arrived is what left.
    expect(within(between as HTMLElement).getAllByRole("cell")[3]).toHaveTextContent(/^30,000 ج\.س$/);
  });

  it("says when nothing is behind it", async () => {
    const server = treasury();
    serveList(server, LIST, [], "kind=fee");
    renderApp("/reports/transfers/list?kind=fee");
    expect(await screen.findByText(t("reports.noTransfersRows"))).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
