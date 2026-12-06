import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { collectionScope, keepPending, readPending } from "../api/attempts";
import { t } from "../i18n";
import { page, renderApp, serveList, serverFor } from "../test/app";
import { CANCELLED, PERMIT, REPLACED } from "../test/permits";
import { RECEIPT } from "../test/receipts";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES, OPEN_SESSION } from "../test/treasury";

const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const FINANCE = ["students.read", "treasury.read", "treasury.keep", "payments.collect"];
const REGISTRAR = ["students.read", "students.write"];

const FEES_ACCOUNT = {
  id: 3,
  bank_name: "بنك الخرطوم",
  account_name: "حساب الرسوم",
  account_no: "0011223344",
  currency: "SDG",
  is_active: true,
  balance: "1500000.00",
  available: "1500000.00",
  opening_date: "2026-11-30",
  opening_reference: "كشف 30 نوفمبر",
  opened_by: "سلمى عثمان",
  opened_at: "2026-12-01T08:00:00Z",
};
const OTHER_ACCOUNT = { ...FEES_ACCOUNT, id: 4, account_name: "حساب المنح", account_no: "55" };
// Neither takes a transfer for a permit in pounds: one is retired, the other in dollars.
const RETIRED = { ...FEES_ACCOUNT, id: 5, account_name: "حساب قديم", is_active: false };
const DOLLARS = { ...FEES_ACCOUNT, id: 6, account_name: "حساب الدولار", currency: "USD" };

const BY_TRANSFER = {
  ...RECEIPT,
  id: 52,
  session_id: null,
  credited: "50000.00",
  parts: [
    {
      method: "bank",
      method_label: "تحويل بنكي",
      currency: "SDG",
      amount: "400000.00",
      bank_account_id: 3,
      bank_account: "بنك الخرطوم · حساب الرسوم (SDG)",
      reference: "FT-2611-0001",
      rate_id: null,
      rate: null,
      equivalent: null,
    },
  ],
};

/** What the server says pays the permit in dollars at 2,500: 140. */
const IN_DOLLARS = {
  permit_id: 21,
  permit_currency: "SDG",
  permit_total: "350000.00",
  currency: "USD",
  amount: "140.00",
  rate_id: 9,
  rate: "2500.000000",
  rate_currency: "USD",
  effective_at: "2026-12-04T06:00:00Z",
};
const QUOTE_URL = "/payments/permits/21/quote/?currency=USD";

/** The plan's example for a student in dollars: a permit of 350. */
const DOLLAR_PERMIT = { ...PERMIT, currency: "USD", total: "350.00" };

/** An accountant at the counter: the permit to collect, today's box, and the bank accounts. */
function counter(
  permissions = ACCOUNTANT,
  permit: unknown = PERMIT,
  open: unknown = OPEN_SESSION,
  accounts: unknown[] = [FEES_ACCOUNT, OTHER_ACCOUNT, RETIRED, DOLLARS],
) {
  const server = serverFor(permissions);
  server.on("GET", "/permits/21/", () => json(permit));
  server.on("GET", "/treasury/sessions/?status=open&limit=1&offset=0", () =>
    json(page(open ? [open] : [])),
  );
  server.on("GET", "/treasury/banks/", () => json(accounts));
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  server.on("GET", "/payments/receipts/51/", () => json(RECEIPT));
  server.on("GET", "/payments/receipts/52/", () => json(BY_TRANSFER));
  return server;
}

function collecting(server: FakeServer) {
  return server.calls
    .filter((call) => call.method === "POST" && call.path === "/payments/receipts/")
    .map((call) => call.body as Record<string, unknown>);
}

const cash = () => screen.getByRole("textbox", { name: new RegExp(t("collect.cash")) });
const inDollars = () => screen.getByRole("textbox", { name: new RegExp(t("collect.cashOther")) });
const inDollarsField = () =>
  screen.findByRole("textbox", { name: new RegExp(t("collect.cashOther")) });
const changeIn = () => screen.getByRole("combobox", { name: t("collect.changeCurrency") });
const transferred = () =>
  screen.getByRole("textbox", { name: new RegExp(t("collect.transfer")) });
