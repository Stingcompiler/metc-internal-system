import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES } from "../test/treasury";

const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const REGISTRAR = ["students.read", "students.write"];
const FINANCE_MANAGER = [...ACCOUNTANT, "payments.paper_credit"];

const ALLOCATED = {
  id: 7,
  paper_number: "B-0001",
  business_date: "2026-12-03",
  session_id: 8,
  currency: "SDG",
  amount: "350000.00",
  written_permit: 4,
  written_student_no: "",
  written_name: "منى خالد",
  outcome: "allocated",
  outcome_label: "خُصص للإذن",
  reason: "",
  permit_id: 21,
  permit_number: 4,
  enrollment_id: 3,
  student: { id: 9, system_no: "IT-00001", university_no: "", name_ar: "منى خالد عبد الله", name_en: "Mona" },
  receipt_id: 51,
  receipt_number: 12,
  credit_id: null,
  review: "",
  decisions: [],
  counted_in: null,
  note: "انقطع الاتصال صباحاً",
  posted_by: "محاسب تقانة المعلومات",
  posted_at: "2026-12-04T09:00:00Z",
};

const CREDITED = {
  ...ALLOCATED,
  id: 8,
  paper_number: "B-0002",
  outcome: "credited",
  outcome_label: "رصيد للطالب قيد المراجعة",
  reason: "PERMIT_CANCELLED",
  receipt_id: null,
  receipt_number: null,
  credit_id: 30,
  review: "pending",
  note: "",
};

const REJECTION = {
  id: 2,
  outcome: "rejected",
  outcome_label: "رفض",
  note: "تنتظر كعب الدفتر",
  decided_by: "المدير المالي",
  decided_at: "2026-12-05T10:00:00Z",
};
const RELEASE = { ...REJECTION, id: 3, outcome: "released", outcome_label: "إجازة", note: "طابقت الكعب" };

const HELD = {
  ...ALLOCATED,
  id: 9,
  paper_number: "B-0003",
  amount: "5000.00",
  written_permit: null,
  written_student_no: "IT-99999",
  written_name: "دافع لا يعرفه النظام",
  outcome: "held",
  outcome_label: "قيد التعريف",
  reason: "STUDENT_UNKNOWN",
  permit_id: null,
  permit_number: null,
  enrollment_id: null,
  student: null,
  receipt_id: null,
  receipt_number: null,
  note: "",
};

const PAPERS = "/payments/emergency-receipts/";

function office(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  serveList(server, PAPERS, [CREDITED, HELD], "outcome=unsettled");
  serveList(server, PAPERS, [HELD, CREDITED, ALLOCATED]);
  serveList(server, "/payments/receipts/", []);
  for (const paper of [ALLOCATED, CREDITED, HELD]) {
    server.on("GET", `${PAPERS}${paper.id}/`, () => json(paper));
  }
  return server;
}

const posts = (server: FakeServer) => server.callsTo("POST", PAPERS);
const field = (name: string) => screen.getByRole("textbox", { name: new RegExp(`^${name}`) });
const send = () => screen.getByRole("button", { name: t("paper.send") });

async function fill(user: ReturnType<typeof userEvent.setup>, values: Record<string, string>) {
  for (const [name, value] of Object.entries(values)) {
    await user.type(
      await screen.findByRole("textbox", { name: new RegExp(`^${name}`) }),
      value,
    );
  }
}

