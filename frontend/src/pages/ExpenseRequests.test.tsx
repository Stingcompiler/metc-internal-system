import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { Call, FakeServer } from "../test/server";
import { CURRENCIES } from "../test/treasury";

const MANAGER = [
  "treasury.read",
  "treasury.keep",
  "expenses.spend",
  "expenses.types",
  "expenses.approve",
];
const KEEPER = ["treasury.read", "treasury.keep", "expenses.spend"];

const REQUESTS = "/expenses/requests/";
const TODAY = dayAfter(0);

const KINDS = [
  { id: 1, name: "صيانة المباني", is_active: true, created_by: "المدير المالي", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "وقود", is_active: true, created_by: "المدير المالي", created_at: "2026-12-01T09:00:00Z" },
  { id: 3, name: "قديم", is_active: false, created_by: "المدير المالي", created_at: "2026-12-01T09:00:00Z" },
];

type Row = Record<string, unknown> & { id: number; status: string; version: number };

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

const APPROVED = {
  status: "approved",
  approval_reference: "ع/2026/14",
  approval_date: TODAY,
  approval_recorded_by: "المدير المالي",
  approval_recorded_at: `${TODAY}T09:00:00Z`,
};

/** A server that keeps one request as the API does: written, changed, approved and cancelled. */
function office(permissions = MANAGER, start: Row | null = request(), kinds = KINDS): FakeServer {
  let row = start;
  const server = serverFor(permissions);
  server.on("GET", "/expenses/types/", () => json(kinds));
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  const rows = () => (row ? [row] : []);
  serveList(server, REQUESTS, rows);
  serveList(server, REQUESTS, () => rows().filter((one) => one.status === "awaiting_approval"), "status=awaiting_approval");
  serveList(server, REQUESTS, () => rows().filter((one) => one.status === "approved"), "status=approved");
  server.on("POST", REQUESTS, (call) => {
    const body = call.body as Record<string, unknown>;
    row = request({ ...body, type_name: kinds.find((kind) => kind.id === body.type)?.name });
    return json(row, 201);
  });
  for (const id of [5]) {
    const at = `${REQUESTS}${id}/`;
    server.on("GET", at, () => (row ? json(row) : apiError(404, "NOT_FOUND", "غير موجود")));
    server.on("PATCH", at, (call) => {
      const body = call.body as Record<string, unknown>;
      row = request({ ...row, ...body, status: "awaiting_approval", version: (row?.version ?? 1) + 1, approval_reference: "", approval_date: null });
      return json(row);
    });
    server.on("POST", `${at}approval/`, (call) => {
      const body = call.body as { reference: string; approved_on: string };
      row = request({ ...row, ...APPROVED, approval_reference: body.reference, approval_date: body.approved_on });
      return json(row);
    });
    server.on("POST", `${at}cancel/`, (call) => {
      const body = call.body as { reason: string };
      row = request({ ...row, status: "cancelled", cancel_reason: body.reason, cancelled_by: "المدير المالي", cancelled_at: `${TODAY}T10:00:00Z` });
      return json(row);
    });
  }
  return server;
}

const textbox = (name: string) => screen.getByRole("textbox", { name: new RegExp(`^${name}`) });
const bodies = (calls: Call[]) => calls.map((call) => call.body as Record<string, unknown>);

async function fillRequest(user: ReturnType<typeof userEvent.setup>, values: Record<string, string>) {
  await user.selectOptions(await screen.findByRole("combobox", { name: t("expenseRequests.type") }), values.type ?? "1");
  for (const [label, value] of Object.entries(values)) {
    if (label !== "type" && value) {
      // Pasted, not typed key by key: the limits are hundreds of letters long.
      await user.click(textbox(label));
      await user.paste(value);
    }
  }
}