const reference = () => screen.getByRole("textbox", { name: t("collect.reference") });
const account = () => screen.getByRole("combobox", { name: t("collect.account") });
const by = (method: "cash" | "bank" | "mixed") =>
  screen.getByRole("radio", { name: t(`collect.by.${method}`) });

describe("collecting a permit", () => {
  it("takes the whole amount in cash from the permit and shows the receipt", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21");

    await user.click(await screen.findByRole("link", { name: t("permit.collect") }));
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
      `${t("collect.title")} 4`,
    );
    await user.type(
      await screen.findByRole("textbox", { name: new RegExp(t("collect.cash")) }),
      "٣٥٠٬٠٠٠",
    );
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(`${t("receipt.title")} 1`);
    const [sent] = collecting(server);
    expect(sent).toMatchObject({
      permit_id: 21,
      parts: [{ method: "cash", currency: "SDG", amount: "350000.00" }],
    });
    expect(sent?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
    const paid = screen.getByRole("region", { name: t("receipt.allocations") });
    expect(within(paid).getAllByRole("listitem")).toHaveLength(2);
    expect(paid).toHaveTextContent(`${t("receipt.remainingNow")}: ٣٥٠٬٠٠٠ ج.س`);
    expect(screen.getByRole("link", { name: "٢ ديسمبر ٢٠٢٦" })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );
  });

  it("is not offered to the registry", async () => {
    counter(REGISTRAR);
    renderApp("/permits/21");

    expect(await screen.findByRole("button", { name: t("permit.cancel") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("permit.collect") })).toBeNull();
  });

  it("takes no part of the permit, and says by how much", async () => {
    const server = counter();
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("button", { name: t("collect.submit") }));
    expect(await screen.findByText(t("field.required"))).toBeInTheDocument();
    await user.type(cash(), "300000");
    expect(screen.getByText(`${t("cash.difference")}:`, { exact: false })).toHaveTextContent(
      "-٥٠٬٠٠٠ ج.س",
    );
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("collect.short"))).toBeInTheDocument();
    expect(collecting(server)).toHaveLength(0);
  });

  it("checks a lost answer with the same command instead of posting a second", async () => {
    const server = counter();
    let tries = 0;
    server.on("POST", "/payments/receipts/", () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(RECEIPT, 201),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("attempt.lost"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("collect.submit") })).toBeNull();
    expect(cash()).toHaveAttribute("readonly");
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    const [first, second] = collecting(server);
    expect(second).toEqual(first);
  });

  it("still checks a lost answer after the page is opened again", async () => {
    const server = counter();
    let tries = 0;
    server.on("POST", "/payments/receipts/", () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(RECEIPT, 201),
    );
    const user = userEvent.setup();
    const first = renderApp("/permits/21/collect");
    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));
    expect(await screen.findByText(t("attempt.lost"))).toBeInTheDocument();

    // The tab is reloaded: nothing the page held in memory is left.
    first.unmount();
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("attempt.lostEarlier"))).toBeInTheDocument();
    const sent = screen.getByRole("list", { name: t("attempt.sent") });
    expect(sent).toHaveTextContent(t("collect.by.cash"));
    expect(sent).toHaveTextContent("٣٥٠٬٠٠٠ ج.س");
    expect(screen.queryByRole("button", { name: t("collect.submit") })).toBeNull();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    const [lost, checked] = collecting(server);
    expect(checked).toEqual(lost);
    expect(lost?.attempt_key).toEqual(expect.any(String));
  });

  it("forgets an attempt the server answered, so the page opens on the counter", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () =>
      apiError(400, "BOX_CLOSED", "خزينة اليوم مغلقة."),
    );
    const user = userEvent.setup();
    const first = renderApp("/permits/21/collect");
    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));
    expect(await screen.findByText("خزينة اليوم مغلقة.")).toBeInTheDocument();

    first.unmount();
    renderApp("/permits/21/collect");

    expect(await screen.findByRole("button", { name: t("collect.submit") })).toBeInTheDocument();
    expect(screen.queryByText(t("attempt.lostEarlier"))).toBeNull();
  });

  it("does not show another account's unanswered attempt on this device", async () => {
    counter();
    await keepPending(collectionScope(21), 7, { permit_id: 21, parts: [], attempt_key: "x" });
    renderApp("/permits/21/collect");

    expect(await screen.findByRole("button", { name: t("collect.submit") })).toBeInTheDocument();
    expect(screen.queryByText(t("attempt.lostEarlier"))).toBeNull();
  });

  it("says why a checked attempt was refused, and lets the permit be collected anew", async () => {
    const server = counter();
    await keepPending(collectionScope(21), 1, {
      permit_id: 21,
      parts: [{ method: "cash", currency: "SDG", amount: "350000.00" }],
      attempt_key: "lost-key",
    });
    server.on("POST", "/payments/receipts/", () =>
      apiError(400, "BOX_CLOSED", "خزينة اليوم مغلقة."),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("button", { name: t("attempt.check") }));
    expect(await screen.findByText("خزينة اليوم مغلقة.")).toBeInTheDocument();
    expect(collecting(server)[0]?.attempt_key).toBe("lost-key");
    expect(await readPending(collectionScope(21), 1)).toBeNull();
    await user.click(screen.getByRole("button", { name: t("attempt.startOver") }));

    expect(await screen.findByRole("button", { name: t("collect.submit") })).toBeInTheDocument();
  });

  it("checks an attempt even when the permit shows collected, and opens its receipt", async () => {
    const server = counter(ACCOUNTANT, { ...PERMIT, state: "collected" });
    await keepPending(collectionScope(21), 1, {
      permit_id: 21,
      parts: [{ method: "cash", currency: "SDG", amount: "350000.00" }],
      attempt_key: "lost-key",
    });
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(await readPending(collectionScope(21), 1)).toBeNull();
  });

  it("leads to the receipt of a permit collected meanwhile", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () =>
      json(
        {
          code: "PERMIT_COLLECTED",
          message: "حُصِّل الإذن 4 من قبل بالإيصال 1.",
          field_errors: {},
          current_state: { receipt_id: 51, receipt_number: 1 },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(/حُصِّل الإذن 4 من قبل/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("collect.openReceipt") })).toHaveAttribute(
      "href",
      "/receipts/51",
    );
  });

  it("takes a transfer but no cash while the box is closed, and offers its keeper to open it", async () => {
    counter(FINANCE, PERMIT, null);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.boxClosed"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("cash.openBox") })).toHaveAttribute(
      "href",
      "/treasury/open",
    );
    expect(by("cash")).toBeDisabled();
    expect(by("mixed")).toBeDisabled();
    expect(by("bank")).toBeChecked();
    expect(screen.queryByRole("textbox", { name: new RegExp(t("collect.cash")) })).toBeNull();
    expect(screen.getByRole("button", { name: t("collect.submit") })).toBeInTheDocument();
  });

  it("takes nothing while the box is closed and no account is active", async () => {
    counter(ACCOUNTANT, PERMIT, null, [RETIRED]);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.boxClosed"))).toBeInTheDocument();
    expect(screen.getByText(t("collect.noAccount"))).toBeInTheDocument();
    // Opening the box is the keeper's, not the accountant's.
    expect(screen.queryByRole("link", { name: t("cash.openBox") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("collect.submit") })).toBeNull();
  });

  it("offers cash alone while no account is active", async () => {
    counter(ACCOUNTANT, PERMIT, OPEN_SESSION, [RETIRED]);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.noAccount"))).toBeInTheDocument();
    expect(by("cash")).toBeChecked();
    expect(by("bank")).toBeDisabled();
    expect(by("mixed")).toBeDisabled();
  });

  it("takes a transfer into an account with its reference, and keeps what it brings over as credit", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () => json(BY_TRANSFER, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.bank") }));
    expect(screen.queryByRole("textbox", { name: new RegExp(t("collect.cash")) })).toBeNull();
    // Only the active accounts are offered, one in the other currency named by it.
    expect(within(account()).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("collect.chooseAccount"),
      "بنك الخرطوم · حساب الرسوم · 0011223344",
      "بنك الخرطوم · حساب المنح · 55",
      "بنك الخرطوم · حساب الدولار · 0011223344 · دولار",
    ]);
    await user.selectOptions(account(), "3");
    await user.type(transferred(), "٤٠٠٬٠٠٠");
    await user.type(reference(), " FT-2611-0001 ");
    expect(screen.getByRole("status")).toHaveTextContent(
      `${t("collect.overToCredit")}: ٥٠٬٠٠٠ ج.س`,
    );
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]?.parts).toEqual([
      {
        method: "bank",
        currency: "SDG",
        amount: "400000.00",
        bank_account_id: 3,
        reference: "FT-2611-0001",
      },
    ]);
    // The receipt says what came in; what it paid is the permit, the rest is credit.
    expect(screen.getByRole("region", { name: t("receipt.details") })).toHaveTextContent(
      `${t("receipt.total")}٤٠٠٬٠٠٠ ج.س`,
    );
    const parts = screen.getByRole("region", { name: t("receipt.parts") });
    expect(parts).toHaveTextContent(
      `تحويل بنكي · بنك الخرطوم · حساب الرسوم (SDG) · ${t("receipt.reference")} FT-2611-0001`,
    );
    expect(parts).toHaveTextContent(`${t("receipt.credited")}: ٥٠٬٠٠٠ ج.س`);
    // Taken into a bank, the receipt has no day in the box to lead to.
    expect(screen.queryByRole("link", { name: "٢ ديسمبر ٢٠٢٦" })).toBeNull();
  });

  it("takes cash and a transfer together as two parts", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.mixed") }));
    await user.type(cash(), "100000");
    await user.selectOptions(account(), "4");
    await user.type(transferred(), "250000");
    await user.type(reference(), "FT-9");
    expect(screen.queryByRole("status")).toBeNull();
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]?.parts).toEqual([
      { method: "cash", currency: "SDG", amount: "100000.00" },
      { method: "bank", currency: "SDG", amount: "250000.00", bank_account_id: 4, reference: "FT-9" },
    ]);
  });

  it("asks for the account, amount and reference of a transfer before sending", async () => {
    const server = counter();
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.bank") }));
    await user.type(reference(), "   ");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(account()).toHaveAccessibleDescription(t("collect.accountRequired"));
    expect(transferred()).toHaveAccessibleDescription(
      expect.stringContaining(t("field.required")),
    );
    expect(reference()).toHaveAccessibleDescription(
      expect.stringContaining(t("collect.referenceRequired")),
    );
    expect(collecting(server)).toHaveLength(0);
  });

  it("takes no more cash than the permit, even beside a transfer", async () => {
    const server = counter();
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.mixed") }));
    await user.type(cash(), "360000");
    await user.selectOptions(account(), "3");
    await user.type(transferred(), "5000");
    await user.type(reference(), "FT-1");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("cash.difference")}: ١٥٬٠٠٠ ج.س`);
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(transferred()).toHaveAccessibleDescription(
      expect.stringContaining(t("collect.cashOver")),
    );
    expect(collecting(server)).toHaveLength(0);
  });

  it("leads to the receipt that already took a transfer", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () =>
      json(
        {
          code: "TRANSFER_TAKEN",
          message: "التحويل FT-1 إلى الحساب بنك الخرطوم · حساب الرسوم (SDG) قُبض من قبل بالإيصال 1.",
          field_errors: {},
          current_state: { receipt_id: 51, receipt_number: 1 },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.bank") }));
    await user.selectOptions(account(), "3");
    await user.type(transferred(), "350000");
    await user.type(reference(), "FT-1");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(/قُبض من قبل بالإيصال 1/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("collect.openReceipt") })).toHaveAttribute(
      "href",
      "/receipts/51",
    );
    // The form stays as typed, to be corrected and sent again.
    expect(reference()).toHaveValue("FT-1");
  });

  it("chooses the only active account", async () => {
    counter(ACCOUNTANT, PERMIT, OPEN_SESSION, [FEES_ACCOUNT, RETIRED]);
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.bank") }));
    expect(account()).toHaveValue("3");
  });

  it("hands back cash over the permit as change in its own currency", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "360000");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("collect.change")}: ١٠٬٠٠٠ ج.س`);
    // Handed back in pounds, the permit's currency: no rate is read for it.
    expect(changeIn()).toHaveValue("SDG");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]).toMatchObject({
      parts: [{ method: "cash", currency: "SDG", amount: "360000.00" }],
      change_currency: "SDG",
    });
    expect(collecting(server)[0]).not.toHaveProperty("rate_id");
    expect(server.callsTo("GET", QUOTE_URL)).toHaveLength(0);
  });

  it("takes dollars at the approved rate and hands back the rest in pounds", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () => json(IN_DOLLARS));
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "١٤١");
    // The rate and what the permit is worth in dollars are read before anything is sent.
    const line = await screen.findByRole("note", { name: t("collect.rate") });
    expect(line).toHaveTextContent("١ دولار = ٢٬٥٠٠ ج.س");
    expect(line).toHaveTextContent(`${t("collect.permitIn")}: ١٤٠ دولار`);
    expect(screen.getByRole("status")).toHaveTextContent(`${t("collect.change")}: ٢٬٥٠٠ ج.س`);
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]).toMatchObject({
      parts: [{ method: "cash", currency: "USD", amount: "141.00" }],
      rate_id: 9,
      change_currency: "SDG",
    });
  });

  it("hands back in dollars what was given too much in them when asked", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () => json(IN_DOLLARS));
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "141");
    await user.selectOptions(await screen.findByRole("combobox", { name: t("collect.changeCurrency") }), "USD");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("collect.change")}: ١ دولار`);
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]).toMatchObject({ rate_id: 9, change_currency: "USD" });
  });

  it("hands back to the cent what was given too much in dollars, as the server counts it", async () => {
    // 350,000 at 2,438 asks 143.57 dollars. Of 144, 0.43 goes back; valued, the 1,072
    // pounds over would be 0.44.
    const server = counter();
    server.on("GET", QUOTE_URL, () =>
      json({ ...IN_DOLLARS, rate: "2438.000000", amount: "143.57" }),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "144");
    await user.selectOptions(await screen.findByRole("combobox", { name: t("collect.changeCurrency") }), "USD");
    expect(await screen.findByRole("status")).toHaveTextContent(
      `${t("collect.change")}: ٠٫٤٣ دولار`,
    );
  });

  it("takes pounds and dollars together as two parts of one receipt", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () => json(IN_DOLLARS));
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "100000");
    await user.type(inDollars(), "100");
    await screen.findByRole("note", { name: t("collect.rate") });
    // 100 dollars are 250,000 pounds: the permit exactly, so nothing over or short.
    expect(screen.queryByRole("status")).toBeNull();
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    const [sent] = collecting(server);
    expect(sent?.parts).toEqual([
      { method: "cash", currency: "SDG", amount: "100000.00" },
      { method: "cash", currency: "USD", amount: "100.00" },
    ]);
    expect(sent).toMatchObject({ rate_id: 9 });
    expect(sent).not.toHaveProperty("change_currency");
  });

  it("takes no fewer dollars than the permit is worth", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () => json(IN_DOLLARS));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "139.99");
    await screen.findByRole("note", { name: t("collect.rate") });
    expect(screen.getByRole("status")).toHaveTextContent(`${t("cash.difference")}: -٢٥ ج.س`);
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(inDollars()).toHaveAccessibleDescription(expect.stringContaining(t("collect.short")));
    expect(collecting(server)).toHaveLength(0);
  });

  it("shows the new rate when another was approved meanwhile, and sends it the second time", async () => {
    const server = counter();
    let rate = IN_DOLLARS;
    server.on("GET", QUOTE_URL, () => json(rate));
    server.on("POST", "/payments/receipts/", (call) => {
      if ((call.body as { rate_id: number }).rate_id === 9) {
        rate = { ...IN_DOLLARS, rate_id: 10, rate: "2000.000000", amount: "175.00" };
        return json(
          {
            code: "RATE_CHANGED",
            message: "تغيّر السعر المعتمد لعملة USD، والنافذ الآن 2000.",
            field_errors: {},
            current_state: { rate_id: 10, currency: "USD", rate: "2000" },
          },
          409,
        );
      }
      return json(RECEIPT, 201);
    });
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "175");
    await screen.findByRole("note", { name: t("collect.rate") });
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(/تغيّر السعر المعتمد/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("note", { name: t("collect.rate") })).toHaveTextContent(
        "١ دولار = ٢٬٠٠٠ ج.س",
      ),
    );
    // At 2,000 the 175 dollars pay the permit exactly.
    expect(screen.queryByRole("status")).toBeNull();
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    const [first, second] = collecting(server);
    expect([first?.rate_id, second?.rate_id]).toEqual([9, 10]);
    expect(second?.attempt_key).toBe(first?.attempt_key);
  });

  it("holds the press until the approved rate is read, then sends it once", async () => {
    const server = counter();
    let answer: () => void = () => undefined;
    server.on(
      "GET",
      QUOTE_URL,
      () => new Promise<Response>((resolve) => (answer = () => resolve(json(IN_DOLLARS)))),
    );
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "141");
    // A press before the rate arrives was once dropped without a word.
    const confirm = screen.getByRole("button", { name: t("collect.submit") });
    await waitFor(() => expect(server.callsTo("GET", QUOTE_URL)).toHaveLength(1));
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAttribute("aria-busy", "true");
    await user.click(confirm);
    expect(collecting(server)).toHaveLength(0);

    answer();
    await waitFor(() => expect(confirm).toBeEnabled());
    await user.click(confirm);
    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)).toHaveLength(1);
    expect(collecting(server)[0]).toMatchObject({ rate_id: 9 });
  });

  it("takes nothing in dollars before their rate is approved", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () =>
      apiError(409, "RATE_NOT_SET", "لا سعر معتمد لعملة USD بعد، فلا يُقبض بها ولا يُرد."),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await inDollarsField(), "141");
    expect(await screen.findByText(/لا سعر معتمد لعملة USD/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(collecting(server)).toHaveLength(0);
  });

  it("takes a dollar transfer for a permit in pounds, and keeps what it brings over as credit", async () => {
    const server = counter();
    server.on("GET", QUOTE_URL, () => json(IN_DOLLARS));
    server.on("POST", "/payments/receipts/", () => json(BY_TRANSFER, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("radio", { name: t("collect.by.bank") }));
    await user.selectOptions(account(), "6");
    expect(transferred()).toHaveAccessibleName(/دولار/);
    await user.type(transferred(), "141");
    await user.type(reference(), "FT-7");
    expect(await screen.findByRole("status")).toHaveTextContent(
      `${t("collect.overToCredit")}: ٢٬٥٠٠ ج.س`,
    );
    expect(screen.queryByRole("combobox", { name: t("collect.changeCurrency") })).toBeNull();
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(collecting(server)[0]).toMatchObject({
      parts: [
        { method: "bank", currency: "USD", amount: "141.00", bank_account_id: 6, reference: "FT-7" },
      ],
      rate_id: 9,
    });
  });

  it("hands back cash over a dollar permit in pounds at the rate unless dollars are asked for", async () => {
    const server = counter(ACCOUNTANT, DOLLAR_PERMIT);
    server.on("GET", "/payments/permits/21/quote/?currency=SDG", () =>
      json({
        ...IN_DOLLARS,
        permit_currency: "USD",
        permit_total: "350.00",
        currency: "SDG",
        amount: "875000.00",
      }),
    );
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "400");
    expect(await screen.findByRole("status")).toHaveTextContent(
      `${t("collect.change")}: ١٢٥٬٠٠٠ ج.س`,
    );
    await user.selectOptions(changeIn(), "USD");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("collect.change")}: ٥٠ دولار`);
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    // Handed back in the permit's own currency, no rate goes with it.
    expect(collecting(server)[0]).toMatchObject({ change_currency: "USD" });
    expect(collecting(server)[0]).not.toHaveProperty("rate_id");
  });

  it("collects no replaced permit, and leads to the replacement", async () => {
    counter(ACCOUNTANT, REPLACED);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.not.replaced"), { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: `${t("permit.replacement")} 5` })).toHaveAttribute(
      "href",
      "/permits/22/collect",
    );
    expect(screen.queryByRole("textbox", { name: /المقبوض نقداً/ })).toBeNull();
  });

  it("collects no cancelled permit", async () => {
    counter(ACCOUNTANT, CANCELLED);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.not.cancelled"))).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /المقبوض نقداً/ })).toBeNull();
  });
});

