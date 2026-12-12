import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const DEAN = ["expenses.decide"];
const MANAGER = ["treasury.read", "treasury.keep", "expenses.spend", "expenses.types", "expenses.approve"];
const KEEPER = ["treasury.read", "treasury.keep", "expenses.spend"];

const REQUESTS = "/expenses/requests/";
const AT = `${REQUESTS}5/`;
const TODAY = dayAfter(0);

type Row = Record<string, unknown> & { status: string; version: number; decisions: unknown[] };

function request(overrides: Partial<Row> = {}): Row {
  return {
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
    status: "awaiting_approval",
    status_label: "بانتظار التصديق",
    version: 1,
    approval_reference: "",
    approval_date: null,
    approval_recorded_by: null,
    approval_recorded_at: null,
    cancel_reason: "",
    cancelled_by: null,
    cancelled_at: null,
    created_by: "أمين الخزينة",
    created_at: `${TODAY}T08:00:00Z`,
    voucher_id: null,
    voucher_number: null,
    decisions: [],
    ...overrides,
  };
}

function decision(kind: string, reason = "", version = 1, number = 3) {
  return {
    id: number,
    number,
    reference: `DA-${String(number).padStart(5, "0")}`,
    version,
    decision: kind,
    decision_label: kind,
    reason,
    payee: "شركة النيل للصيانة",
    purpose: "صيانة مكيفات القاعات",
    expense_date: TODAY,
    currency: "SDG",
    amount: "150000.00",
    decided_by: "العميد",
    decided_at: `${TODAY}T09:00:00Z`,
  };
}

/** A server that keeps one request and decides on it as the API does. */
function office(permissions: string[], start: Row = request()): FakeServer {
  let row = start;
  const server = serverFor(permissions);
  serveList(server, REQUESTS, () => [row]);
  serveList(server, REQUESTS, () => [row].filter((one) => one.status === "awaiting_approval"), "status=awaiting_approval");
  server.on("GET", AT, () => json(row));
  server.on("POST", `${AT}decision/`, (call) => {
    const body = call.body as { decision: string; reason: string };
    const made = decision(body.decision, body.reason, row.version);
    row = request({
      ...row,
      status: body.decision,
      decisions: [made, ...row.decisions],
      ...(body.decision === "approved"
        ? {
            approval_reference: made.reference,
            approval_date: TODAY,
            approval_recorded_by: "العميد",
            approval_recorded_at: `${TODAY}T09:00:00Z`,
          }
        : {}),
    });
    return json(row);
  });
  return server;
}

const choose = (word: string) => screen.findByRole("radio", { name: word });
const decide = (word: string) => screen.getByRole("button", { name: word });

