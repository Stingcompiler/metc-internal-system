import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES } from "../test/treasury";

const FINANCE = ["treasury.read", "treasury.keep", "rates.set", "banks.open", "payments.collect"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

const FEES = {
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
const DOLLARS = {
  ...FEES,
  id: 2,
  account_name: "حساب الدولار",
  account_no: "99",
  currency: "USD",
  balance: "300.00",
  available: "300.00",
  opening_reference: "",
  is_active: false,
};

function banks(server: FakeServer, accounts: unknown[] = [FEES, DOLLARS], transfers: unknown[] = []) {
  server.on("GET", "/treasury/banks/", () => json(accounts));
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  server.on("GET", "/treasury/transfers/?limit=20&offset=0", () =>
    json({ count: transfers.length, next: null, previous: null, results: transfers }),
  );
}

const field = (name: string) => screen.getByRole("textbox", { name: new RegExp(`^${name}`) });

describe("the bank accounts", () => {
  it("shows each account with what the ledger says it holds, and adds nothing for an accountant", async () => {
    const server = serverFor(ACCOUNTANT);
    banks(server);
    renderApp("/treasury/banks");

    const fees = await screen.findByRole("region", { name: "بنك الخرطوم · حساب رسوم الطلاب" });
    expect(within(fees).getByText(t("banks.balance")).nextSibling).toHaveTextContent(
      "١٬٥٠٠٬٠٠٠ ج.س",
    );
    expect(fees).toHaveTextContent("0011223344");
    expect(fees).toHaveTextContent("كشف 30 نوفمبر");
    expect(within(fees).queryByText(t("banks.inactive"))).toBeNull();
    const dollars = screen.getByRole("region", { name: "بنك الخرطوم · حساب الدولار" });
    expect(dollars).toHaveTextContent("٣٠٠ دولار");
    expect(within(dollars).getByText(t("banks.inactive"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("banks.addTitle") })).toBeNull();
  });

  it("says when there is no account yet", async () => {
    const server = serverFor(ACCOUNTANT);
    banks(server, []);
    renderApp("/treasury/banks");

    expect(await screen.findByText(t("banks.none"))).toBeVisible();
  });

  it("is reached from the treasury page", async () => {
    const server = serverFor(ACCOUNTANT);
    banks(server);
    server.on("GET", "/treasury/sessions/?status=open&limit=1&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    server.on("GET", "/treasury/sessions/?limit=20&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury");

    await user.click(await screen.findByRole("link", { name: t("cash.banks") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("banks.title") })).toBeVisible();
  });

  it("does not open the form to an accountant", async () => {
    const server = serverFor(ACCOUNTANT);
    banks(server);
    renderApp("/treasury/banks/new");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("banks.addTitle"),
    );
  });
});

describe("adding a bank account", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>, balance = "١٬٥٠٠٬٠٠٠") {
    await user.type(await screen.findByRole("textbox", { name: t("banks.bankName") }), " بنك الخرطوم ");
    await user.type(field(t("banks.accountName")), "حساب رسوم الطلاب");
    await user.type(field(t("banks.number")), "0011223344");
    await user.type(field(t("banks.openingBalance")), balance);
  }

  it("sends the account with its balance as text and a key, then lists it", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    server.on("POST", "/treasury/banks/", () => {
      // The list is slow to answer, so a page that arrived before it would show the old one.
      server.on(
        "GET",
        "/treasury/banks/",
        () => new Promise((done) => setTimeout(() => done(json([FEES])), 200)),
      );
      return json(FEES, 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/banks");

    await user.click(await screen.findByRole("link", { name: t("banks.addTitle") }));
    await fill(user);
    await user.selectOptions(screen.getByRole("combobox", { name: t("banks.currency") }), "SDG");
    await user.type(field(t("banks.reference")), "كشف 30 نوفمبر");
    await user.click(screen.getByRole("button", { name: t("banks.add") }));

    expect(await screen.findByText(t("banks.added"))).toBeVisible();
    // The new account is in the list on arrival, before the list is read again.
    expect(screen.queryByText(t("banks.none"))).toBeNull();
    expect(screen.getByRole("region", { name: "بنك الخرطوم · حساب رسوم الطلاب" })).toBeVisible();
    const [sent] = server.callsTo("POST", "/treasury/banks/").map((call) => call.body);
    expect(sent).toMatchObject({
      bank_name: "بنك الخرطوم",
      account_name: "حساب رسوم الطلاب",
      account_no: "0011223344",
      currency: "SDG",
      opening_balance: "1500000.00",
      opening_reference: "كشف 30 نوفمبر",
    });
    expect((sent as { attempt_key: string }).attempt_key).toMatch(/^[0-9a-f-]{36}$/);
    expect((sent as { opening_date: string }).opening_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("shows the balance in the currency chosen", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    const user = userEvent.setup();
    renderApp("/treasury/banks/new");

    await screen.findByRole("option", { name: "دولار أمريكي" });
    await user.selectOptions(screen.getByRole("combobox", { name: t("banks.currency") }), "USD");
    expect(field(t("banks.openingBalance"))).toHaveAccessibleName(/دولار/);
  });

  it("asks for what is missing before sending anything", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    const user = userEvent.setup();
    renderApp("/treasury/banks/new");

    await fill(user);
    await user.clear(field(t("banks.accountName")));
    await user.click(screen.getByRole("button", { name: t("banks.add") }));

    expect(field(t("banks.accountName"))).toHaveAccessibleDescription(t("banks.required"));
    expect(field(t("banks.reference"))).toHaveAccessibleDescription(
      new RegExp(t("banks.referenceRequired")),
    );
    expect(server.callsTo("POST", "/treasury/banks/")).toHaveLength(0);
  });

  it("needs no document for an account opened empty, and refuses a balance that is not one", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    server.on("POST", "/treasury/banks/", () => json(FEES, 201));
    const user = userEvent.setup();
    renderApp("/treasury/banks/new");

    await fill(user, "abc");
    await user.click(screen.getByRole("button", { name: t("banks.add") }));
    expect(field(t("banks.openingBalance"))).toHaveAccessibleDescription(
      new RegExp(t("banks.balanceInvalid")),
    );
    expect(server.callsTo("POST", "/treasury/banks/")).toHaveLength(0);

    await user.clear(field(t("banks.openingBalance")));
    await user.type(field(t("banks.openingBalance")), "0");
    await user.click(screen.getByRole("button", { name: t("banks.add") }));
    expect(await screen.findByText(t("banks.added"))).toBeVisible();
    expect(server.callsTo("POST", "/treasury/banks/")[0]?.body).toMatchObject({
      currency: "SDG",
      opening_balance: "0.00",
      opening_reference: "",
    });
  });

  it("keeps the form with the server's refusal, and sends it again with the same key", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    server.on("POST", "/treasury/banks/", () =>
      apiError(409, "BANK_ACCOUNT_EXISTS", "الحساب 0011223344 في بنك الخرطوم مضاف من قبل."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks/new");

    await fill(user, "0");
    await user.click(screen.getByRole("button", { name: t("banks.add") }));
    expect(await screen.findByText(/مضاف من قبل/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: t("banks.add") }));

    const keys = server
      .callsTo("POST", "/treasury/banks/")
      .map((call) => (call.body as { attempt_key: string }).attempt_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(field(t("banks.bankName"))).toHaveValue(" بنك الخرطوم ");
  });

  it("shows a field error from the server under its field", async () => {
    const server = serverFor(FINANCE);
    banks(server, []);
    server.on("POST", "/treasury/banks/", () =>
      apiError(400, "INVALID_INPUT", "تحقق من الحقول.", { opening_date: ["تاريخ غير صالح."] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks/new");

    await fill(user, "0");
    await user.click(screen.getByRole("button", { name: t("banks.add") }));

    expect(await screen.findByText("تاريخ غير صالح.")).toBeVisible();
    expect(screen.queryByText("تحقق من الحقول.")).toBeNull();
  });
});
