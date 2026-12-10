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

/** A million and a half on the books, of which half a million the bank enters only later. */
const POUNDS = {
  id: 1,
  bank_name: "بنك الخرطوم",
  account_name: "حساب التشغيل",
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
const DOLLARS = { ...POUNDS, id: 2, account_name: "حساب الدولار", currency: "USD", balance: "800.00", available: "800.00" };
/** Stopped, but still holding money finance means to empty into the box. */
const EMPTYING = { ...POUNDS, id: 3, account_name: "حساب قديم", is_active: false, balance: "4000.00", available: "4000.00" };
/** Stopped and empty: nothing to draw. */
const CLOSED = { ...POUNDS, id: 4, account_name: "حساب مغلق", is_active: false, balance: "0.00", available: "0.00" };

const DRAWN = {
  id: 6,
  bank_account_id: 1,
  bank_account: "بنك الخرطوم · حساب التشغيل (SDG)",
  session_id: 8,
  business_date: dayAfter(0),
  currency: "SDG",
  amount: "15000.00",
  reference: "شيك 7001",
  approval_reference: "ع/2026/40 ملحق",
  note: "",
  created_by: "أمين الخزينة",
  created_at: "2026-12-04T10:00:00Z",
};

const NEW = "/treasury/withdrawals/new";
const POST = "/treasury/withdrawals/";

function box(
  permissions = KEEPER,
  open: unknown = TODAY,
  accounts: unknown[] = [POUNDS, DOLLARS, EMPTYING, CLOSED],
) {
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

function afterwards(server: FakeServer, withdrawals: unknown[], movements: unknown[] = []) {
  serveList(server, "/treasury/transfers/", [], "session=8");
  serveList(server, "/treasury/withdrawals/", withdrawals, "session=8");
  serveList(server, "/treasury/movements/", movements, "session=8");
}

const amountName = new RegExp(`^${t("bankWithdraw.amount")}`);
const amount = () => screen.getByRole("textbox", { name: amountName });
const reference = () => screen.getByRole("textbox", { name: t("bankWithdraw.reference") });
const approval = () => screen.getByRole("textbox", { name: t("bankWithdraw.approval") });
const note = () => screen.getByRole("textbox", { name: t("bankWithdraw.note") });
const send = () => screen.getByRole("button", { name: t("bankWithdraw.send") });
const posted = (server: FakeServer) => server.callsTo("POST", POST);

/** Fills a withdrawal that the page would send. */
async function fill(user: ReturnType<typeof userEvent.setup>, sum = "15000") {
  await user.type(await screen.findByRole("textbox", { name: amountName }), sum);
  await user.type(reference(), "شيك 7001");
  await user.type(approval(), "ع/2026/40");
}

describe("drawing cash from the bank into the box", () => {
  it("is offered to the keeper from the box and the day's session, and not to an accountant", async () => {
    const keeper = box();
    afterwards(keeper, []);
    const user = userEvent.setup();
    const { unmount } = renderApp("/treasury");

    await user.click(await screen.findByRole("link", { name: t("cash.withdraw") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("bankWithdraw.title") })).toBeVisible();
    // Literal words: the student's withdrawal page once shared this page's keys.
    expect(screen.getByRole("heading", { level: 1, name: "سحب من البنك" })).toBeVisible();
    expect(screen.getByText("كما في ورقة البنك. يُسجَّل مرة واحدة في الحساب.")).toBeVisible();
    unmount();

    const again = box();
    afterwards(again, []);
    const second = renderApp("/treasury/sessions/8");
    expect(await screen.findByRole("link", { name: t("cash.withdraw") })).toHaveAttribute("href", NEW);
    second.unmount();

    const reader = box(ACCOUNTANT);
    afterwards(reader, []);
    const third = renderApp("/treasury/sessions/8");
    expect(await screen.findByRole("heading", { level: 1 })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("cash.withdraw") })).toBeNull();
    third.unmount();

    renderApp("/treasury");
    expect(await screen.findByRole("link", { name: t("cash.openSession") })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("cash.withdraw") })).toBeNull();
  });

  it("lists the accounts holding money to draw, and shows what the chosen one has today", async () => {
    box();
    const user = userEvent.setup();
    renderApp(NEW);

    const account = await screen.findByRole("combobox", { name: t("bankWithdraw.account") });
    const options = within(account).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual([
      "بنك الخرطوم · حساب التشغيل · ج.س",
      "بنك الخرطوم · حساب الدولار · دولار",
      `بنك الخرطوم · حساب قديم · ج.س · ${t("bankWithdraw.retired")}`,
    ]);
    // What the bank has entered by today, not what the books will hold once it enters the rest.
    expect(screen.getByRole("note", { name: t("bankWithdraw.available") })).toHaveTextContent(
      "1,000,000 ج.س",
    );

    await user.selectOptions(account, "2");
    expect(screen.getByRole("note", { name: t("bankWithdraw.available") })).toHaveTextContent("800 دولار");
    expect(amount()).toHaveAccessibleName(/دولار/);
  });

  it("sends the withdrawal with its references tidied and a key, then shows it in the day's box", async () => {
    const server = box();
    server.on("POST", POST, () => json(DRAWN, 201));
    afterwards(server, [DRAWN], [
      {
        ...MOVEMENT,
        id: 61,
        document_type: "treasury.bankwithdrawal",
        document_id: 6,
        direction: "in",
        direction_label: "داخل",
        amount: "15000.00",
      },
    ]);
    const user = userEvent.setup();
    renderApp(NEW);

    await user.type(await screen.findByRole("textbox", { name: amountName }), "١٥٬٠٠٠");
    await user.type(reference(), "  شيك   7001 ");
    await user.type(approval(), " ع/2026/40   ملحق ");
    await user.type(note(), " لصرف   الرواتب ");
    await user.click(send());

    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();
    const [sent] = posted(server).map((call) => call.body);
    expect(sent).toMatchObject({
      bank_account_id: 1,
      amount: "15000.00",
      reference: "شيك 7001",
      approval_reference: "ع/2026/40 ملحق",
      note: "لصرف الرواتب",
    });
    expect((sent as { attempt_key: string }).attempt_key).toMatch(/^[0-9a-f-]{36}$/);
    const withdrawals = await screen.findByRole("list", { name: t("cash.withdrawals") });
    const row = within(withdrawals).getByRole("listitem");
    expect(row).toHaveTextContent("بنك الخرطوم · حساب التشغيل (SDG) · شيك 7001");
    expect(row).toHaveTextContent(`${t("cash.approvedBy")} ع/2026/40 ملحق · أمين الخزينة`);
    expect(row).toHaveTextContent("15,000 ج.س");
    const ledger = screen.getByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(
      `${t("ledger.withdrawal")} · داخل`,
    );
  });

  it("refuses to send without the paper approval, or with only spaces for it", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp(NEW);

    await user.type(await screen.findByRole("textbox", { name: amountName }), "15000");
    await user.type(reference(), "شيك 7001");
    await user.click(send());
    expect(approval()).toHaveAccessibleDescription(new RegExp(t("bankWithdraw.approvalRequired")));

    await user.type(approval(), "    ");
    await user.click(send());
    expect(approval()).toHaveAccessibleDescription(new RegExp(t("bankWithdraw.approvalRequired")));
    expect(amount()).not.toHaveAccessibleDescription(t("bankWithdraw.amountInvalid"));
    expect(posted(server)).toHaveLength(0);
  });

  it("asks for the amount and the bank's reference before sending anything", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp(NEW);

    await screen.findByRole("textbox", { name: amountName });
    await user.type(reference(), "   ");
    await user.type(approval(), "ع/2026/40");
    await user.click(send());

    expect(amount()).toHaveAccessibleDescription(t("bankWithdraw.amountInvalid"));
    expect(reference()).toHaveAccessibleDescription(new RegExp(t("bankWithdraw.referenceRequired")));
    expect(approval()).not.toHaveAccessibleDescription(new RegExp(t("bankWithdraw.approvalRequired")));
    expect(posted(server)).toHaveLength(0);
  });

  it("refuses a zero amount", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp(NEW);

    await fill(user, "0");
    await user.click(send());

    expect(amount()).toHaveAccessibleDescription(t("bankWithdraw.amountInvalid"));
    expect(posted(server)).toHaveLength(0);
  });

  it("draws up to what the bank has entered today, and not a piastre beyond", async () => {
    const server = box();
    server.on("POST", POST, () => json({ ...DRAWN, amount: "1000000.00" }, 201));
    afterwards(server, []);
    const user = userEvent.setup();
    renderApp(NEW);

    await fill(user, "1000000.01");
    await user.click(send());
    expect(amount()).toHaveAccessibleDescription(t("bankWithdraw.amountOver"));
    expect(posted(server)).toHaveLength(0);

    await user.clear(amount());
    await user.type(amount(), "1000000");
    await user.click(send());
    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();
    expect(posted(server)[0]?.body).toMatchObject({ amount: "1000000.00" });
  });

  it("draws dollars from the dollar account, and empties a stopped one", async () => {
    const server = box();
    server.on("POST", POST, (call) => json({ ...DRAWN, ...(call.body as object) }, 201));
    afterwards(server, []);
    const user = userEvent.setup();
    const { unmount } = renderApp(NEW);

    await user.selectOptions(await screen.findByRole("combobox", { name: t("bankWithdraw.account") }), "2");
    await fill(user, "800");
    await user.click(send());
    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();
    unmount();

    renderApp(NEW);
    await user.selectOptions(await screen.findByRole("combobox", { name: t("bankWithdraw.account") }), "3");
    await fill(user, "4000");
    await user.click(send());
    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();

    expect(posted(server).map((call) => call.body)).toMatchObject([
      { bank_account_id: 2, amount: "800.00" },
      { bank_account_id: 3, amount: "4000.00" },
    ]);
  });

  it("arrives at the day's box showing what it holds after the withdrawal, not before", async () => {
    const server = box();
    afterwards(server, []);
    server.on("POST", POST, () => {
      // The box is slow to answer, so a page that arrived before it would show the old figures.
      const after = {
        ...TODAY,
        figures: TODAY.figures.map((row) =>
          row.currency === "SDG"
            ? {
                ...row,
                cash_in: "365000.00",
                expected: "366500.00",
                flows: [
                  ...row.flows,
                  { document_type: "treasury.bankwithdrawal", direction: "in", documents: 1, total: "15000.00" },
                ],
              }
            : row,
        ),
      };
      server.on(
        "GET",
        "/treasury/sessions/8/",
        () => new Promise((done) => setTimeout(() => done(json(after)), 200)),
      );
      return json(DRAWN, 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/sessions/8");

    const before = await screen.findByRole("region", { name: "ج.س" });
    expect(before).toHaveTextContent("351,500 ج.س");
    await user.click(screen.getByRole("link", { name: t("cash.withdraw") }));
    await fill(user);
    await user.click(send());

    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();
    const pounds = screen.getByRole("region", { name: "ج.س" });
    // Read after the label, so the old 351,500 does not pass for 366,500.
    expect(pounds).toHaveTextContent(new RegExp(`${t("cash.expectedNow")}366,500 ج.س`));
    const flows = within(pounds).getByRole("list", { name: t("cash.flows") });
    // The name, then its one document, then its total: 1 and 15,000 read together.
    expect(within(flows).getAllByRole("listitem")[1]).toHaveTextContent(
      `${t("cash.flowWithdrawals")}${t("cash.documents")} 115,000 ج.س`,
    );
  });

  it("keeps the form with the server's refusal, and sends it again with the same key", async () => {
    const server = box();
    server.on("POST", POST, () =>
      apiError(409, "WITHDRAWAL_REFERENCE_TAKEN", "المرجع شيك 7001 مسجّل من قبل لسحب من الحساب."),
    );
    const user = userEvent.setup();
    renderApp(NEW);

    await fill(user);
    await user.click(send());
    expect(await screen.findByText(/مسجّل من قبل/)).toBeVisible();
    expect(reference()).toBeEnabled();
    await user.click(send());

    const keys = posted(server).map((call) => (call.body as { attempt_key: string }).attempt_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(reference()).toHaveValue("شيك 7001");
  });

  it("shows a field error from the server under its field", async () => {
    const server = box();
    server.on("POST", POST, () =>
      apiError(400, "INVALID_INPUT", "تحقق من الحقول.", {
        approval_reference: ["مرجع التصديق أطول من المسموح."],
      }),
    );
    const user = userEvent.setup();
    renderApp(NEW);

    await fill(user);
    await user.click(send());

    expect(await screen.findByText("مرجع التصديق أطول من المسموح.")).toBeVisible();
    expect(approval()).toHaveAccessibleDescription(/مرجع التصديق أطول من المسموح/);
    expect(screen.queryByText("تحقق من الحقول.")).toBeNull();
  });

  it("checks a lost answer with the same key instead of drawing twice", async () => {
    const server = box();
    afterwards(server, [DRAWN]);
    let tries = 0;
    server.on("POST", POST, () => {
      if (tries++ === 0) {
        return apiError(502, "BAD_GATEWAY", "تعذّر الوصول");
      }
      return json(DRAWN, 201);
    });
    const user = userEvent.setup();
    renderApp(NEW);

    await fill(user);
    await user.click(send());

    expect(await screen.findByText(t("bankWithdraw.lost"))).toBeVisible();
    expect(screen.queryByText("تعذّر الوصول")).toBeNull();
    expect(amount()).toBeDisabled();
    expect(approval()).toBeDisabled();
    expect(screen.queryByRole("button", { name: t("bankWithdraw.send") })).toBeNull();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("cash.withdrawn"))).toBeVisible();
    const [first, second] = posted(server).map((call) => call.body);
    expect(second).toEqual(first);
  });

  it("draws into a box opened the day before and still open", async () => {
    box(KEEPER, { ...TODAY, business_date: dayAfter(-1) });
    renderApp(NEW);

    expect(await screen.findByRole("button", { name: t("bankWithdraw.send") })).toBeVisible();
    expect(screen.queryByText(t("bankWithdraw.noSession"))).toBeNull();
  });

  it("draws nothing while no box is open, or from no account", async () => {
    box(KEEPER, null);
    const { unmount } = renderApp(NEW);
    const word = await screen.findByText(t("bankWithdraw.noSession"));
    // It says where the box is opened (review F-074): the page had «back» and nothing else.
    expect(within(word).getByRole("link", { name: t("cash.title") })).toHaveAttribute("href", "/treasury");
    expect(screen.queryByRole("button", { name: t("bankWithdraw.send") })).toBeNull();
    unmount();

    box(KEEPER, TODAY, [CLOSED]);
    renderApp(NEW);
    expect(await screen.findByText(t("bankWithdraw.noAccount"))).toBeVisible();
  });

  it("keeps the form from an accountant", async () => {
    box(ACCOUNTANT);
    renderApp(NEW);

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("bankWithdraw.title"),
    );
  });
});

