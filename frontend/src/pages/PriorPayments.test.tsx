import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { STATEMENT, STUDENT } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const READER = ["students.read"];
const FINANCE_MANAGER = ["students.read", "payments.collect", "payments.prior"];
const FORM = "/students/3/enrollments/9/prior-payment";
const PRIOR = "/payments/prior-payments/";
const OF_FILE = `${PRIOR}?enrollment=9`;

const AWAITING = {
  id: 5,
  enrollment_id: 9,
  student: { id: 3, system_no: "IT-00001", university_no: "", name_ar: "منى أحمد علي" },
  program: "علوم الحاسوب",
  currency: "SDG",
  amount: "150000.00",
  reference: "إيصال ورقي 4471",
  status: "awaiting",
  status_label: "بانتظار اعتماد المدير المالي",
  recorded_by: "مسجلة القسم",
  recorded_at: "2026-12-10T08:00:00Z",
  decided_by: null,
  decided_at: null,
  decision_note: "",
  due_now: "200000.00",
};
const REJECTED = {
  ...AWAITING,
  id: 4,
  status: "rejected",
  decided_by: "المدير المالي",
  decided_at: "2026-12-10T09:00:00Z",
  decision_note: "الإيصال لطالب آخر",
  due_now: null,
};
const APPROVED = { ...REJECTED, id: 6, status: "approved", decision_note: "" };

function listing(rows: unknown[]) {
  return { count: rows.length, next: null, previous: null, results: rows };
}

function file(permissions: string[], recorded: unknown[] = []): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(STUDENT));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(STATEMENT));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  server.on("GET", OF_FILE, () => json(listing(recorded)));
  return server;
}

const onFile = () => screen.findByRole("region", { name: t("prior.onFile") });

describe("a payment before the system, on the file", () => {
  it("is offered to whoever writes the file while none stands, and not to a reader", async () => {
    file(REGISTRAR);
    const { unmount } = renderApp("/students/3");
    expect(
      await within(await onFile()).findByRole("link", { name: t("prior.title") }),
    ).toHaveAttribute("href", FORM);
    unmount();

    file(READER);
    renderApp("/students/3");
    expect(await screen.findByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeVisible();
    await screen.findByRole("heading", { name: t("enrollment.permits") });
    expect(screen.queryByRole("region", { name: t("prior.onFile") })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("prior.title") })).not.toBeInTheDocument();
  });

  it("shows one awaiting its decision to both, and offers no second", async () => {
    file(REGISTRAR, [AWAITING]);
    const { unmount } = renderApp("/students/3");
    const section = await onFile();
    expect(within(section).getByText(t("priorPayment.awaiting"))).toBeVisible();
    expect(within(section).getByText("إيصال ورقي 4471")).toBeVisible();
    expect(within(section).getByText(/150,000/)).toBeVisible();
    expect(within(section).queryByRole("link", { name: t("prior.title") })).not.toBeInTheDocument();
    unmount();

    file(READER, [APPROVED]);
    renderApp("/students/3");
    const read = await onFile();
    expect(within(read).getByText(t("priorPayment.approved"))).toBeVisible();
    expect(within(read).getByText(t("prior.notRevenue"))).toBeVisible();
  });

  it("shows why one was rejected, and lets another be recorded", async () => {
    file(REGISTRAR, [REJECTED]);
    renderApp("/students/3");

    const section = await onFile();
    expect(within(section).getByText(t("priorPayment.rejected"))).toBeVisible();
    expect(within(section).getByText(/الإيصال لطالب آخر/)).toBeVisible();
    expect(within(section).getByRole("link", { name: t("prior.title") })).toBeVisible();
  });
});

describe("recording a payment before the system", () => {
  const amount = () =>
    screen.findByRole("textbox", { name: `${t("prior.amount")} ${t("currency.SDG")}` });
  const submit = () => screen.getByRole("button", { name: t("prior.submit") });

  it("asks for the amount and the paper, then sends them once and says what comes next", async () => {
    const server = file(REGISTRAR);
    server.on("POST", PRIOR, () => {
      server.on("GET", OF_FILE, () => json(listing([AWAITING])));
      return json(AWAITING, 201);
    });
    const user = userEvent.setup();
    renderApp(FORM);

    expect(await screen.findByRole("heading", { level: 1, name: t("prior.title") })).toBeVisible();
    // What the student owes now is beside the amount.
    expect(await screen.findByText(t("prior.owedNow"))).toBeVisible();
    await amount();
    await user.click(submit());
    expect(await amount()).toHaveAccessibleDescription(new RegExp(t("field.required")));
    expect(screen.getByLabelText(t("prior.reference"))).toHaveAccessibleDescription(
      new RegExp(t("field.required")),
    );
    expect(server.callsTo("POST", PRIOR)).toEqual([]);

    await user.type(await amount(), "150000");
    await user.type(screen.getByLabelText(t("prior.reference")), " إيصال ورقي 4471 ");
    await user.click(submit());

    expect(await screen.findByText(t("prior.recorded"))).toBeVisible();
    const sent = server.callsTo("POST", PRIOR);
    expect(sent).toHaveLength(1);
    expect(sent[0]?.body).toMatchObject({
      enrollment_id: 9,
      amount: "150000.00",
      reference: "إيصال ورقي 4471",
    });
    expect((sent[0]?.body as { attempt_key: string }).attempt_key).toMatch(/^[\w-]{16,}$/);
    expect(within(await onFile()).getByText(t("priorPayment.awaiting"))).toBeVisible();
  });

  it("shows what the server refuses and keeps what was typed", async () => {
    const server = file(REGISTRAR);
    server.on("POST", PRIOR, () =>
      apiError(400, "PRIOR_OVER_DUE", "المبلغ أكثر من المتبقي على الطالب."),
    );
    const user = userEvent.setup();
    renderApp(FORM);

    await user.type(await amount(), "900000");
    await user.type(screen.getByLabelText(t("prior.reference")), "إيصال 9");
    await user.click(submit());

    expect(await screen.findByText("المبلغ أكثر من المتبقي على الطالب.")).toBeVisible();
    expect(await amount()).toHaveValue("900000");
  });

  it("is not a reader's page", async () => {
    file(READER);
    renderApp(FORM);
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });
});

