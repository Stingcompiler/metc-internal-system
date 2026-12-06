import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES } from "../test/treasury";

const KEEPER = ["treasury.read", "treasury.keep"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

/** A million and a half in the ledger, of which a million may leave today. */
const FEES = {
  id: 1,
  bank_name: "بنك الخرطوم",
  account_name: "حساب الرسوم",
  account_no: "0011223344",
  currency: "SDG",
  is_active: true,
  balance: "1500000.00",
  available: "1000000.00",
  opening_date: "2026-11-30",
  opening_reference: "كشف 30 نوفمبر",
  opened_by: "سلمى عثمان",
  opened_at: "2026-12-04T08:00:00Z",
};
const RUNNING = {
  ...FEES,
  id: 2,
  account_name: "حساب التشغيل",
  account_no: "0055667788",
  balance: "0.00",
  available: "0.00",
};
const DOLLARS = {
  ...FEES,
  id: 3,
  account_name: "حساب الدولار",
  account_no: "99",
  currency: "USD",
  balance: "500.00",
  available: "500.00",
};
const RETIRED = { ...RUNNING, id: 4, account_name: "حساب قديم", is_active: false };

const MOVED = {
  id: 9,
  kind: "between",
  kind_label: "تحويل بين حسابين",
  session_id: null,
  business_date: dayAfter(0),
  from_account_id: 3,
  from_account: "بنك الخرطوم · حساب الدولار (USD)",
  bank_account_id: 2,
  bank_account: "بنك الخرطوم · حساب التشغيل (SDG)",
  currency: "USD",
  amount: "100.00",
  received_currency: "SDG",
  received_amount: "248000.00",
  rate: "2500.000000",
  fees: [
    {
      id: 1,
      bank_account_id: 3,
      bank_account: "بنك الخرطوم · حساب الدولار (USD)",
      currency: "USD",
      amount: "2.00",
      business_date: dayAfter(0),
    },
  ],
  reference: "تحويل 5521",
  bank_date: dayAfter(2),
  pending_reconciliation: true,
  note: "",
  created_by: "أمين الخزينة",
  created_at: "2026-12-04T10:00:00Z",
};

function banks(
  permissions = KEEPER,
  accounts: unknown[] = [FEES, RUNNING, DOLLARS, RETIRED],
  transfers: unknown[] = [],
) {
  const server = serverFor(permissions);
  server.on("GET", "/treasury/banks/", () => json(accounts));
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  serveList(server, "/treasury/transfers/", transfers);
  return server;
}

const choose = (name: string) => screen.getByRole("combobox", { name: new RegExp(`^${name}`) });
const money = (name: string) => screen.getByRole("textbox", { name: new RegExp(`^${name}`) });
const reference = () => screen.getByRole("textbox", { name: new RegExp(`^${t("bankTransfer.reference")}`) });
const bankDate = () => screen.getByLabelText(new RegExp(`^${t("bankTransfer.bankDate")}`));
const send = () => screen.getByRole("button", { name: t("bankTransfer.send") });
const posted = (server: FakeServer) => server.callsTo("POST", "/treasury/transfers/");
const options = (select: HTMLElement) =>
  within(select)
    .getAllByRole("option")
    .map((option) => option.textContent);

async function fill(
  user: ReturnType<typeof userEvent.setup>,
  { from = "1", to = "2", amount = "300000", slip = "تحويل 5521" } = {},
) {
  await user.selectOptions(await screen.findByRole("combobox", { name: t("bankTransfer.from") }), from);
  await user.selectOptions(choose(t("bankTransfer.to")), to);
  await user.type(money(t("bankTransfer.amount")), amount);
  await user.type(reference(), slip);
}

describe("the bank accounts page", () => {
  it("offers a transfer to the keeper and not to an accountant", async () => {
    banks();
    const user = userEvent.setup();
    const { unmount } = renderApp("/treasury/banks");

    await user.click(await screen.findByRole("link", { name: t("banks.transfer") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("bankTransfer.title") })).toBeVisible();
    unmount();

    banks(ACCOUNTANT);
    renderApp("/treasury/banks");
    expect(await screen.findByRole("heading", { level: 1, name: t("banks.title") })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("banks.transfer") })).toBeNull();
  });

  it("offers adding an account, not a transfer, to one who may add accounts but not keep the treasury", async () => {
    banks(["treasury.read", "banks.open"]);
    renderApp("/treasury/banks");

    expect(await screen.findByRole("link", { name: t("banks.addTitle") })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("banks.transfer") })).toBeNull();
  });

  it("shows what may leave an account today when the bank enters some of it later", async () => {
    banks();
    renderApp("/treasury/banks");

    const fees = await screen.findByRole("region", { name: "بنك الخرطوم · حساب الرسوم" });
    expect(within(fees).getByText(t("banks.available")).nextSibling).toHaveTextContent(
      "1,000,000 ج.س",
    );
    const dollars = screen.getByRole("region", { name: "بنك الخرطوم · حساب الدولار" });
    expect(within(dollars).queryByText(t("banks.available"))).toBeNull();
  });

  it("lists the transfers with both sides, the fee and what is pending", async () => {
    banks(ACCOUNTANT, [FEES, RUNNING, DOLLARS], [MOVED]);
    renderApp("/treasury/banks");

    const list = await screen.findByRole("list", { name: t("banks.transfers") });
    const row = await within(list).findByRole("listitem");
    expect(row).toHaveTextContent("تحويل بين حسابين · بنك الخرطوم · حساب الدولار (USD) ← بنك الخرطوم · حساب التشغيل (SDG)");
    expect(row).toHaveTextContent("تحويل 5521");
    expect(row).toHaveTextContent(`${t("banks.fee")} 2 دولار`);
    expect(row).toHaveTextContent(/100 دولار\s*← 248,000 ج.س/);
    expect(within(row).getByText(t("transfer.pending"))).toBeVisible();
  });

  it("names the box as the side a deposit left, and says when nothing moved yet", async () => {
    const deposit = {
      ...MOVED,
      kind: "deposit",
      kind_label: "إيداع في البنك",
      from_account_id: null,
      from_account: null,
      currency: "SDG",
      amount: "5000.00",
      received_amount: "5000.00",
      rate: null,
      fees: [],
      pending_reconciliation: false,
    };
    banks(KEEPER, [FEES, RUNNING], [deposit]);
    const { unmount } = renderApp("/treasury/banks");

    const row = await within(await screen.findByRole("list", { name: t("banks.transfers") })).findByRole("listitem");
    expect(row).toHaveTextContent(`إيداع في البنك · ${t("banks.fromBox")} ←`);
    expect(row).not.toHaveTextContent(/←\s*5,000/);
    expect(within(row).queryByText(t("transfer.pending"))).toBeNull();
    unmount();

    banks(KEEPER, [FEES, RUNNING], []);
    renderApp("/treasury/banks");
    expect(await screen.findByText(t("banks.noTransfers"))).toBeVisible();
  });
});

