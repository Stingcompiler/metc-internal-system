import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { page, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES, MOVEMENT, OPEN_SESSION } from "../test/treasury";

const KEEPER = ["treasury.read", "treasury.keep"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

/** Today's box, holding 351,500 pounds and twenty dollars. */
const TODAY = { ...OPEN_SESSION, business_date: dayAfter(0) };

const POUNDS = {
  id: 1,
  bank_name: "بنك الخرطوم",
  account_name: "حساب رسوم الطلاب",
  account_no: "0011223344",
  currency: "SDG",
  is_active: true,
  balance: "1500000.00",
  available: "1500000.00",
  opening_date: "2026-11-30",
  opening_reference: "كشف 30 نوفمبر",
  opened_by: "سلمى عثمان",
  opened_at: "2026-12-04T08:00:00Z",
};
const DOLLARS = { ...POUNDS, id: 2, account_name: "حساب الدولار", currency: "USD" };
const RETIRED = { ...POUNDS, id: 3, account_name: "حساب قديم", is_active: false };

const DEPOSITED = {
  id: 5,
  kind: "deposit",
  kind_label: "إيداع في البنك",
  session_id: 8,
  business_date: dayAfter(0),
  bank_account_id: 1,
  bank_account: "بنك الخرطوم · حساب رسوم الطلاب (SDG)",
  currency: "SDG",
  amount: "300000.00",
  reference: "إشعار 7731",
  bank_date: dayAfter(1),
  pending_reconciliation: true,
  note: "",
  created_by: "أمين الخزينة",
  created_at: "2026-12-04T10:00:00Z",
};

function box(permissions = KEEPER, open: unknown = TODAY, accounts: unknown[] = [POUNDS, DOLLARS, RETIRED]) {
  const server = serverFor(permissions);
  server.on("GET", "/treasury/sessions/?status=open&limit=1&offset=0", () =>
    json(page(open ? [open] : [])),
  );
  server.on("GET", "/treasury/banks/", () => json(accounts));
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  server.on("GET", "/treasury/sessions/8/", () => json(TODAY));
  serveList(server, "/treasury/sessions/", open ? [open] : []);
  return server;
}

function afterwards(server: FakeServer, transfers: unknown[], movements: unknown[] = []) {
  serveList(server, "/treasury/transfers/", transfers, "session=8");
  serveList(server, "/treasury/movements/", movements, "session=8");
}

const amount = () => screen.getByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) });
const reference = () => screen.getByRole("textbox", { name: t("deposit.reference") });
const bankDate = () => screen.getByLabelText(t("deposit.bankDate"));
const send = () => screen.getByRole("button", { name: t("deposit.send") });
const posted = (server: FakeServer) => server.callsTo("POST", "/treasury/deposits/");

