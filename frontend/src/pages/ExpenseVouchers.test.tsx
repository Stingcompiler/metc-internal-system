import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter, formatDate } from "../design/format";
import { t } from "../i18n";
import { page, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { MOVEMENT, OPEN_SESSION } from "../test/treasury";

const KEEPER = ["treasury.read", "treasury.keep", "expenses.spend"];

const TODAY = dayAfter(0);
const REQUEST = "/expenses/requests/5/";
const PAY = `${REQUEST}pay/`;
const VOUCHERS = "/expenses/vouchers/";
const OPEN = "/treasury/sessions/?status=open&limit=1&offset=0";

/** Today's box: 351,500 pounds and 20 dollars on hand. */
const BOX = { ...OPEN_SESSION, business_date: TODAY };

const APPROVED = {
  id: 5,
  number: 12,
  type: 1,
  type_name: "صيانة المباني",
  payee: "شركة النيل للصيانة",
  purpose: "صيانة مكيفات القاعات",
  expense_date: TODAY,
  currency: "SDG",
  amount: "150000.00",
  source: "cash",
  status: "approved",
  status_label: "مصدّق وبانتظار الصرف",
  version: 2,
  approval_reference: "ع/2026/14",
  approval_date: TODAY,
  approval_recorded_by: "المدير المالي",
  approval_recorded_at: `${TODAY}T09:00:00Z`,
  cancel_reason: "",
  cancelled_by: null,
  cancelled_at: null,
  created_by: "أمين الخزينة",
  created_at: `${TODAY}T08:00:00Z`,
  voucher_id: null,
  voucher_number: null,
  decisions: [],
};

const VOUCHER = {
  id: 2,
  number: 1,
  request: 5,
  request_number: 12,
  version: 2,
  type_name: "صيانة المباني",
  payee: "شركة النيل للصيانة",
  purpose: "صيانة مكيفات القاعات",
  currency: "SDG",
  amount: "150000.00",
  approval_reference: "ع/2026/14",
  session_id: 8,
  business_date: TODAY,
  note: "سُلّم للمندوب",
  paid_by: "أمين الخزينة",
  paid_at: `${TODAY}T10:00:00Z`,
};

const PAID = { ...APPROVED, status: "paid", status_label: "مدفوع", voucher_id: 2, voucher_number: 1 };

/** A server that keeps one approved request and pays it once, by its voucher. */
function office(request: unknown = APPROVED, box: unknown = BOX, permissions = KEEPER): FakeServer {
  let row = request;
  let paid: typeof VOUCHER | null = null;
  const server = serverFor(permissions);
  server.on("GET", OPEN, () => json(page(box ? [box] : [])));
  server.on("GET", REQUEST, () => json(row));
  server.on("POST", PAY, (call) => {
    const body = call.body as { note: string };
    paid = { ...VOUCHER, note: body.note };
    row = PAID;
    return json(paid, 201);
  });
  serveList(server, VOUCHERS, () => (paid ? [paid] : []));
  server.on("GET", `${VOUCHERS}2/`, () =>
    paid ? json(paid) : apiError(404, "NOT_FOUND", "غير موجود"),
  );
  return server;
}

const note = () => screen.getByRole("textbox", { name: new RegExp(`^${t("expenseRequests.note")}`) });
const submit = () => screen.queryByRole("button", { name: t("expenseRequests.paySubmit") });

describe("paying an approved request", () => {
  it("pays it from today's box, tidied, and lands on its voucher", async () => {
    const server = office();
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    const form = await screen.findByRole("form", { name: t("expenseRequests.pay") });
    expect(within(form).getByRole("note", { name: t("expenseRequests.available") })).toHaveTextContent(
      "351,500 ج.س",
    );
    await user.type(note(), "  سُلّم   للمندوب ");
    await user.click(within(form).getByRole("button", { name: t("expenseRequests.paySubmit") }));

    expect(await screen.findByText(t("expenseVouchers.paid"))).toBeVisible();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("سند الصرف 1");
    const [sent] = server.callsTo("POST", PAY).map((call) => call.body as Record<string, unknown>);
    expect(sent).toMatchObject({ version: 2, note: "سُلّم للمندوب" });
    expect(sent?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);

    const facts = screen.getByRole("region", { name: t("expenseVouchers.details") });
    expect(facts).toHaveTextContent("150,000 ج.س");
    expect(facts).toHaveTextContent("شركة النيل للصيانة");
    expect(facts).toHaveTextContent("ع/2026/14");
    expect(facts).toHaveTextContent("سُلّم للمندوب");
    expect(within(facts).getByRole("link", { name: "طلب الصرف 12" })).toHaveAttribute(
      "href",
      "/expenses/requests/5",
    );
    expect(within(facts).getByRole("link", { name: formatDate(TODAY) })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );

    // Back on the request, it is paid and points to its voucher, with nothing left to pay.
    await user.click(within(facts).getByRole("link", { name: "طلب الصرف 12" }));
    const paid = await screen.findByRole("region", { name: t("expenseRequest.paid") });
    expect(within(paid).getByRole("link", { name: "سند الصرف 1" })).toHaveAttribute(
      "href",
      "/expenses/vouchers/2",
    );
    expect(submit()).toBeNull();
  });

  it("does not offer to pay what the box cannot cover in the request's currency", async () => {
    const server = office({ ...APPROVED, currency: "USD", amount: "20.01" });
    renderApp("/expenses/requests/5");

    const form = await screen.findByRole("form", { name: t("expenseRequests.pay") });
    expect(within(form).getByRole("note", { name: t("expenseRequests.available") })).toHaveTextContent(
      "20 دولار",
    );
    expect(within(form).getByText(t("expenseRequests.payShort"))).toBeVisible();
    expect(submit()).toBeNull();
    // Nothing can be sent, so nothing asks to be written.
    expect(within(form).queryByRole("textbox")).toBeNull();
    expect(server.callsTo("POST", PAY)).toHaveLength(0);
  });

  it("pays exactly what the box holds", async () => {
    office({ ...APPROVED, currency: "USD", amount: "20.00" });
    renderApp("/expenses/requests/5");

    await screen.findByRole("form", { name: t("expenseRequests.pay") });
    expect(screen.queryByText(t("expenseRequests.payShort"))).toBeNull();
    expect(submit()).toBeVisible();
  });

  it("pays out of a box opened the day before and still open", async () => {
    office(APPROVED, { ...BOX, business_date: dayAfter(-1) });
    renderApp("/expenses/requests/5");

    expect(await screen.findByRole("form", { name: t("expenseRequests.pay") })).toBeVisible();
    expect(screen.queryByText(t("expenseRequests.payNoBox"))).toBeNull();
  });

  it("says so when no box is open", async () => {
    office(APPROVED, null);
    renderApp("/expenses/requests/5");

    const word = await screen.findByText(t("expenseRequests.payNoBox"));
    expect(within(word).getByRole("link", { name: t("cash.title") })).toHaveAttribute("href", "/treasury");
    expect(screen.queryByRole("form", { name: t("expenseRequests.pay") })).toBeNull();
    expect(submit()).toBeNull();
  });

  it("refuses a long note before sending", async () => {
    const server = office();
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseRequests.note")}`) }));
    await user.paste("م".repeat(501));
    await user.click(submit() as HTMLElement);

    expect(await screen.findByText(t("expenseRequests.noteTooLong"))).toBeVisible();
    expect(server.callsTo("POST", PAY)).toHaveLength(0);

    await user.clear(note());
    await user.paste("م".repeat(500));
    await user.click(submit() as HTMLElement);
    expect(await screen.findByText(t("expenseVouchers.paid"))).toBeVisible();
  });

  it("shows the server's word when the box no longer covers it", async () => {
    const server = office();
    server.on("POST", PAY, () =>
      apiError(409, "CASH_SHORT", "المتاح في الخزينة بعملة SDG 100.00، ولا يكفي لإخراج 150000.00."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("button", { name: t("expenseRequests.paySubmit") }));

    expect(await screen.findByText(/ولا يكفي لإخراج/)).toBeVisible();
  });

  it("points to the voucher when someone paid the request meanwhile", async () => {
    const server = office();
    server.on("POST", PAY, () =>
      json(
        {
          code: "EXPENSE_REQUEST_PAID",
          message: "صُرف طلب الصرف 12 من قبل بسند الصرف 1.",
          field_errors: {},
          current_state: { voucher_id: 2, voucher_number: 1 },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("button", { name: t("expenseRequests.paySubmit") }));

    expect(await screen.findByText(/من قبل بسند الصرف/)).toBeVisible();
    expect(screen.getByRole("link", { name: t("expenseVouchers.see") })).toHaveAttribute(
      "href",
      "/expenses/vouchers/2",
    );
  });

  it("offers to see the request again when it changed since it was opened", async () => {
    const server = office();
    server.on("POST", PAY, () =>
      apiError(409, "EXPENSE_REQUEST_CHANGED", "تغيّر الطلب منذ فتحه."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("button", { name: t("expenseRequests.paySubmit") }));

    expect(await screen.findByText("تغيّر الطلب منذ فتحه.")).toBeVisible();
    const before = server.callsTo("GET", REQUEST).length;
    await user.click(screen.getByRole("button", { name: t("expenseRequests.seeNow") }));
    await expect.poll(() => server.callsTo("GET", REQUEST).length).toBeGreaterThan(before);
  });

  it("checks a lost answer with the same key instead of paying twice", async () => {
    const server = office();
    let tries = 0;
    server.on("POST", PAY, (call) => {
      if (tries++ === 0) {
        return apiError(502, "BAD_GATEWAY", "تعذّر الوصول");
      }
      return json({ ...VOUCHER, note: (call.body as { note: string }).note }, 201);
    });
    server.on("GET", `${VOUCHERS}2/`, () => json(VOUCHER));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseRequests.note")}`) }), "للمندوب");
    await user.click(submit() as HTMLElement);

    expect(await screen.findByText(t("attempt.lost"))).toBeVisible();
    expect(note()).toBeDisabled();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("expenseVouchers.paid"))).toBeVisible();
    const [first, second] = server.callsTo("POST", PAY).map((call) => call.body);
    expect(second).toEqual(first);
  });

  it("is not offered for a request waiting for its approval", async () => {
    office({ ...APPROVED, status: "awaiting_approval", approval_reference: "", approval_date: null });
    renderApp("/expenses/requests/5");

    await screen.findByRole("region", { name: t("expenseRequests.details") });
    expect(screen.queryByRole("form", { name: t("expenseRequests.pay") })).toBeNull();
  });
});

describe("expense vouchers", () => {
  it("are listed from the expenses page, each leading to its voucher", async () => {
    const server = serverFor(KEEPER);
    serveList(server, VOUCHERS, [VOUCHER]);
    server.on("GET", `${VOUCHERS}2/`, () => json(VOUCHER));
    const user = userEvent.setup();
    renderApp("/expenses");

    await user.click(await screen.findByRole("link", { name: t("expenseVouchers.title") }));

    const list = await screen.findByRole("list", { name: t("expenseVouchers.list") });
    expect(list).toHaveTextContent("سند الصرف 1");
    expect(list).toHaveTextContent("150,000 ج.س");
    expect(list).toHaveTextContent("شركة النيل للصيانة · صيانة المباني");
    await user.click(within(list).getByRole("link"));

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("سند الصرف 1");
    expect(screen.queryByText(t("expenseVouchers.paid"))).toBeNull();
  });

  it("says when nothing has been paid", async () => {
    const server = serverFor(KEEPER);
    serveList(server, VOUCHERS, []);
    renderApp("/expenses/vouchers");

    expect(await screen.findByText(t("expenseVouchers.none"))).toBeVisible();
  });

  it("names a voucher that is not there", async () => {
    const server = serverFor(KEEPER);
    server.on("GET", `${VOUCHERS}9/`, () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/expenses/vouchers/9");

    expect(await screen.findByText(t("expenseVouchers.notFound"))).toBeVisible();
  });

  it("leaves out the note when there is none, and links the day only for who reads the box", async () => {
    const server = serverFor(["expenses.spend"]);
    server.on("GET", `${VOUCHERS}2/`, () => json({ ...VOUCHER, note: "" }));
    renderApp("/expenses/vouchers/2");

    const facts = await screen.findByRole("region", { name: t("expenseVouchers.details") });
    expect(within(facts).queryByText(t("expenseRequests.note"))).toBeNull();
    const day = within(facts).getByText(t("expenseVouchers.day")).nextSibling as HTMLElement;
    expect(day).toHaveTextContent(formatDate(TODAY));
    expect(within(day).queryByRole("link")).toBeNull();
  });

  it("are named in the day's box by what they are", async () => {
    const server = serverFor(KEEPER);
    server.on("GET", "/treasury/sessions/8/", () => json(BOX));
    serveList(server, "/treasury/transfers/", [], "session=8");
    serveList(
      server,
      "/treasury/movements/",
      [{ ...MOVEMENT, id: 52, document_type: "expenses.expensevoucher", document_id: 2, direction: "out", direction_label: "خارج" }],
      "session=8",
    );
    renderApp("/treasury/sessions/8");

    const ledger = await screen.findByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(`${t("ledger.expenseVoucher")} · خارج`);
  });
});
