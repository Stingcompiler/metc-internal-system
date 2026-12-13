import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { ENROLLMENT, STUDENT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const ACADEMIC = ["certificates.decide"];

const REQUESTS = "/certificates/requests/";
const AT = `${REQUESTS}4/`;
const TODAY = dayAfter(0);

const KINDS = [
  { id: 1, name: "كشف درجات", needs_passport: false, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "شهادة تخرج", needs_passport: true, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 3, name: "نوع موقوف", needs_passport: false, is_active: false, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
];

const LABELS: Record<string, string> = {
  submitted: "قيد إعداد المسجل",
  finance_review: "بانتظار خلو الطرف",
  settlement: "عليه مستحقات",
  cleared: "خالي الطرف",
  academic_review: "بانتظار الاعتماد العلمي",
  returned_to_registrar: "أُعيد للاستكمال",
  eligible: "مؤهل",
  fee_due: "بانتظار سداد الرسوم",
  ready_to_print: "جاهز للطباعة",
  printed: "طُبعت",
  delivered: "سُلِّمت",
  closed_ineligible: "غير مؤهل",
  cancelled: "ملغى",
};
const WAITS: Record<string, [string, string]> = {
  submitted: ["registry", "التسجيل"],
  finance_review: ["finance", "المالية"],
  settlement: ["registry", "التسجيل"],
  cleared: ["registry", "التسجيل"],
  academic_review: ["academic", "الشؤون العلمية"],
  returned_to_registrar: ["registry", "التسجيل"],
  eligible: ["registry", "التسجيل"],
  fee_due: ["finance", "المالية"],
  ready_to_print: ["registry", "التسجيل"],
  printed: ["registry", "التسجيل"],
};

type Row = Record<string, unknown> & {
  id: number;
  status: string;
  version: number;
  transitions: Record<string, unknown>[];
};

function step(id: number, to: string, office = "registry", reason = "") {
  return {
    id,
    from_status: "",
    from_label: "",
    to_status: to,
    to_label: LABELS[to],
    office,
    office_label: { registry: "التسجيل", finance: "المالية", academic: "الشؤون العلمية" }[office],
    actor: "مسجل تقانة المعلومات",
    reason,
    at: `${TODAY}T08:00:00Z`,
  };
}

function row(status = "submitted", overrides: Partial<Row> = {}): Row {
  const [waits_on, waits_on_label] = WAITS[status] ?? ["", ""];
  return {
    id: 4,
    number: 17,
    enrollment: ENROLLMENT.id,
    student_id: STUDENT.id,
    system_no: STUDENT.system_no,
    program: "علوم الحاسوب",
    department: "تقانة المعلومات",
    admin_status: "graduated",
    admin_status_label: "خريج",
    kind: 1,
    kind_name: "كشف درجات",
    needs_passport: false,
    name_ar: "منى أحمد علي",
    name_en: "Mona Ahmed Ali",
    specialisation: "علوم الحاسوب",
    passport_no: "",
    status,
    status_label: LABELS[status],
    waits_on,
    waits_on_label,
    version: 1,
    dues: null,
    cancel_reason: "",
    printed_on: null,
    print_note: "",
    delivered_on: null,
    received_by: "",
    created_by: "مسجل تقانة المعلومات",
    created_at: `${TODAY}T08:00:00Z`,
    transitions: [step(1, "submitted")],
    registrations: [],
    fee: null,
    ...overrides,
  };
}

/** A server that keeps one request and moves it as each command would. */
function office(permissions: string[], start: Row | null = row()): FakeServer & { now: () => Row | null } {
  let current = start;
  const server = serverFor(permissions);
  server.on("GET", "/college/certificate-kinds/", () => json(KINDS));
  server.on("GET", `/students/${STUDENT.id}/`, () => json(STUDENT));
  server.on("GET", "/college/years/", () =>
    json([
      {
        ...YEAR,
        terms: [
          { id: 11, half: 1, half_label: "الفصل الأول", actual_start: null, cutoff_date: null, effective_cutoff: null },
          { id: 12, half: 2, half_label: "الفصل الثاني", actual_start: null, cutoff_date: null, effective_cutoff: null },
        ],
      },
    ]),
  );
  const rows = () => (current ? [current] : []);
  serveList(server, REQUESTS, rows);
  serveList(server, REQUESTS, () => rows().filter((one) => one.status === "cleared"), "status=cleared");
  server.on("GET", `${REQUESTS}?enrollment=${ENROLLMENT.id}`, () => json({ results: rows() }));
  server.on("GET", AT, () => (current ? json(current) : apiError(404, "NOT_FOUND", "غير موجود")));
  const move = (to: string, office_ = "registry", extra: Partial<Row> = {}, reason = "") => {
    const before = current ?? row();
    current = row(to, {
      ...before,
      ...extra,
      status: to,
      status_label: LABELS[to],
      waits_on: WAITS[to]?.[0] ?? "",
      waits_on_label: WAITS[to]?.[1] ?? "",
      transitions: [...before.transitions, step(before.transitions.length + 1, to, office_, reason)],
    });
    return json(current);
  };
  server.on("POST", REQUESTS, (call) => {
    const body = call.body as Record<string, unknown>;
    current = row("submitted", { ...body, kind_name: KINDS.find((kind) => kind.id === body.kind)?.name });
    return json(current, 201);
  });
  server.on("POST", `${AT}refer-to-finance/`, () => move("finance_review"));
  server.on("POST", `${AT}review-dues/`, () =>
    move("cleared", "finance", {
      dues: {
        outcome: "cleared",
        outcome_label: "خالي الطرف",
        owed: "0.00",
        currency: "SDG",
        reviewed_by: "محاسب تقانة المعلومات",
        reviewed_at: `${TODAY}T09:00:00Z`,
      },
    }),
  );
  server.on("POST", `${AT}refer-to-academic/`, () => move("academic_review"));
  server.on("POST", `${AT}decide/`, (call) => {
    const body = call.body as { outcome: string; reason: string };
    const to = { eligible: "eligible", incomplete: "returned_to_registrar", ineligible: "closed_ineligible" }[body.outcome] ?? "eligible";
    return move(to, "academic", {}, body.reason);
  });
  server.on("POST", `${AT}fee-permit/`, () =>
    move("fee_due", "registry", {
      fee: {
        total: "20000.00",
        paid: "0.00",
        currency: "SDG",
        term: "2026-2027 · الفصل الأول",
        permit_id: 30,
        permit_number: 8,
        permit_status: "issued",
        permit_status_label: "صادر",
      },
    }),
  );
  server.on("POST", `${AT}confirm-fee/`, () => move("ready_to_print", "finance"));
  server.on("POST", `${AT}record-print/`, (call) => {
    const body = call.body as { printed_on: string; note: string };
    return move("printed", "registry", { printed_on: body.printed_on, print_note: body.note });
  });
  server.on("POST", `${AT}deliver/`, (call) => {
    const body = call.body as { delivered_on: string; received_by: string };
    return move("delivered", "registry", body);
  });
  server.on("POST", `${AT}cancel/`, (call) => {
    const body = call.body as { reason: string };
    return move("cancelled", "registry", { cancel_reason: body.reason }, body.reason);
  });
  server.on("POST", "/permits/settlement/", () => json({ id: 31, number: 9, total: "700.00", currency: "SDG" }, 201));
  return Object.assign(server, { now: () => current });
}

const textbox = (name: string) => screen.getByRole("textbox", { name: new RegExp(`^${name}`) });
/** Waits until the request's tracking ends on this step. */
async function lastStepIs(text: string) {
  const tracking = await screen.findByRole("list", { name: t("certificates.tracking") });
  await waitFor(() => expect(within(tracking).getAllByRole("listitem").at(-1)).toHaveTextContent(text));
}
const lastBody = (server: FakeServer, path: string) =>
  server.callsTo("POST", path).at(-1)?.body as Record<string, unknown> | undefined;

describe("certificate requests", () => {
  it("are listed from the bar, filtered by status, each with the office it waits on", async () => {
    const server = office(REGISTRAR);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("link", { name: t("nav.certificates") }));

    const list = await screen.findByRole("list", { name: t("certificates.list") });
    expect(list).toHaveTextContent("طلب الشهادة 17 · كشف درجات");
    expect(list).toHaveTextContent(`${t("certificates.waitsOn")}: التسجيل`);
    await user.selectOptions(screen.getByRole("combobox", { name: t("certificates.shown") }), "cleared");
    expect(await screen.findByText(t("certificates.none"))).toBeVisible();
    expect(server.calls.some((call) => call.path.includes("status=cleared"))).toBe(true);
  });

  it("opened from the home task, with no student yet, send the registrar to find the student", async () => {
    // The walkthrough of 2026-12-13: the task opened the form on student 0 and an error.
    const server = office(REGISTRAR);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("link", { name: t("task.certificate") }));

    expect(await screen.findByRole("heading", { level: 1, name: t("certificates.new") })).toBeVisible();
    expect(screen.getByText(t("certificates.pickStudent"))).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(server.calls.some((call) => call.path.startsWith("/students/0"))).toBe(false);

    await user.click(screen.getByRole("link", { name: t("certificates.findStudent") }));

    expect(await screen.findByRole("heading", { level: 1, name: t("students.title") })).toBeVisible();
  });
  it("are opened from the student's file, with the names as they will be printed", async () => {
    const server = office(REGISTRAR, null);
    const user = userEvent.setup();
    renderApp(`/students/${STUDENT.id}`);

    await user.click(await screen.findByRole("link", { name: t("certificates.new") }));

    expect(await screen.findByRole("heading", { level: 1, name: t("certificates.new") })).toBeVisible();
    const kinds = screen.getByRole("combobox", { name: t("certificates.kind") });
    expect(within(kinds).queryByRole("option", { name: "نوع موقوف" })).toBeNull();
    expect(textbox(t("certificates.nameAr"))).toHaveValue("منى أحمد علي");
    expect(screen.queryByRole("textbox", { name: new RegExp(t("certificates.passport")) })).toBeNull();

    await user.click(screen.getByRole("button", { name: t("certificates.submit") }));
    expect(await screen.findByText(t("certificates.kindRequired"))).toBeVisible();
    expect(server.callsTo("POST", REQUESTS)).toHaveLength(0);

    // A kind printed with the passport asks for it.
    await user.selectOptions(kinds, "2");
    await user.clear(textbox(t("certificates.nameEn")));
    await user.type(textbox(t("certificates.nameEn")), "  Mona   Ahmed Ali ");
    await user.click(screen.getByRole("button", { name: t("certificates.submit") }));
    expect(await screen.findByText(t("certificates.passportRequired"))).toBeVisible();
    await user.type(textbox(t("certificates.passport")), "p 0123 456");
    await user.click(screen.getByRole("button", { name: t("certificates.submit") }));

    expect(await screen.findByText(t("certificates.written"))).toBeVisible();
    expect(lastBody(server, REQUESTS)).toMatchObject({
      enrollment: ENROLLMENT.id,
      kind: 2,
      name_ar: "منى أحمد علي",
      name_en: "Mona Ahmed Ali",
      specialisation: "علوم الحاسوب",
      passport_no: "P0123456",
    });
    expect(typeof lastBody(server, REQUESTS)?.attempt_key).toBe("string");
  });

  it("go from the registrar to finance and back cleared, each office acting on its own step", async () => {
    const server = office(REGISTRAR);
    const user = userEvent.setup();
    renderApp("/certificates/4");

    expect(await screen.findByRole("link", { name: t("certificates.change") })).toBeVisible();
    expect(screen.queryByRole("button", { name: t("certificates.reviewSubmit") })).toBeNull();
    await user.click(screen.getByRole("button", { name: t("certificates.referFinanceSubmit") }));

    expect(await screen.findByRole("status")).toHaveTextContent(`${t("certificates.waitsOn")}: المالية`);
    expect(lastBody(server, `${AT}refer-to-finance/`)).toMatchObject({ version: 1 });
    // The registrar has nothing to do while finance reviews: the review is finance's.
    expect(screen.queryByRole("button", { name: t("certificates.referFinanceSubmit") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("certificates.reviewSubmit") })).toBeNull();
    expect(screen.queryByRole("link", { name: t("certificates.change") })).toBeNull();
  });

  it("are reviewed by finance, which sees what was owed", async () => {
    office(ACCOUNTANT, row("finance_review"));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.reviewSubmit") }));

    const dues = await screen.findByRole("region", { name: t("certificates.dues") });
    expect(dues).toHaveTextContent("خالي الطرف");
    expect(dues).toHaveTextContent(t("certificates.duesOwed"));
    expect(screen.queryByRole("button", { name: t("certificates.cancel") })).toBeNull();
  });

  it("owing, the registrar issues the settlement permit and sends the request again", async () => {
    const server = office(REGISTRAR, row("settlement"));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.settlementSubmit") }));

    const issued = await screen.findByRole("link", { name: /9|9/ });
    expect(issued).toHaveAttribute("href", "/permits/31");
    expect(lastBody(server, "/permits/settlement/")).toMatchObject({
      enrollment_id: ENROLLMENT.id,
      expires_on: dayAfter(7),
    });
    await user.click(screen.getByRole("button", { name: t("certificates.referFinanceSubmit") }));
    expect(await screen.findByRole("status")).toHaveTextContent("المالية");
  });

  it("are decided by academic affairs, who must say what is missing", async () => {
    const server = office(ACADEMIC, row("academic_review", {
      dues: { outcome: "cleared", outcome_label: "خالي الطرف", owed: null, currency: null, reviewed_by: "محاسب", reviewed_at: `${TODAY}T09:00:00Z` },
      registrations: [
        { year: "2026-2027", half: 1, half_label: "الفصل الأول", semester_no: 1, level_no: 1, kind: "regular", kind_label: "منتظم", academic_decision: "passed", academic_decision_label: "ناجح" },
      ],
    }));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    const terms = await screen.findByRole("region", { name: t("certificates.terms") });
    expect(terms).toHaveTextContent("ناجح");
    // Clearance shows, but not what was owed.
    const dues = screen.getByRole("region", { name: t("certificates.dues") });
    expect(dues).not.toHaveTextContent(t("certificates.duesOwed"));
    // The student file is not theirs to open.
    expect(screen.queryByRole("link", { name: STUDENT.system_no })).toBeNull();

    await user.selectOptions(screen.getByRole("combobox", { name: t("certificates.outcome") }), "incomplete");
    await user.click(screen.getByRole("button", { name: t("certificates.decideSubmit") }));
    expect(await screen.findByText(t("certificates.missingRequired"))).toBeVisible();
    expect(server.callsTo("POST", `${AT}decide/`)).toHaveLength(0);

    await user.selectOptions(screen.getByRole("combobox", { name: t("certificates.outcome") }), "eligible");
    await user.click(screen.getByRole("button", { name: t("certificates.decideSubmit") }));
    await lastStepIs(`${LABELS.eligible} · الشؤون العلمية`);
    expect(lastBody(server, `${AT}decide/`)).toMatchObject({ outcome: "eligible", reason: "" });
  });

  it("eligible, the registrar asks the fee on a term of an open year, and finance confirms it", async () => {
    const server = office(REGISTRAR, row("eligible"));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.feeSubmit") }));
    expect(await screen.findByText(t("certificates.termRequired"))).toBeVisible();
    await user.selectOptions(screen.getByRole("combobox", { name: new RegExp(t("certificates.feeTerm")) }), "11");
    await user.click(screen.getByRole("button", { name: t("certificates.feeSubmit") }));

    const fee = await screen.findByRole("region", { name: t("certificates.feeFacts") });
    expect(fee).toHaveTextContent("2026-2027 · الفصل الأول");
    expect(within(fee).getByRole("link")).toHaveAttribute("href", "/permits/30");
    expect(lastBody(server, `${AT}fee-permit/`)).toMatchObject({ term_id: 11, expires_on: dayAfter(7) });
    // Not the registrar's to confirm, nor to cancel once the fee is asked.
    expect(screen.queryByRole("button", { name: t("certificates.confirmSubmit") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("certificates.cancel") })).toBeNull();
  });

  it("confirmed paid, are printed then delivered, on days the registrar records", async () => {
    const ready = row("ready_to_print");
    const server = office(REGISTRAR, { ...ready, transitions: [...ready.transitions, step(2, "ready_to_print", "finance")] });
    const user = userEvent.setup();
    renderApp("/certificates/4");

    const printed = await screen.findByLabelText(t("certificates.printedOn"));
    expect(printed).toHaveValue(TODAY);
    expect(printed).toHaveAttribute("min", TODAY);
    await user.type(textbox(t("certificates.printNote")), "مطبعة  الكلية");
    await user.click(screen.getByRole("button", { name: t("certificates.printSubmit") }));

    expect(await screen.findByRole("region", { name: t("certificates.printing") })).toHaveTextContent("مطبعة الكلية");
    await user.click(screen.getByRole("button", { name: t("certificates.deliverSubmit") }));
    expect(await screen.findByText(t("certificates.receiverRequired"))).toBeVisible();
    await user.type(textbox(t("certificates.receivedBy")), "والد الطالب");
    await user.click(screen.getByRole("button", { name: t("certificates.deliverSubmit") }));

    const record = await screen.findByRole("region", { name: t("certificates.printing") });
    expect(record).toHaveTextContent("والد الطالب");
    expect(lastBody(server, `${AT}deliver/`)).toMatchObject({ delivered_on: TODAY, received_by: "والد الطالب" });
    // Finished: it waits on no one, and nothing more is offered.
    expect(screen.queryByRole("status")).toBeNull();
    const tracking = screen.getByRole("list", { name: t("certificates.tracking") });
    expect(within(tracking).getAllByRole("listitem").map((item) => item.textContent?.split(" · ")[0])).toEqual([
      LABELS.submitted,
      LABELS.ready_to_print,
      LABELS.printed,
      LABELS.delivered,
    ]);
  });

  it("finance confirms a fee paid", async () => {
    const server = office(ACCOUNTANT, row("fee_due"));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.confirmSubmit") }));

    await lastStepIs(`${LABELS.ready_to_print} · المالية`);
    expect(server.callsTo("POST", `${AT}confirm-fee/`)).toHaveLength(1);
  });

  it("are cancelled with a reason while no fee is asked", async () => {
    const server = office(REGISTRAR, row("cleared"));
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.cancel") }));
    await user.click(screen.getByRole("button", { name: t("certificates.cancelSubmit") }));
    expect(await screen.findByText(t("certificates.reasonRequired"))).toBeVisible();
    await user.type(textbox(t("certificates.cancelReason")), "عدل عنه الطالب");
    await user.click(screen.getByRole("button", { name: t("certificates.cancelSubmit") }));

    expect(await screen.findByText(`${t("certificates.cancelledBecause")}: عدل عنه الطالب`)).toBeVisible();
    expect(lastBody(server, `${AT}cancel/`)).toMatchObject({ reason: "عدل عنه الطالب" });
  });

  it("a request changed meanwhile is offered again as it now reads", async () => {
    const server = office(REGISTRAR);
    server.on("POST", `${AT}refer-to-finance/`, () =>
      apiError(409, "CERTIFICATE_REQUEST_CHANGED", "تغيّر طلب الشهادة 17 بعد أن فتحته."),
    );
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.referFinanceSubmit") }));

    expect(await screen.findByText(/تغيّر طلب الشهادة/)).toBeVisible();
    const before = server.callsTo("GET", AT).length;
    await user.click(screen.getByRole("button", { name: t("certificates.seeNow") }));
    await screen.findByRole("button", { name: t("certificates.referFinanceSubmit") });
    expect(server.callsTo("GET", AT).length).toBeGreaterThan(before);
  });

  it("an answer lost on the way is asked again with the same key", async () => {
    const server = office(REGISTRAR);
    let first = true;
    server.on("POST", `${AT}refer-to-finance/`, () => {
      if (first) {
        first = false;
        return apiError(502, "BAD_GATEWAY", "انقطع الرد");
      }
      return json(row("finance_review"));
    });
    const user = userEvent.setup();
    renderApp("/certificates/4");

    await user.click(await screen.findByRole("button", { name: t("certificates.referFinanceSubmit") }));
    await user.click(await screen.findByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByRole("status")).toHaveTextContent("المالية");
    const keys = server.callsTo("POST", `${AT}refer-to-finance/`).map((call) => (call.body as { attempt_key: string }).attempt_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("a request out of reach is answered as not found", async () => {
    office(REGISTRAR, null);
    renderApp("/certificates/4");

    expect(await screen.findByText(t("certificates.notFound"))).toBeVisible();
  });
});