describe("the finance manager's prior payments", () => {
  function office(waiting: unknown[] = [AWAITING]): FakeServer {
    const server = serverFor(FINANCE_MANAGER);
    serveList(server, PRIOR, () => waiting, "status=awaiting");
    serveList(server, PRIOR, [REJECTED], "status=rejected");
    return server;
  }
  const row = () => screen.findByRole("listitem", { name: "منى أحمد علي" });

  it("is reached from the receipts and from the day's tasks, by the finance manager only", async () => {
    const server = office();
    serveList(server, "/payments/receipts/", []);
    const receipts = renderApp("/receipts");
    expect(await screen.findByRole("link", { name: t("prior.listTitle") })).toHaveAttribute(
      "href",
      "/receipts/prior",
    );
    receipts.unmount();
    const home = renderApp("/");
    expect(await screen.findByRole("link", { name: t("task.priorPayments") })).toHaveAttribute(
      "href",
      "/receipts/prior",
    );
    home.unmount();

    const accountant = serverFor(["students.read", "payments.collect"]);
    serveList(accountant, "/payments/receipts/", []);
    const other = renderApp("/receipts");
    expect(await screen.findByRole("link", { name: t("receipts.paper") })).toBeVisible();
    expect(screen.queryByRole("link", { name: t("prior.listTitle") })).not.toBeInTheDocument();
    other.unmount();
    renderApp("/receipts/prior");
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });

  it("approves one after a confirmation that says it enters no box", async () => {
    const waiting: unknown[] = [AWAITING];
    const server = office(waiting);
    server.on("POST", `${PRIOR}5/approval/`, () => {
      waiting.length = 0;
      return json({ ...APPROVED, id: 5 });
    });
    const user = userEvent.setup();
    renderApp("/receipts/prior");

    const item = await row();
    expect(within(item).getByText("إيصال ورقي 4471")).toBeVisible();
    expect(within(item).getByText(/200,000/)).toBeVisible();
    expect(within(item).getByRole("link", { name: /منى أحمد علي/ })).toHaveAttribute(
      "href",
      "/students/3",
    );
    await user.click(within(item).getByRole("button", { name: t("prior.approve") }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(t("prior.approveBody"))).toBeVisible();
    expect(server.callsTo("POST", `${PRIOR}5/approval/`)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: t("prior.approve") }));

    expect(await screen.findByText(t("prior.noneAwaiting"))).toBeVisible();
    const sent = server.callsTo("POST", `${PRIOR}5/approval/`);
    expect(sent).toHaveLength(1);
    expect((sent[0]?.body as { attempt_key: string }).attempt_key).toMatch(/^[\w-]{16,}$/);
  });

  it("rejects one only with a reason, and shows what the server refuses", async () => {
    const waiting: unknown[] = [AWAITING];
    const server = office(waiting);
    let refuse = true;
    server.on("POST", `${PRIOR}5/rejection/`, () => {
      if (refuse) {
        refuse = false;
        return apiError(409, "PRIOR_PAYMENT_DECIDED", "هذا السداد معتمد من قبل.");
      }
      waiting.length = 0;
      return json({ ...REJECTED, id: 5 });
    });
    const user = userEvent.setup();
    renderApp("/receipts/prior");

    await user.click(within(await row()).getByRole("button", { name: t("prior.reject") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("prior.reject") }));
    expect(within(dialog).getByLabelText(t("prior.rejectReason"))).toHaveAccessibleDescription(
      new RegExp(t("field.required")),
    );
    expect(server.callsTo("POST", `${PRIOR}5/rejection/`)).toEqual([]);

    await user.type(within(dialog).getByLabelText(t("prior.rejectReason")), "الإيصال لطالب آخر");
    await user.click(within(dialog).getByRole("button", { name: t("prior.reject") }));
    expect(await within(dialog).findByText("هذا السداد معتمد من قبل.")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: t("prior.reject") }));

    expect(await screen.findByText(t("prior.noneAwaiting"))).toBeVisible();
    expect(server.callsTo("POST", `${PRIOR}5/rejection/`)[1]?.body).toEqual({
      reason: "الإيصال لطالب آخر",
    });
  });

  it("shows what was decided, with no decision left to make on it", async () => {
    office();
    const user = userEvent.setup();
    renderApp("/receipts/prior");

    await row();
    await user.selectOptions(screen.getByLabelText(t("prior.shown")), "rejected");
    await waitFor(async () =>
      expect(within(await row()).getByText(/الإيصال لطالب آخر/)).toBeVisible(),
    );
    expect(screen.queryByRole("button", { name: t("prior.approve") })).not.toBeInTheDocument();
  });
});