describe("a transfer between two accounts", () => {
  it("receives into an active account other than the one it leaves, and forgets one no longer allowed", async () => {
    banks();
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    const from = await screen.findByRole("combobox", { name: t("bankTransfer.from") });
    expect(options(from)).toEqual([
      "بنك الخرطوم · حساب الرسوم · ج.س",
      "بنك الخرطوم · حساب التشغيل · ج.س",
      "بنك الخرطوم · حساب الدولار · دولار",
      "بنك الخرطوم · حساب قديم · ج.س",
    ]);
    expect(options(choose(t("bankTransfer.to")))).toEqual([
      t("bankTransfer.chooseTo"),
      "بنك الخرطوم · حساب التشغيل · ج.س",
      "بنك الخرطوم · حساب الدولار · دولار",
    ]);
    expect(screen.getByRole("note", { name: t("bankTransfer.available") })).toHaveTextContent("1,000,000 ج.س");

    await user.selectOptions(choose(t("bankTransfer.to")), "2");
    await user.selectOptions(from, "2");

    expect(choose(t("bankTransfer.to"))).toHaveValue("");
    expect(options(choose(t("bankTransfer.to")))).toEqual([
      t("bankTransfer.chooseTo"),
      "بنك الخرطوم · حساب الرسوم · ج.س",
      "بنك الخرطوم · حساب الدولار · دولار",
    ]);
    expect(screen.getByRole("note", { name: t("bankTransfer.available") })).toHaveTextContent("0 ج.س");

    // Back to the first account, the cleared choice does not come back.
    await user.selectOptions(from, "1");
    expect(choose(t("bankTransfer.to"))).toHaveValue("");
  });

  it("sends a transfer in one currency with its amount as text and a key, then shows the accounts again", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () => {
      // What the accounts hold after it. The bank is slow to answer, so a page that arrived
      // before reading it again would show the old figures.
      const after = [{ ...FEES, balance: "1200000.00", available: "700000.00" }, RUNNING, DOLLARS, RETIRED];
      server.on("GET", "/treasury/banks/", () => new Promise((done) => setTimeout(() => done(json(after)), 200)));
      return json({ ...MOVED, fees: [] }, 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user, { slip: "  تحويل   5521 " });
    expect(screen.queryByRole("textbox", { name: new RegExp(`^${t("bankTransfer.received")}`) })).toBeNull();
    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(2));
    await user.click(send());

    expect(await screen.findByText(t("banks.transferred"))).toBeVisible();
    const [sent] = posted(server).map((call) => call.body);
    expect(sent).toMatchObject({
      from_account_id: 1,
      to_account_id: 2,
      amount: "300000.00",
      received_amount: null,
      reference: "تحويل   5521",
      bank_date: dayAfter(2),
      fee_amount: null,
      fee_side: "",
      note: "",
    });
    expect((sent as { attempt_key: string }).attempt_key).toMatch(/^[0-9a-f-]{36}$/);
    const fees = screen.getByRole("region", { name: "بنك الخرطوم · حساب الرسوم" });
    expect(within(fees).getByText(t("banks.available")).nextSibling).toHaveTextContent("700,000 ج.س");
  });

  it("asks across currencies for what arrived, in the receiving account's currency", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () => json(MOVED, 201));
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user, { from: "3", to: "2", amount: "100" });
    const received = money(t("bankTransfer.received"));
    expect(received.closest("div")).toHaveTextContent("ج.س");
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.receivedInvalid"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);

    await user.type(received, "248000");
    await user.click(send());

    expect(await screen.findByText(t("banks.transferred"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({
      from_account_id: 3,
      to_account_id: 2,
      amount: "100.00",
      received_amount: "248000.00",
    });
  });

  it("writes the bank's fee in the currency of the side that bore it", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () => json(MOVED, 201));
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user, { from: "3", to: "2", amount: "100" });
    await user.type(money(t("bankTransfer.received")), "248000");
    expect(screen.queryByRole("textbox", { name: new RegExp(`^${t("bankTransfer.feeAmount")}`) })).toBeNull();
    await user.selectOptions(choose(t("bankTransfer.feeSide")), "to");
    expect(money(t("bankTransfer.feeAmount")).closest("div")).toHaveTextContent("ج.س");
    await user.selectOptions(choose(t("bankTransfer.feeSide")), "from");
    expect(money(t("bankTransfer.feeAmount")).closest("div")).toHaveTextContent("دولار");
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.feeInvalid"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);

    await user.type(money(t("bankTransfer.feeAmount")), "2");
    await user.click(send());

    expect(await screen.findByText(t("banks.transferred"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({ fee_amount: "2.00", fee_side: "from" });
  });

  it("refuses more than the sending account holds today, its fee included when it bears it", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () => json(MOVED, 201));
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user, { amount: "1000000.01" });
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.amountOver"))).toBeVisible();

    await user.clear(money(t("bankTransfer.amount")));
    await user.type(money(t("bankTransfer.amount")), "1000000");
    await user.selectOptions(choose(t("bankTransfer.feeSide")), "from");
    await user.type(money(t("bankTransfer.feeAmount")), "0.01");
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.amountOver"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);

    // Borne by the receiving account, the fee does not leave the sending one.
    await user.selectOptions(choose(t("bankTransfer.feeSide")), "to");
    await user.click(send());

    expect(await screen.findByText(t("banks.transferred"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({
      amount: "1000000.00",
      fee_amount: "0.01",
      fee_side: "to",
    });
  });

  it("asks for what is missing before sending anything", async () => {
    const server = banks();
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await user.click(await screen.findByRole("button", { name: t("bankTransfer.send") }));

    expect(screen.getByText(t("bankTransfer.toRequired"))).toBeVisible();
    expect(screen.getByText(t("bankTransfer.amountInvalid"))).toBeVisible();
    expect(screen.getByText(t("bankTransfer.referenceRequired"))).toBeVisible();

    await user.type(money(t("bankTransfer.amount")), "0");
    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(15));
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.amountInvalid"))).toBeVisible();
    expect(screen.getByText(t("bankTransfer.bankDateInvalid"))).toBeVisible();

    await user.clear(bankDate());
    await user.type(bankDate(), dayAfter(-1));
    await user.click(send());
    expect(screen.getByText(t("bankTransfer.bankDateInvalid"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);
  });

  it("enters it on today unless another day is written, with its note", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () => json(MOVED, 201));
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user);
    expect(bankDate()).toHaveValue(dayAfter(0));
    await user.type(screen.getByRole("textbox", { name: t("bankTransfer.note") }), " للرواتب ");
    await user.click(send());

    expect(await screen.findByText(t("banks.transferred"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({ bank_date: dayAfter(0), note: "للرواتب" });
  });

  it("keeps the form with the server's refusal, and sends it again with the same key", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () =>
      apiError(409, "TRANSFER_REFERENCE_TAKEN", "الإشعار تحويل 5521 مسجّل من قبل في الحساب."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user);
    await user.click(send());
    expect(await screen.findByText(/مسجّل من قبل/)).toBeVisible();
    await user.click(send());

    const keys = posted(server).map((call) => (call.body as { attempt_key: string }).attempt_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(reference()).toHaveValue("تحويل 5521");
  });

  it("shows a field error from the server under its field", async () => {
    const server = banks();
    server.on("POST", "/treasury/transfers/", () =>
      apiError(400, "INVALID_INPUT", "تحقق من الحقول.", {
        received_amount: ["اكتب المبلغ نصاً."],
        fee_amount: ["العمولة نصاً."],
      }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/transfers/new");

    await fill(user, { from: "3", to: "2", amount: "100" });
    await user.type(money(t("bankTransfer.received")), "248000");
    await user.selectOptions(choose(t("bankTransfer.feeSide")), "from");
    await user.type(money(t("bankTransfer.feeAmount")), "2");
    await user.click(send());

    expect(await screen.findByText("اكتب المبلغ نصاً.")).toBeVisible();
    expect(screen.getByText("العمولة نصاً.")).toBeVisible();
    expect(screen.queryByText("تحقق من الحقول.")).toBeNull();
  });

  it("moves nothing without two accounts, one of them receiving", async () => {
    banks(KEEPER, [FEES]);
    const { unmount } = renderApp("/treasury/transfers/new");
    expect(await screen.findByText(t("bankTransfer.tooFew"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("bankTransfer.send") })).toBeNull();
    unmount();

    banks(KEEPER, [{ ...FEES, is_active: false }, RETIRED]);
    renderApp("/treasury/transfers/new");
    expect(await screen.findByText(t("bankTransfer.tooFew"))).toBeVisible();
  });

  it("keeps the form from an accountant", async () => {
    banks(ACCOUNTANT);
    renderApp("/treasury/transfers/new");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("bankTransfer.title"),
    );
  });
});