describe("the dean's account", () => {
  it("offers the dean what is asked to be paid, and nothing to prepare", async () => {
    office(DEAN);
    renderApp("/expenses");

    expect(await screen.findByRole("link", { name: t("expenseRequests.title") })).toBeVisible();
    expect(screen.getByRole("link", { name: t("expenseVouchers.title") })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("expenseRequests.new") })).toBeNull();
    expect(screen.queryByRole("link", { name: t("expenseTypes.title") })).toBeNull();
  });

  it("lists what waits for the dean first, without a button to prepare one", async () => {
    office(DEAN);
    renderApp("/expenses/requests");

    const list = await screen.findByRole("list", { name: t("expenseRequests.list") });
    expect(within(list).getByText(/شركة النيل للصيانة/)).toBeVisible();
    expect(screen.getByRole("combobox", { name: t("expenseRequests.shown") })).toHaveValue("awaiting_approval");
    expect(screen.queryByRole("link", { name: t("expenseRequests.new") })).toBeNull();
  });

  it("approves the version shown, and the decision's number becomes the reference", async () => {
    const server = office(DEAN, request({ version: 2 }));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await choose(t("deanDecision.approved")));
    expect(screen.queryByRole("textbox", { name: new RegExp(t("deanDecision.reason")) })).toBeNull();
    await user.click(decide(t("deanDecision.submitApproved")));

    const history = await screen.findByRole("region", { name: t("deanDecision.history") });
    expect(history).toHaveTextContent("DA-00003");
    expect(screen.getByText(t("expenseRequest.approved"))).toBeVisible();
    const [sent] = server.callsTo("POST", `${AT}decision/`);
    expect(sent?.body).toMatchObject({ version: 2, decision: "approved", reason: "" });
    expect(screen.queryByRole("button", { name: t("deanDecision.submitApproved") })).toBeNull();
  });

  it("returns for changes only with a reason, sent tidied", async () => {
    const server = office(DEAN);
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await choose(t("deanDecision.returned")));
    await user.click(decide(t("deanDecision.submitReturned")));
    expect(await screen.findByText(t("deanDecision.reasonRequired"))).toBeVisible();
    expect(server.callsTo("POST", `${AT}decision/`)).toHaveLength(0);

    await user.type(screen.getByRole("textbox", { name: new RegExp(t("deanDecision.reason")) }), "  أرفقوا   عرض سعر ");
    await user.click(decide(t("deanDecision.submitReturned")));

    expect(await screen.findByText(/أعاد العميد الطلب للتعديل: أرفقوا عرض سعر/)).toBeVisible();
    const [sent] = server.callsTo("POST", `${AT}decision/`);
    expect(sent?.body).toMatchObject({ decision: "returned", reason: "أرفقوا عرض سعر" });
  });

  it("warns that a rejection is final before it is sent", async () => {
    office(DEAN);
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await choose(t("deanDecision.rejected")));
    expect(screen.getByText(t("deanDecision.rejectFinal"))).toBeVisible();
    await user.type(screen.getByRole("textbox", { name: new RegExp(t("deanDecision.reason")) }), "خارج الميزانية");
    await user.click(decide(t("deanDecision.submitRejected")));

    expect(await screen.findByText(t("deanDecision.rejectedNotice"))).toBeVisible();
  });

  it("asks for a decision before sending one", async () => {
    const server = office(DEAN);
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await screen.findByRole("region", { name: t("expenseRequests.details") });
    await user.click(decide(t("deanDecision.submit")));

    expect(await screen.findByText(t("deanDecision.choose"))).toBeVisible();
    expect(server.callsTo("POST", `${AT}decision/`)).toHaveLength(0);
  });

  it("checks a lost answer with the same decision and key", async () => {
    const server = office(DEAN);
    let tries = 0;
    server.on("POST", `${AT}decision/`, () =>
      tries++ === 0
        ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول")
        : json(request({ status: "approved", approval_reference: "DA-00003", decisions: [decision("approved")] })),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await choose(t("deanDecision.approved")));
    await user.click(decide(t("deanDecision.submitApproved")));
    expect(await screen.findByText(t("deanDecision.lost"))).toBeVisible();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByRole("region", { name: t("deanDecision.history") })).toBeVisible();
    const [first, second] = server.callsTo("POST", `${AT}decision/`).map((call) => call.body);
    expect(second).toEqual(first);
  });

  it("offers to read the request again when it changed since the dean opened it", async () => {
    const server = office(DEAN);
    server.on("POST", `${AT}decision/`, () =>
      apiError(409, "EXPENSE_REQUEST_CHANGED", "تغيّر طلب الصرف 12 بعد أن فتحته: هو الآن في نسخته 2."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await choose(t("deanDecision.approved")));
    await user.click(decide(t("deanDecision.submitApproved")));

    expect(await screen.findByText(/هو الآن في نسخته 2/)).toBeVisible();
    expect(screen.getByRole("button", { name: t("expenseRequests.seeNow") })).toBeVisible();
  });

  it("shows the dean an approved request without paying, changing or the box", async () => {
    const server = office(DEAN, request({ status: "approved", approval_reference: "DA-00003", decisions: [decision("approved")] }));
    renderApp("/expenses/requests/5");

    expect(await screen.findByText(t("expenseRequests.waitsForPayment"))).toBeVisible();
    expect(screen.queryByRole("link", { name: t("expenseRequests.change") })).toBeNull();
    expect(screen.queryByRole("region", { name: t("expenseRequests.pay") })).toBeNull();
    expect(server.calls.some((call) => call.path.startsWith("/treasury/"))).toBe(false);
  });
});

describe("finance and the dean's decisions", () => {
  it("shows a returned request with the dean's reason, to change or cancel", async () => {
    office(MANAGER, request({ status: "returned", decisions: [decision("returned", "أرفقوا عرض سعر")] }));
    renderApp("/expenses/requests/5");

    expect(await screen.findByText(/أعاد العميد الطلب للتعديل: أرفقوا عرض سعر/)).toBeVisible();
    expect(screen.getByRole("link", { name: t("expenseRequests.change") })).toBeVisible();
    expect(screen.getByRole("button", { name: t("expenseRequests.cancel") })).toBeVisible();
    expect(screen.queryByRole("button", { name: t("deanDecision.submit") })).toBeNull();
  });

  it("shows a rejected request as final, with nothing to change", async () => {
    office(KEEPER, request({ status: "rejected", decisions: [decision("rejected", "خارج الميزانية")] }));
    renderApp("/expenses/requests/5");

    expect(await screen.findByText(t("deanDecision.rejectedNotice"))).toBeVisible();
    const history = screen.getByRole("region", { name: t("deanDecision.history") });
    expect(history).toHaveTextContent("خارج الميزانية");
    expect(screen.queryByRole("link", { name: t("expenseRequests.change") })).toBeNull();
  });

  it("does not offer the decision to finance", async () => {
    office(MANAGER);
    renderApp("/expenses/requests/5");

    await screen.findByRole("region", { name: t("expenseRequests.details") });
    expect(screen.queryByRole("radio", { name: t("deanDecision.approved") })).toBeNull();
    expect(screen.getByRole("button", { name: t("expenseRequests.approvalSubmit") })).toBeVisible();
  });
});