describe("depositing cash in the bank", () => {
  it("is offered to the keeper from the box, and not to an accountant", async () => {
    const keeper = box();
    afterwards(keeper, []);
    const user = userEvent.setup();
    const { unmount } = renderApp("/treasury");

    await user.click(await screen.findByRole("link", { name: t("cash.deposit") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("deposit.title") })).toBeVisible();
    unmount();

    const reader = box(ACCOUNTANT);
    afterwards(reader, []);
    renderApp("/treasury/sessions/8");
    expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("cash.deposit") })).toBeNull();
  });

  it("lists the active accounts and shows what the box holds in the one chosen", async () => {
    box();
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    const account = await screen.findByRole("combobox", { name: t("deposit.account") });
    const options = within(account).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual([
      "بنك الخرطوم · حساب رسوم الطلاب · ج.س",
      "بنك الخرطوم · حساب الدولار · دولار",
    ]);
    expect(screen.getByRole("note", { name: t("deposit.available") })).toHaveTextContent(
      "351,500 ج.س",
    );

    await user.selectOptions(account, "2");
    expect(screen.getByRole("note", { name: t("deposit.available") })).toHaveTextContent("20 دولار");
    expect(amount()).toHaveAccessibleName(/دولار/);
  });

  it("sends the deposit with its amount as text and a key, then shows it in the day's box", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () => json(DEPOSITED, 201));
    afterwards(server, [DEPOSITED], [
      { ...MOVEMENT, id: 51, document_type: "treasury.transfer", document_id: 5, direction: "out", direction_label: "خارج", amount: "300000.00" },
    ]);
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "٣٠٠٬٠٠٠");
    await user.type(reference(), "  إشعار 7731 ");
    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(1));
    await user.click(send());

    expect(await screen.findByText(t("cash.deposited"))).toBeVisible();
    const [sent] = posted(server).map((call) => call.body);
    expect(sent).toMatchObject({
      bank_account_id: 1,
      currency: "SDG",
      amount: "300000.00",
      reference: "إشعار 7731",
      bank_date: dayAfter(1),
      note: "",
    });
    expect((sent as { attempt_key: string }).attempt_key).toMatch(/^[0-9a-f-]{36}$/);
    const deposits = await screen.findByRole("list", { name: t("cash.deposits") });
    const row = within(deposits).getByRole("listitem");
    expect(row).toHaveTextContent("إشعار 7731");
    expect(row).toHaveTextContent("300,000 ج.س");
    expect(within(row).getByText(t("transfer.pending"))).toBeVisible();
    const ledger = screen.getByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(
      `${t("ledger.transfer")} · خارج`,
    );
  });

  it("enters it on today unless another day is written", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () =>
      json({ ...DEPOSITED, bank_date: dayAfter(0), pending_reconciliation: false }, 201),
    );
    afterwards(server, [{ ...DEPOSITED, bank_date: dayAfter(0), pending_reconciliation: false }]);
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "100");
    await user.type(reference(), "إشعار 1");
    await user.click(send());

    const deposits = await screen.findByRole("list", { name: t("cash.deposits") });
    expect(posted(server)[0]?.body).toMatchObject({ bank_date: dayAfter(0) });
    expect(within(deposits).queryByText(t("transfer.pending"))).toBeNull();
  });

  it("asks for what is missing or too much before sending anything", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) });
    await user.click(send());
    expect(amount()).toHaveAccessibleDescription(t("deposit.amountInvalid"));
    expect(reference()).toHaveAccessibleDescription(new RegExp(t("deposit.referenceRequired")));

    await user.type(amount(), "351500.01");
    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(15));
    await user.click(send());
    expect(amount()).toHaveAccessibleDescription(t("deposit.amountOver"));
    expect(bankDate()).toHaveAccessibleDescription(new RegExp(t("deposit.bankDateInvalid")));

    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(-1));
    await user.click(send());
    expect(bankDate()).toHaveAccessibleDescription(new RegExp(t("deposit.bankDateInvalid")));
    expect(posted(server)).toHaveLength(0);
  });

  it("refuses a zero amount", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "0");
    await user.type(reference(), "إشعار 1");
    await user.click(send());

    expect(amount()).toHaveAccessibleDescription(t("deposit.amountInvalid"));
    expect(posted(server)).toHaveLength(0);
  });

  it("sends dollars into the dollar account", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () =>
      json({ ...DEPOSITED, bank_account_id: 2, currency: "USD", amount: "20.00" }, 201),
    );
    afterwards(server, []);
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.selectOptions(await screen.findByRole("combobox", { name: t("deposit.account") }), "2");
    await user.type(amount(), "20");
    await user.type(reference(), "إشعار 9");
    await user.click(send());

    expect(await screen.findByText(t("cash.deposited"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({
      bank_account_id: 2,
      currency: "USD",
      amount: "20.00",
    });
  });

  it("arrives at the day's box showing what it holds after the deposit, not before", async () => {
    const server = box();
    afterwards(server, []);
    server.on("POST", "/treasury/deposits/", () => {
      // The box is slow to answer, so a page that arrived before it would show the old figures.
      const after = {
        ...TODAY,
        figures: TODAY.figures.map((row) =>
          row.currency === "SDG" ? { ...row, cash_out: "300000.00", expected: "51500.00" } : row,
        ),
      };
      server.on(
        "GET",
        "/treasury/sessions/8/",
        () => new Promise((done) => setTimeout(() => done(json(after)), 200)),
      );
      return json(DEPOSITED, 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/sessions/8");

    const before = await screen.findByRole("region", { name: "ج.س" });
    expect(before).toHaveTextContent("351,500 ج.س");
    await user.click(screen.getByRole("link", { name: t("cash.deposit") }));
    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "300000");
    await user.type(reference(), "إشعار 7731");
    await user.click(send());

    expect(await screen.findByText(t("cash.deposited"))).toBeVisible();
    // Read after the label, so the old 351,500 does not pass for 51,500.
    expect(screen.getByRole("region", { name: "ج.س" })).toHaveTextContent(
      new RegExp(`${t("cash.expectedNow")}51,500 ج.س`),
    );
  });

  it("takes all the box holds in a currency", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () => json(DEPOSITED, 201));
    afterwards(server, [DEPOSITED]);
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "351500");
    await user.type(reference(), "إشعار 7731");
    await user.click(send());

    expect(await screen.findByText(t("cash.deposited"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({ amount: "351500.00" });
  });

  it("keeps the form with the server's refusal, and sends it again with the same key", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () =>
      apiError(409, "DEPOSIT_REFERENCE_TAKEN", "الإشعار إشعار 7731 مسجّل من قبل في الحساب."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "100");
    await user.type(reference(), "إشعار 7731");
    await user.click(send());
    expect(await screen.findByText(/مسجّل من قبل/)).toBeVisible();
    await user.click(send());

    const keys = posted(server).map((call) => (call.body as { attempt_key: string }).attempt_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(reference()).toHaveValue("إشعار 7731");
  });

  it("shows a field error from the server under its field", async () => {
    const server = box();
    server.on("POST", "/treasury/deposits/", () =>
      apiError(400, "INVALID_INPUT", "تحقق من الحقول.", { reference: ["المرجع أطول من المسموح."] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/deposits/new");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("deposit.amount")}`) }), "100");
    await user.type(reference(), "إشعار 7731");
    await user.click(send());

    expect(await screen.findByText("المرجع أطول من المسموح.")).toBeVisible();
    expect(screen.queryByText("تحقق من الحقول.")).toBeNull();
  });

  it("deposits from a box opened the day before and still open", async () => {
    box(KEEPER, { ...TODAY, business_date: dayAfter(-1) });
    renderApp("/treasury/deposits/new");

    expect(await screen.findByRole("button", { name: t("deposit.send") })).toBeVisible();
    expect(screen.queryByText(t("deposit.noSession"))).toBeNull();
  });

  it("deposits nothing while no box is open, or into no account", async () => {
    box(KEEPER, null);
    const { unmount } = renderApp("/treasury/deposits/new");
    const word = await screen.findByText(t("deposit.noSession"));
    // It says where the box is opened (review F-074): the page had «back» and nothing else.
    expect(within(word).getByRole("link", { name: t("cash.title") })).toHaveAttribute("href", "/treasury");
    expect(screen.queryByRole("button", { name: t("deposit.send") })).toBeNull();
    unmount();

    box(KEEPER, TODAY, [RETIRED]);
    renderApp("/treasury/deposits/new");
    expect(await screen.findByText(t("deposit.noAccount"))).toBeVisible();
  });

  it("keeps the form from an accountant", async () => {
    box(ACCOUNTANT);
    renderApp("/treasury/deposits/new");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("deposit.title"),
    );
  });
});

describe("the day's box", () => {
  it("names a paper receipt's row as a paper receipt", async () => {
    const server = box();
    afterwards(server, [], [
      { ...MOVEMENT, id: 71, document_type: "payments.emergencyreceipt", document_id: 3 },
    ]);
    renderApp("/treasury/sessions/8");

    const ledger = await screen.findByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(
      `${t("ledger.paperReceipt")} · داخل · موظف الحسابات التجريبي`,
    );
  });

  it("names each ledger row by its document", async () => {
    const server = box();
    afterwards(server, [], [MOVEMENT]);
    renderApp("/treasury/sessions/8");

    const ledger = await screen.findByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(
      `${t("ledger.receipt")} · داخل · موظف الحسابات التجريبي`,
    );
    expect(screen.queryByRole("list", { name: t("cash.deposits") })).toBeNull();
  });
});