describe("expense requests", () => {
  it("are reached from the expenses page, waiting ones first", async () => {
    const server = office(KEEPER);
    const user = userEvent.setup();
    renderApp("/expenses");

    await user.click(await screen.findByRole("link", { name: t("expenseRequests.title") }));

    const list = await screen.findByRole("list", { name: t("expenseRequests.list") });
    expect(within(list).getByRole("link")).toHaveTextContent("طلب الصرف 12");
    expect(list).toHaveTextContent(t("expenseRequest.awaiting_approval"));
    expect(list).toHaveTextContent("شركة النيل للصيانة · صيانة المباني");

    await user.selectOptions(screen.getByRole("combobox", { name: t("expenseRequests.shown") }), "approved");
    expect(await screen.findByText(t("expenseRequests.none"))).toBeVisible();
    expect(server.calls.some((call) => call.path.includes("status=approved"))).toBe(true);
  });

  it("writes a new request, tidied, under a kind in use", async () => {
    const server = office(KEEPER, null);
    const user = userEvent.setup();
    renderApp("/expenses/requests/new");

    const kinds = await screen.findByRole("combobox", { name: t("expenseRequests.type") });
    expect(within(kinds).queryByRole("option", { name: "قديم" })).toBeNull();
    await fillRequest(user, {
      [t("expenseRequests.payee")]: "  شركة   النيل ",
      [t("expenseRequests.purpose")]: " صيانة  المكيفات ",
      [t("expenseRequests.amount")]: "150000",
    });
    await user.click(screen.getByRole("button", { name: t("expenseRequests.submit") }));

    expect(await screen.findByText(t("expenseRequests.written"))).toBeVisible();
    const [sent] = bodies(server.callsTo("POST", REQUESTS));
    expect(sent).toMatchObject({
      type: 1,
      payee: "شركة النيل",
      purpose: "صيانة المكيفات",
      expense_date: TODAY,
      currency: "SDG",
      amount: "150000.00",
      source: "cash",
    });
    expect(String(sent?.attempt_key)).toMatch(/^[0-9a-f-]{36}$/);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("طلب الصرف 12");
  });

  it("stops saying a request waits for approval once the approval is recorded", async () => {
    office(MANAGER, null);
    const user = userEvent.setup();
    renderApp("/expenses/requests/new");

    await fillRequest(user, {
      [t("expenseRequests.payee")]: "شركة",
      [t("expenseRequests.purpose")]: "صيانة",
      [t("expenseRequests.amount")]: "100",
    });
    await user.click(screen.getByRole("button", { name: t("expenseRequests.submit") }));
    expect(await screen.findByText(t("expenseRequests.written"))).toBeVisible();
    await user.type(textbox(t("expenseRequests.reference")), "ع/1");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.approvalSubmit") }));

    expect(await screen.findByText(t("expenseRequest.approved"))).toBeVisible();
    expect(screen.queryByText(t("expenseRequests.written"))).toBeNull();
  });

  it("refuses what the server would refuse, before sending", async () => {
    const server = office(KEEPER, null);
    const user = userEvent.setup();
    renderApp("/expenses/requests/new");
    await screen.findByRole("combobox", { name: t("expenseRequests.type") });
    const save = screen.getByRole("button", { name: t("expenseRequests.submit") });

    await user.click(save);
    expect(screen.getByText(t("expenseRequests.typeRequired"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.payeeRequired"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.purposeRequired"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.amountInvalid"))).toBeVisible();

    await fillRequest(user, {
      [t("expenseRequests.payee")]: "س".repeat(161),
      [t("expenseRequests.purpose")]: "ب".repeat(501),
      [t("expenseRequests.amount")]: "0",
    });
    fireEvent.change(screen.getByLabelText(t("expenseRequests.expenseDate")), {
      target: { value: dayAfter(1) },
    });
    await user.click(save);
    expect(screen.getByText(t("expenseRequests.payeeTooLong"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.purposeTooLong"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.amountInvalid"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.dateInvalid"))).toBeVisible();
    expect(server.callsTo("POST", REQUESTS)).toHaveLength(0);

    await user.clear(textbox(t("expenseRequests.payee")));
    await user.click(textbox(t("expenseRequests.payee")));
    await user.paste("س".repeat(160));
    await user.clear(textbox(t("expenseRequests.purpose")));
    await user.click(textbox(t("expenseRequests.purpose")));
    await user.paste("ب".repeat(500));
    await user.clear(textbox(t("expenseRequests.amount")));
    await user.type(textbox(t("expenseRequests.amount")), "0.01");
    fireEvent.change(screen.getByLabelText(t("expenseRequests.expenseDate")), {
      target: { value: TODAY },
    });
    await user.click(save);
    expect(await screen.findByText(t("expenseRequests.written"))).toBeVisible();
    expect(server.callsTo("POST", REQUESTS)).toHaveLength(1);
  });

  it("says so when no kind is in use", async () => {
    office(KEEPER, null, [KINDS[2]!]);
    renderApp("/expenses/requests/new");

    expect(await screen.findByText(t("expenseRequests.noKinds"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("expenseRequests.submit") })).toBeNull();
  });

  it("shows the server's word when it refuses the request", async () => {
    const server = office(KEEPER, null);
    server.on("POST", REQUESTS, () =>
      apiError(409, "EXPENSE_TYPE_INACTIVE", "نوع المصروف «وقود» موقوف الاستعمال."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/new");

    await fillRequest(user, {
      type: "2",
      [t("expenseRequests.payee")]: "محطة",
      [t("expenseRequests.purpose")]: "وقود المولد",
      [t("expenseRequests.amount")]: "5000",
    });
    await user.click(screen.getByRole("button", { name: t("expenseRequests.submit") }));

    expect(await screen.findByText("نوع المصروف «وقود» موقوف الاستعمال.")).toBeVisible();
  });

  it("checks a lost answer with the same request and key instead of writing a second", async () => {
    const server = office(KEEPER, null);
    let tries = 0;
    server.on("POST", REQUESTS, () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(request(), 201),
    );
    server.on("GET", `${REQUESTS}5/`, () => json(request()));
    const user = userEvent.setup();
    renderApp("/expenses/requests/new");

    await fillRequest(user, {
      [t("expenseRequests.payee")]: "شركة",
      [t("expenseRequests.purpose")]: "صيانة",
      [t("expenseRequests.amount")]: "100",
    });
    await user.click(screen.getByRole("button", { name: t("expenseRequests.submit") }));

    expect(await screen.findByText(t("attempt.lost"))).toBeVisible();
    expect(textbox(t("expenseRequests.payee"))).toBeDisabled();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("expenseRequests.written"))).toBeVisible();
    const [first, second] = bodies(server.callsTo("POST", REQUESTS));
    expect(second).toEqual(first);
  });
});

describe("one expense request", () => {
  it("shows what it pays, to whom, and who prepared it", async () => {
    office(KEEPER);
    renderApp("/expenses/requests/5");

    const facts = await screen.findByRole("region", { name: t("expenseRequests.details") });
    expect(facts).toHaveTextContent("شركة النيل للصيانة");
    expect(facts).toHaveTextContent("صيانة مكيفات القاعات");
    expect(facts).toHaveTextContent(t("expenseRequests.sourceCash"));
    expect(facts).toHaveTextContent("أمين الخزينة");
    expect(screen.getByText(t("expenseRequest.awaiting_approval"))).toBeVisible();
  });

  it("lets the finance manager record the paper approval for the version shown", async () => {
    const server = office(MANAGER, request({ version: 3 }));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseRequests.reference")}`) }), "  ع/2026/14 ");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.approvalSubmit") }));

    const approval = await screen.findByRole("region", { name: t("expenseRequests.approvalRecorded") });
    expect(approval).toHaveTextContent("ع/2026/14");
    expect(approval).toHaveTextContent("المدير المالي");
    expect(screen.getByText(t("expenseRequest.approved"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.waitsForPayment"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("expenseRequests.approvalSubmit") })).toBeNull();
    const [sent] = bodies(server.callsTo("POST", `${REQUESTS}5/approval/`));
    expect(sent).toMatchObject({ version: 3, reference: "ع/2026/14", approved_on: TODAY });
  });

  it("refuses an approval without its reference or before the request, before sending", async () => {
    const server = office(MANAGER, request({ created_at: `${TODAY}T08:00:00Z` }));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");
    const record = await screen.findByRole("button", { name: t("expenseRequests.approvalSubmit") });

    await user.click(record);
    expect(screen.getByText(t("expenseRequests.referenceRequired"))).toBeVisible();

    await user.click(textbox(t("expenseRequests.reference")));
    await user.paste("م".repeat(121));
    fireEvent.change(screen.getByLabelText(t("expenseRequests.approvedOn")), {
      target: { value: dayAfter(-1) },
    });
    await user.click(record);
    expect(screen.getByText(t("expenseRequests.referenceTooLong"))).toBeVisible();
    expect(screen.getByText(t("expenseRequests.approvedOnBefore"))).toBeVisible();

    fireEvent.change(screen.getByLabelText(t("expenseRequests.approvedOn")), {
      target: { value: dayAfter(1) },
    });
    await user.click(record);
    expect(screen.getByText(t("expenseRequests.approvedOnFuture"))).toBeVisible();
    expect(server.callsTo("POST", `${REQUESTS}5/approval/`)).toHaveLength(0);
  });

  it("offers to see the request again when it changed since it was opened", async () => {
    const server = office();
    server.on("POST", `${REQUESTS}5/approval/`, () =>
      apiError(409, "EXPENSE_REQUEST_CHANGED", "تغيّر طلب الصرف 12 بعد أن فتحته: هو الآن في نسخته 2."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseRequests.reference")}`) }), "ع/1");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.approvalSubmit") }));

    expect(await screen.findByText(/هو الآن في نسخته 2/)).toBeVisible();
    const reads = server.callsTo("GET", `${REQUESTS}5/`).length;
    await user.click(screen.getByRole("button", { name: t("expenseRequests.seeNow") }));
    await expect.poll(() => server.callsTo("GET", `${REQUESTS}5/`).length).toBeGreaterThan(reads);
  });

  it("leaves the approval and the cancelling to the finance manager", async () => {
    office(KEEPER);
    renderApp("/expenses/requests/5");

    expect(await screen.findByText(t("expenseRequests.approvalByManager"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("expenseRequests.approvalSubmit") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("expenseRequests.cancel") })).toBeNull();
    expect(screen.getByRole("link", { name: t("expenseRequests.change") })).toBeVisible();
  });

  it("changes an approved request as a new version, warning that the approval goes", async () => {
    const server = office(KEEPER, request(APPROVED));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("link", { name: t("expenseRequests.change") }));
    expect(await screen.findByText(t("expenseRequests.changeVoidsApproval"))).toBeVisible();
    const amount = textbox(t("expenseRequests.amount"));
    await user.clear(amount);
    await user.type(amount, "160000");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.changeSubmit") }));

    expect(await screen.findByText(t("expenseRequests.changed"))).toBeVisible();
    expect(screen.getByText(t("expenseRequest.awaiting_approval"))).toBeVisible();
    expect(screen.queryByRole("region", { name: t("expenseRequests.approvalRecorded") })).toBeNull();
    const [sent] = bodies(server.callsTo("PATCH", `${REQUESTS}5/`));
    expect(sent).toMatchObject({ version: 1, amount: "160000.00", type: 1, payee: "شركة النيل للصيانة" });
  });

  it("keeps a stopped kind the request already has among the choices", async () => {
    office(KEEPER, request({ type: 3, type_name: "قديم" }));
    renderApp("/expenses/requests/5/edit");

    const kinds = await screen.findByRole("combobox", { name: t("expenseRequests.type") });
    expect(kinds).toHaveValue("3");
    expect(within(kinds).getByRole("option", { name: "وقود" })).toBeInTheDocument();
  });

  it("tells a change made on an old version where the request now stands", async () => {
    const server = office(KEEPER);
    server.on("PATCH", `${REQUESTS}5/`, () =>
      apiError(409, "EXPENSE_REQUEST_CHANGED", "تغيّر طلب الصرف 12 بعد أن فتحته: هو الآن في نسخته 3."),
    );
    const user = userEvent.setup();
    renderApp("/expenses/requests/5/edit");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseRequests.payee")}`) }), " وشركاه");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.changeSubmit") }));

    expect(await screen.findByText(/هو الآن في نسخته 3/)).toBeVisible();
    expect(screen.getByRole("link", { name: t("expenseRequests.seeNow") })).toHaveAttribute("href", "/expenses/requests/5");
  });

  it("is cancelled by the finance manager with its reason, and then stays as it was", async () => {
    const server = office(MANAGER, request(APPROVED));
    const user = userEvent.setup();
    renderApp("/expenses/requests/5");

    await user.click(await screen.findByRole("button", { name: t("expenseRequests.cancel") }));
    await user.click(screen.getByRole("button", { name: t("expenseRequests.cancelSubmit") }));
    expect(screen.getByText(t("expenseRequests.reasonRequired"))).toBeVisible();
    expect(server.callsTo("POST", `${REQUESTS}5/cancel/`)).toHaveLength(0);

    await user.type(textbox(t("expenseRequests.reason")), "  أُجّلت   الصيانة ");
    await user.click(screen.getByRole("button", { name: t("expenseRequests.cancelSubmit") }));

    const cancelled = await screen.findByRole("region", { name: t("expenseRequest.cancelled") });
    expect(cancelled).toHaveTextContent("أُجّلت الصيانة");
    expect(screen.getByRole("region", { name: t("expenseRequests.approvalRecorded") })).toHaveTextContent("ع/2026/14");
    expect(screen.queryByRole("link", { name: t("expenseRequests.change") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("expenseRequests.cancel") })).toBeNull();
    expect(bodies(server.callsTo("POST", `${REQUESTS}5/cancel/`))[0]).toMatchObject({ reason: "أُجّلت الصيانة" });
  });

  it("is not changed once cancelled", async () => {
    office(KEEPER, request({ status: "cancelled", cancel_reason: "أُجّلت", cancelled_by: "المدير المالي", cancelled_at: `${TODAY}T10:00:00Z` }));
    renderApp("/expenses/requests/5/edit");

    expect(await screen.findByText(t("expenseRequests.closed"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("expenseRequests.changeSubmit") })).toBeNull();
  });

  it("names a request that is not there", async () => {
    office(KEEPER, null);
    renderApp("/expenses/requests/5");

    expect(await screen.findByText(t("expenseRequests.notFound"))).toBeVisible();
  });
});
