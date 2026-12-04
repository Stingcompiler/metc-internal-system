import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const REGISTRAR = ["students.read", "students.write"];

const FEES = {
  id: 1,
  bank_name: "بنك الخرطوم",
  account_name: "حساب رسوم الطلاب",
  account_no: "0011223344",
  currency: "SDG",
  is_active: true,
  balance: "1838500.00",
  available: "1238500.00",
  opening_date: "2026-11-30",
  opening_reference: "كشف 30 نوفمبر",
  opened_by: "سلمى عثمان",
  opened_at: "2026-12-04T08:00:00Z",
};

function line(id: number, changes: Record<string, unknown>) {
  return {
    id,
    business_date: "2026-12-04",
    document_type: "treasury.transfer",
    document_id: id,
    number: null,
    reference: "",
    counterpart_id: null,
    counterpart: "",
    direction: "in",
    amount: "0.00",
    balance: "0.00",
    pending_reconciliation: false,
    ...changes,
  };
}

const LINES = [
  line(1, {
    business_date: "2026-11-30",
    document_type: "treasury.bankaccount",
    reference: "كشف 30 نوفمبر",
    amount: "1500000.00",
    balance: "1500000.00",
  }),
  line(2, {
    document_type: "payments.receipt",
    number: 2417,
    reference: "FT-TRIAL0001",
    amount: "40000.00",
    balance: "1540000.00",
  }),
  line(3, {
    reference: "تحويل 5521",
    counterpart_id: 7,
    counterpart: "بنك الخرطوم · حساب التشغيل (SDG)",
    direction: "out",
    amount: "300000.00",
    balance: "1240000.00",
  }),
  line(4, {
    document_type: "treasury.bankfee",
    reference: "تحويل 5521",
    direction: "out",
    amount: "1500.00",
    balance: "1238500.00",
  }),
  line(5, {
    business_date: "2026-12-05",
    reference: "إشعار 7731",
    amount: "600000.00",
    balance: "1838500.00",
    pending_reconciliation: true,
  }),
  line(6, {
    business_date: "2026-12-05",
    reference: "تحويل 990",
    counterpart_id: 8,
    counterpart: "بنك فيصل · حساب الدولار (USD)",
    amount: "1.00",
    balance: "1838501.00",
  }),
];

function statement(start: string, end: string, lines: unknown[] = LINES) {
  return {
    account: FEES,
    start,
    end,
    opening: "0.00",
    closing: "1838501.00",
    total_in: "2140001.00",
    total_out: "301500.00",
    lines,
  };
}

const today = dayAfter(0);
const firstOfMonth = `${today.slice(0, 8)}01`;
const asked = (start: string, end: string, account = 1) =>
  `/treasury/banks/${account}/statement/?start=${start}&end=${end}`;

function serve(server: FakeServer, start = firstOfMonth, end = today, lines: unknown[] = LINES) {
  server.on("GET", asked(start, end), () => json(statement(start, end, lines)));
}

const rows = () => within(screen.getByRole("list", { name: t("bankStatement.lines") })).getAllByRole("listitem");