describe("a withdrawal elsewhere", () => {
  it("is named on the account's statement as cash drawn into the box", async () => {
    const server = serverFor(ACCOUNTANT);
    const today = dayAfter(0);
    const start = `${today.slice(0, 8)}01`;
    server.on("GET", `/treasury/banks/1/statement/?start=${start}&end=${today}`, () =>
      json({
        account: POUNDS,
        start,
        end: today,
        opening: "19500.00",
        closing: "4500.00",
        total_in: "0.00",
        total_out: "15000.00",
        lines: [
          {
            id: 1,
            business_date: today,
            document_type: "treasury.bankwithdrawal",
            document_id: 6,
            number: null,
            reference: "شيك 7001",
            counterpart_id: null,
            counterpart: "",
            direction: "out",
            amount: "15000.00",
            balance: "4500.00",
            pending_reconciliation: false,
          },
        ],
      }),
    );
    renderApp("/treasury/banks/1/statement");

    const lines = await screen.findByRole("list", { name: t("bankStatement.lines") });
    const row = within(lines).getByRole("listitem");
    expect(row).toHaveTextContent(t("bankStatement.toBox"));
    expect(row).toHaveTextContent("شيك 7001");
  });

  it("leaves the day's box without a withdrawals section when there is none", async () => {
    const server = box();
    afterwards(server, []);
    renderApp("/treasury/sessions/8");

    // Once the ledger has answered, the withdrawals asked for beside it have too.
    expect(await screen.findByText(t("cash.noMovements"))).toBeVisible();
    expect(screen.queryByRole("heading", { name: t("cash.withdrawals") })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