describe("receipts", () => {
  it("say each part's rate and worth, and the change handed back", async () => {
    const server = counter();
    server.on("GET", "/payments/receipts/53/", () =>
      json({
        ...RECEIPT,
        id: 53,
        parts: [
          {
            ...RECEIPT.parts[0],
            currency: "USD",
            amount: "141.00",
            rate_id: 9,
            rate: "2500.000000",
            equivalent: "352500.00",
          },
        ],
        change: {
          currency: "USD",
          amount: "1.00",
          rate_id: 9,
          rate: "2500.000000",
          equivalent: "2500.00",
        },
      }),
    );
    renderApp("/receipts/53");

    const parts = await screen.findByRole("region", { name: t("receipt.parts") });
    expect(parts).toHaveTextContent(
      `نقد · ${t("receipt.atRate")} ٢٬٥٠٠ · ${t("receipt.worth")} ٣٥٢٬٥٠٠ ج.س١٤١ دولار`,
    );
    expect(parts).toHaveTextContent(
      `${t("receipt.change")}: ١ دولار · ${t("receipt.atRate")} ٢٬٥٠٠ · ${t("receipt.worth")} ٢٬٥٠٠ ج.س`,
    );
    // What came in is worth the permit and the change together.
    expect(screen.getByRole("region", { name: t("receipt.details") })).toHaveTextContent(
      `${t("receipt.total")}٣٥٢٬٥٠٠ ج.س`,
    );
  });

  it("print as they are, under the same number", async () => {
    const server = counter();
    server.on("GET", "/payments/receipts/53/", () => json({ ...RECEIPT, id: 53 }));
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    const user = userEvent.setup();
    renderApp("/receipts/53");

    await user.click(await screen.findByRole("button", { name: t("receipt.print") }));
    expect(print).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: t("receipt.print") }).closest("[data-print]")).toHaveAttribute(
      "data-print",
      "hide",
    );
    print.mockRestore();
  });

  it("say the change in the receipt's own currency without a rate", async () => {
    const server = counter();
    server.on("GET", "/payments/receipts/54/", () =>
      json({
        ...RECEIPT,
        id: 54,
        change: { currency: "SDG", amount: "10000.00", rate_id: null, rate: null, equivalent: "10000.00" },
      }),
    );
    renderApp("/receipts/54");

    const parts = await screen.findByRole("region", { name: t("receipt.parts") });
    expect(parts).toHaveTextContent(`${t("receipt.change")}: ١٠٬٠٠٠ ج.س`);
    expect(parts).not.toHaveTextContent(t("receipt.atRate"));
  });

  it("are reached from a collected permit", async () => {
    const server = counter(ACCOUNTANT, { ...PERMIT, state: "collected" });
    serveList(server, "/payments/receipts/", [RECEIPT], "permit=21");
    server.on("GET", "/payments/receipts/?permit=21&limit=1&offset=0", () =>
      json(page([RECEIPT])),
    );
    renderApp("/permits/21");

    expect(await screen.findByRole("link", { name: `${t("receipt.title")} 1` })).toHaveAttribute(
      "href",
      "/receipts/51",
    );
    expect(screen.queryByRole("link", { name: t("permit.collect") })).toBeNull();
  });

  it("are listed and searched", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, "/payments/receipts/", [RECEIPT]);
    serveList(server, "/payments/receipts/", [], "q=%D8%B3%D8%A7%D8%B1%D8%A9");
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("link", { name: t("nav.receipts") }));
    const list = await screen.findByRole("list", { name: t("receipts.list") });
    expect(await within(list).findByRole("link")).toHaveAttribute("href", "/receipts/51");
    await user.type(screen.getByRole("searchbox", { name: t("receipts.search") }), "سارة");
    await user.click(screen.getByRole("button", { name: t("common.search") }));

    expect(await screen.findByText(t("receipts.noMatch"))).toBeInTheDocument();
  });

  it("answer one out of reach as not found", async () => {
    const server = serverFor(ACCOUNTANT);
    server.on("GET", "/payments/receipts/99/", () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/receipts/99");

    expect(await screen.findByText(t("receipt.notFound"))).toBeInTheDocument();
  });

  it("are not in the registry's navigation", async () => {
    serverFor(REGISTRAR);
    renderApp("/");

    await screen.findByRole("link", { name: t("nav.students") });
    expect(screen.queryByRole("link", { name: t("nav.receipts") })).toBeNull();
  });
});