describe("the statement of a bank account", () => {
  it("reads this month by default, with the balance at each end and what moved", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    renderApp("/treasury/banks/1/statement");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: `${t("bankStatement.title")} · بنك الخرطوم · حساب رسوم الطلاب`,
      }),
    ).toBeVisible();
    expect(server.callsTo("GET", asked(firstOfMonth, today))).toHaveLength(1);
    expect(screen.getByLabelText(t("bankStatement.start"))).toHaveValue(firstOfMonth);
    expect(screen.getByLabelText(t("bankStatement.end"))).toHaveValue(today);
    const figures = screen.getByRole("region", { name: /^من/ });
    expect(within(figures).getByText(t("bankStatement.openingBalance")).nextSibling).toHaveTextContent(
      /^٠ ج\.س$/,
    );
    expect(within(figures).getByText(t("bankStatement.closingBalance")).nextSibling).toHaveTextContent(
      /^١٬٨٣٨٬٥٠١ ج\.س$/,
    );
    expect(within(figures).getByText(t("bankStatement.totalIn")).nextSibling).toHaveTextContent(
      /^٢٬١٤٠٬٠٠١ ج\.س$/,
    );
    expect(within(figures).getByText(t("bankStatement.totalOut")).nextSibling).toHaveTextContent(
      /^٣٠١٬٥٠٠ ج\.س$/,
    );
  });

  it("names each row as the bank's statement beside it would, with its reference and balance after", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });

    const found = rows();
    expect(found).toHaveLength(6);
    const [opening, receipt, sent, fee, deposit, received] = found as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ];
    expect(opening).toHaveTextContent(t("bankStatement.opening"));
    expect(opening).toHaveTextContent("٣٠ نوفمبر ٢٠٢٦");
    expect(opening).toHaveTextContent(`${t("bankStatement.reference")} كشف 30 نوفمبر`);
    expect(receipt).toHaveTextContent(`${t("receipt.title")} 2417`);
    expect(receipt).toHaveTextContent("FT-TRIAL0001");
    expect(sent).toHaveTextContent(`${t("bankStatement.sentTo")} بنك الخرطوم · حساب التشغيل (SDG)`);
    expect(fee).toHaveTextContent(t("bankStatement.fee"));
    expect(fee).toHaveTextContent("تحويل 5521");
    expect(deposit).toHaveTextContent(t("bankStatement.fromBox"));
    expect(received).toHaveTextContent(
      `${t("bankStatement.receivedFrom")} بنك فيصل · حساب الدولار (USD)`,
    );
    // What came in and what went out, each with the balance after it.
    expect(within(receipt).getByLabelText(t("bankStatement.in"))).toHaveTextContent(/^\+٤٠٬٠٠٠ ج\.س$/);
    expect(within(sent).getByLabelText(t("bankStatement.out"))).toHaveTextContent(/^−٣٠٠٬٠٠٠ ج\.س$/);
    expect(sent).toHaveTextContent(`${t("bankStatement.after")} ١٬٢٤٠٬٠٠٠ ج.س`);
    expect(fee).toHaveTextContent(`${t("bankStatement.after")} ١٬٢٣٨٬٥٠٠ ج.س`);
  });

  it("marks what the bank enters later as pending reconciliation, and only that", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });

    const pending = rows().map((row) => within(row).queryByText(t("transfer.pending")) !== null);
    expect(pending).toEqual([false, false, false, false, true, false]);
  });

  it("leaves out a reference the row does not have", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server, firstOfMonth, today, [line(9, { reference: "", amount: "5.00", balance: "5.00" })]);
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });

    expect(rows()[0]).not.toHaveTextContent(t("bankStatement.reference"));
  });

  it("says when nothing moved in the period", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server, firstOfMonth, today, []);
    renderApp("/treasury/banks/1/statement");

    expect(await screen.findByText(t("bankStatement.none"))).toBeVisible();
    expect(screen.queryByRole("list", { name: t("bankStatement.lines") })).toBeNull();
  });

  it("reads the period the clerk asks for", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    serve(server, "2026-11-01", "2026-11-30", [LINES[0]]);
    const user = userEvent.setup();
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });

    const start = screen.getByLabelText(t("bankStatement.start"));
    const end = screen.getByLabelText(t("bankStatement.end"));
    await user.clear(start);
    await user.type(start, "2026-11-01");
    await user.clear(end);
    await user.type(end, "2026-11-30");
    await user.click(screen.getByRole("button", { name: t("bankStatement.show") }));

    expect(await screen.findByRole("heading", { level: 2, name: /١ نوفمبر ٢٠٢٦/ })).toHaveTextContent(
      `${t("bankStatement.from")} ١ نوفمبر ٢٠٢٦ ${t("bankStatement.to")} ٣٠ نوفمبر ٢٠٢٦`,
    );
    expect(server.callsTo("GET", asked("2026-11-01", "2026-11-30"))).toHaveLength(1);
    expect(rows()).toHaveLength(1);
  });

  it("refuses a period that ends before it starts without asking the server", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    const user = userEvent.setup();
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });
    const before = server.calls.length;

    const start = screen.getByLabelText(t("bankStatement.start"));
    await user.clear(start);
    await user.type(start, dayAfter(1));
    await user.click(screen.getByRole("button", { name: t("bankStatement.show") }));

    expect(await screen.findByText(t("bankStatement.periodInvalid"))).toBeVisible();
    expect(server.calls).toHaveLength(before);
  });

  it("shows what the server says of a period it refuses", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    server.on("GET", asked("2024-01-01", today), () =>
      apiError(400, "STATEMENT_PERIOD_TOO_LONG", "الكشف لا يزيد على 366 يوماً. اطلبه على فترات."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks/1/statement");
    await screen.findByRole("list", { name: t("bankStatement.lines") });

    const start = screen.getByLabelText(t("bankStatement.start"));
    await user.clear(start);
    await user.type(start, "2024-01-01");
    await user.click(screen.getByRole("button", { name: t("bankStatement.show") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("الكشف لا يزيد على 366 يوماً");
  });

  it("is reached from the account on the banks page", async () => {
    const server = serverFor(ACCOUNTANT);
    const other = { ...FEES, id: 4, account_name: "حساب التشغيل", account_no: "0055667788" };
    server.on("GET", "/treasury/banks/", () => json([FEES, other]));
    server.on("GET", "/treasury/transfers/?limit=20&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    server.on("GET", asked(firstOfMonth, today, 4), () =>
      json({ ...statement(firstOfMonth, today), account: other }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks");

    const account = await screen.findByRole("region", { name: "بنك الخرطوم · حساب التشغيل" });
    await user.click(within(account).getByRole("link", { name: t("banks.statement") }));

    expect(
      await screen.findByRole("heading", { level: 1, name: /حساب التشغيل$/ }),
    ).toBeVisible();
    expect(server.callsTo("GET", asked(firstOfMonth, today, 4))).toHaveLength(1);
  });

  it("is not opened to whoever does not read the cash box", async () => {
    const server = serverFor(REGISTRAR);
    serve(server);
    renderApp("/treasury/banks/1/statement");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("bankStatement.title"),
    );
    expect(server.callsTo("GET", asked(firstOfMonth, today))).toHaveLength(0);
  });
});