describe("the paper receipts", () => {
  it("are reached from the receipts, showing first what was not allocated, with why", async () => {
    office();
    const user = userEvent.setup();
    renderApp("/receipts");

    await user.click(await screen.findByRole("link", { name: t("receipts.paper") }));

    const list = await screen.findByRole("list", { name: t("paper.list") });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("إيصال ورقي B-0002");
    expect(rows[0]).toHaveTextContent("350,000 ج.س");
    expect(rows[0]).toHaveTextContent(t("paper.credited"));
    expect(rows[0]).toHaveTextContent("منى خالد عبد الله");
    expect(rows[0]).toHaveTextContent(t("paper.reasonPermitCancelled"));
    // Who paid, as written, when the student is not known.
    expect(rows[1]).toHaveTextContent(t("paper.held"));
    expect(rows[1]).toHaveTextContent("دافع لا يعرفه النظام");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("paper.count")}: 2`);

    await user.selectOptions(screen.getByRole("combobox", { name: t("paper.shown") }), "all");
    expect(await screen.findByText(/B-0001/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: t("paper.list") })).getAllByRole("listitem")).toHaveLength(3);
  });

  it("says when nothing waits for review", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, PAPERS, [], "outcome=unsettled");
    renderApp("/receipts/paper");

    expect(await screen.findByText(t("paper.noneUnsettled"))).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: t("paper.list") })).toBeNull();
  });

  it("are not open to who does not collect", async () => {
    office(REGISTRAR);
    renderApp("/receipts/paper/new");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(t("paper.post"));
    expect(screen.queryByRole("button", { name: t("paper.send") })).toBeNull();
  });
});

describe("posting a paper receipt", () => {
  it("refuses on the page what the paper lacks, and sends nothing", async () => {
    const server = office();
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await user.click(await screen.findByRole("button", { name: t("paper.send") }));

    expect(screen.getByText(t("paper.numberRequired"))).toBeInTheDocument();
    expect(screen.getByText(t("paper.amountInvalid"))).toBeInTheDocument();
    expect(screen.getByText(t("paper.whoRequired"))).toBeInTheDocument();
    await fill(user, { [t("paper.writtenPermit")]: "4a" });
    await user.click(send());
    expect(screen.getByText(t("paper.permitInvalid"))).toBeInTheDocument();
    expect(screen.getByLabelText(t("paper.businessDate"))).toHaveAttribute("max", dayAfter(0));
    expect(posts(server)).toHaveLength(0);
  });

  it("refuses a day after today and an amount of nothing", async () => {
    const server = office();
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await fill(user, {
      [t("paper.number")]: "B-0005",
      [t("paper.amount")]: "0",
      [t("paper.writtenName")]: "منى",
    });
    const day = screen.getByLabelText(t("paper.businessDate"));
    await user.clear(day);
    await user.type(day, dayAfter(1));
    await user.click(send());

    expect(screen.getByText(t("paper.dayInvalid"))).toBeInTheDocument();
    expect(screen.getByText(t("paper.amountInvalid"))).toBeInTheDocument();
    expect(posts(server)).toHaveLength(0);
  });

  it("sends what the paper says with a key, then shows what it became", async () => {
    const server = office();
    server.on("POST", PAPERS, () => json(ALLOCATED, 201));
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await fill(user, {
      [t("paper.number")]: " B-0001 ",
      [t("paper.amount")]: "350,000",
      [t("paper.writtenPermit")]: "4",
      [t("paper.writtenName")]: "منى خالد",
      [t("paper.note")]: "انقطع الاتصال صباحاً",
    });
    const day = screen.getByLabelText(t("paper.businessDate"));
    await user.clear(day);
    await user.type(day, "2026-12-03");
    await user.click(send());

    expect(await screen.findByText(t("paper.postedAllocated"))).toBeInTheDocument();
    const [sent] = posts(server);
    expect(sent?.body).toEqual({
      paper_number: "B-0001",
      business_date: "2026-12-03",
      currency: "SDG",
      amount: "350000.00",
      written_permit: 4,
      written_student_no: "",
      written_name: "منى خالد",
      note: "انقطع الاتصال صباحاً",
      attempt_key: expect.stringMatching(/^[0-9a-f-]{36}$/) as unknown,
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("إيصال ورقي B-0001");
  });

  it("sends the other currency when it is chosen, with the field named by it", async () => {
    const server = office();
    server.on("POST", PAPERS, () => json({ ...HELD, currency: "USD", amount: "20.00" }, 201));
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await user.selectOptions(await screen.findByRole("combobox", { name: t("paper.currency") }), "USD");
    expect(field(t("paper.amount"))).toHaveAccessibleName(/دولار/);
    await fill(user, {
      [t("paper.number")]: "B-0003",
      [t("paper.amount")]: "20",
      [t("paper.writtenStudentNo")]: "IT-99999",
    });
    await user.click(send());

    expect(await screen.findByText(t("paper.postedHeld"))).toBeInTheDocument();
    const [sent] = posts(server);
    expect(sent?.body).toMatchObject({
      currency: "USD",
      amount: "20.00",
      written_permit: null,
      written_student_no: "IT-99999",
    });
  });

  it("leads to the paper posted before under the same number", async () => {
    const server = office();
    server.on("POST", PAPERS, () =>
      json(
        {
          code: "PAPER_RECEIPT_POSTED",
          message: "الإيصال الورقي B-0002 رُحّل من قبل (رصيد للطالب قيد المراجعة)، ولا يُقبض نقده مرة ثانية.",
          field_errors: {},
          current_state: { emergency_id: 8, outcome: "credited" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await fill(user, {
      [t("paper.number")]: "B-0002",
      [t("paper.amount")]: "350000",
      [t("paper.writtenPermit")]: "4",
    });
    await user.click(send());

    expect(await screen.findByText(/رُحّل من قبل/)).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: t("paper.openPosted") }));
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("إيصال ورقي B-0002");
    expect(screen.queryByText(t("paper.postedCredited"))).toBeNull();
  });

  it("shows the server's refusal of the day", async () => {
    const server = office();
    server.on("POST", PAPERS, () =>
      apiError(409, "SESSION_CLOSED_ON_DAY", "أُقفلت خزينة يوم 2026-12-03 قبل ترحيل إيصالاته الورقية."),
    );
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await fill(user, {
      [t("paper.number")]: "B-0004",
      [t("paper.amount")]: "1000",
      [t("paper.writtenName")]: "منى",
    });
    await user.click(send());

    expect(await screen.findByText(/أُقفلت خزينة يوم/)).toBeInTheDocument();
    expect(send()).toBeEnabled();
  });

  it("checks a lost answer with the same paper and key instead of posting a second", async () => {
    const server = office();
    let tries = 0;
    server.on("POST", PAPERS, () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(CREDITED, 201),
    );
    const user = userEvent.setup();
    renderApp("/receipts/paper/new");

    await fill(user, {
      [t("paper.number")]: "B-0002",
      [t("paper.amount")]: "350000",
      [t("paper.writtenPermit")]: "4",
    });
    await user.click(send());

    expect(await screen.findByText(t("attempt.lost"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("paper.send") })).toBeNull();
    expect(field(t("paper.number"))).toBeDisabled();
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("paper.postedCredited"))).toBeInTheDocument();
    const [first, second] = posts(server);
    expect(second?.body).toEqual(first?.body);
  });
});

describe("a posted paper receipt", () => {
  it("names the receipt, permit and student it reached, and what the paper said", async () => {
    office();
    renderApp("/receipts/paper/7");

    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("إيصال ورقي B-0001");
    expect(screen.getByText(t("paper.allocated"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: `${t("receipt.title")} 12` })).toHaveAttribute("href", "/receipts/51");
    expect(screen.getByRole("link", { name: `${t("permit.title")} 4` })).toHaveAttribute("href", "/permits/21");
    expect(screen.getByRole("link", { name: "منى خالد عبد الله" })).toHaveAttribute("href", "/students/9");
    expect(screen.getByRole("link", { name: "3 ديسمبر 2026" })).toHaveAttribute("href", "/treasury/sessions/8");
    expect(screen.queryByText(t("paper.reason"))).toBeNull();
    const written = screen.getByRole("region", { name: t("paper.written") });
    expect(written).toHaveTextContent("منى خالد");
  });

  it("says why it was held, and what was written, when the student is not known", async () => {
    office();
    renderApp("/receipts/paper/9");

    expect(await screen.findByText(t("paper.held"))).toBeInTheDocument();
    expect(screen.getByText(t("paper.reasonStudentUnknown"))).toBeInTheDocument();
    expect(screen.queryByText(t("permit.student"))).toBeNull();
    const written = screen.getByRole("region", { name: t("paper.written") });
    expect(written).toHaveTextContent("IT-99999");
    expect(written).toHaveTextContent("دافع لا يعرفه النظام");
  });

  it("says the permit's charges changed since, when that kept it from its permit", async () => {
    const server = office();
    server.on("GET", `${PAPERS}8/`, () => json({ ...CREDITED, reason: "CHARGE_CHANGED" }));
    renderApp("/receipts/paper/8");

    expect(await screen.findByText(t("paper.reasonChargeChanged"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: `${t("permit.title")} 4` })).toHaveAttribute("href", "/permits/21");
  });

  it("found after its box was counted says which count holds its cash, and that none came in again", async () => {
    const server = office();
    const counted = {
      session_id: 8,
      opened_on: "2026-12-04",
      kind: "closing",
      kind_label: "إقفال",
      difference: "350000.00",
      explanation: "من دفتر الطوارئ",
    };
    server.on("GET", `${PAPERS}8/`, () =>
      json({ ...CREDITED, reason: "AFTER_COUNT", counted_in: counted }),
    );
    renderApp("/receipts/paper/8");

    const found = await screen.findByRole("region", { name: t("paper.countedIn") });
    expect(found).toHaveTextContent(t("paper.countedInBody"));
    expect(found).toHaveTextContent("من دفتر الطوارئ");
    expect(found).toHaveTextContent("350,000");
    expect(within(found).getByRole("link", { name: /إقفال/ })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );
    // Why its permit was not collected by it.
    expect(screen.getByText(t("paper.reasonAfterCount"))).toBeInTheDocument();
  });

  it("whose cash came into the box shows no count", async () => {
    office();
    renderApp("/receipts/paper/8");

    await screen.findByRole("region", { name: t("paper.review") });
    expect(screen.queryByRole("region", { name: t("paper.countedIn") })).toBeNull();
  });

  it("of another department is answered as not found", async () => {
    const server = office();
    server.on("GET", `${PAPERS}99/`, () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/receipts/paper/99");

    expect(await screen.findByText(t("paper.notFound"))).toBeInTheDocument();
  });
});

describe("credit a paper brought, held for review", () => {
  const DECISION = `${PAPERS}8/decision/`;
  const review = () => screen.findByRole("region", { name: t("paper.review") });

  it("says it is held, and offers its decision to the finance manager alone", async () => {
    office();
    const mine = renderApp("/receipts/paper/8");

    const held = await review();
    expect(held).toHaveTextContent(t("paper.reviewPending"));
    expect(within(held).queryByRole("button")).toBeNull();
    mine.unmount();

    office(FINANCE_MANAGER);
    renderApp("/receipts/paper/8");
    const theirs = await review();
    expect(within(theirs).getByRole("button", { name: t("paper.release") })).toBeVisible();
    expect(within(theirs).getByRole("button", { name: t("paper.reject") })).toBeVisible();
  });

  it("has no decision on a paper that brought no credit", async () => {
    office(FINANCE_MANAGER);
    renderApp("/receipts/paper/9");

    expect(await screen.findByText(t("paper.held"))).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: t("paper.review") })).toBeNull();
  });

  it("is released only with a reason, sent once with a key, and then says it is spendable", async () => {
    const server = office(FINANCE_MANAGER);
    server.on("POST", DECISION, () => json({ ...CREDITED, review: "released", decisions: [RELEASE] }));
    const user = userEvent.setup();
    renderApp("/receipts/paper/8");

    await user.click(within(await review()).getByRole("button", { name: t("paper.release") }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(t("paper.releaseBody"))).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: t("paper.release") }));
    expect(within(dialog).getByLabelText(t("paper.decisionNote"))).toHaveAccessibleDescription(
      new RegExp(t("field.required")),
    );
    expect(server.callsTo("POST", DECISION)).toEqual([]);

    await user.type(within(dialog).getByLabelText(t("paper.decisionNote")), " طابقت الكعب ");
    await user.click(within(dialog).getByRole("button", { name: t("paper.release") }));

    const after = await review();
    expect(await within(after).findByText(t("paper.reviewReleased"))).toBeVisible();
    expect(within(after).getByRole("list", { name: t("paper.decisions") })).toHaveTextContent(
      "إجازة · المدير المالي",
    );
    expect(within(after).getByText("طابقت الكعب")).toBeVisible();
    expect(within(after).queryByRole("button")).toBeNull();
    expect(screen.getByText(t("paper.released"))).toBeInTheDocument();
    const sent = server.callsTo("POST", DECISION);
    expect(sent).toHaveLength(1);
    const body = sent[0]?.body as { outcome: string; note: string; attempt_key: string };
    expect([body.outcome, body.note]).toEqual(["released", "طابقت الكعب"]);
    expect(body.attempt_key).toMatch(/^[\w-]{16,}$/);
  });

  it("is rejected with its own key, shows the server's refusal, and then offers only a release", async () => {
    const server = office(FINANCE_MANAGER);
    let refuse = true;
    server.on("POST", DECISION, () => {
      if (refuse) {
        refuse = false;
        return apiError(403, "OWN_POSTING", "لا يقرّر الرصيد من رحّل ورقته.");
      }
      return json({ ...CREDITED, review: "rejected", decisions: [REJECTION] });
    });
    const user = userEvent.setup();
    renderApp("/receipts/paper/8");

    await user.click(within(await review()).getByRole("button", { name: t("paper.reject") }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(t("paper.rejectBody"))).toBeVisible();
    await user.type(within(dialog).getByLabelText(t("paper.decisionNote")), "تنتظر كعب الدفتر");
    await user.click(within(dialog).getByRole("button", { name: t("paper.reject") }));
    expect(await within(dialog).findByText("لا يقرّر الرصيد من رحّل ورقته.")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: t("paper.reject") }));

    const after = await review();
    expect(await within(after).findByText(t("paper.reviewRejected"))).toBeVisible();
    expect(screen.getByText(t("paper.rejected"))).toBeInTheDocument();
    expect(within(after).getByRole("button", { name: t("paper.release") })).toBeVisible();
    expect(within(after).queryByRole("button", { name: t("paper.reject") })).toBeNull();
    const keys = server
      .callsTo("POST", DECISION)
      .map((call) => (call.body as { outcome: string; attempt_key: string }));
    // The same decision sent again carries the same key; a release would carry another.
    expect(keys.map((sent) => sent.outcome)).toEqual(["rejected", "rejected"]);
    expect(keys[0]?.attempt_key).toBe(keys[1]?.attempt_key);
  });

  it("released or rejected shows so in the list", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, PAPERS, [{ ...CREDITED, review: "rejected", decisions: [REJECTION] }], "outcome=unsettled");
    serveList(server, PAPERS, [
      { ...CREDITED, review: "rejected", decisions: [REJECTION] },
      { ...CREDITED, id: 10, paper_number: "B-0010", review: "released", decisions: [RELEASE] },
    ]);
    const user = userEvent.setup();
    renderApp("/receipts/paper");

    const list = await screen.findByRole("list", { name: t("paper.list") });
    expect(within(list).getByRole("listitem")).toHaveTextContent(t("paper.rejected"));
    await user.selectOptions(screen.getByRole("combobox", { name: t("paper.shown") }), "all");
    expect(await screen.findByText(/B-0010/)).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: t("paper.list") })).getAllByRole("listitem");
    expect(rows[1]).toHaveTextContent(t("paper.released"));
  });
});
