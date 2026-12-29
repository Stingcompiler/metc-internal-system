import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { PERMIT } from "../test/permits";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import {
  charge,
  CLOSED,
  ENROLLMENT,
  EXAMINEE,
  EXAMINEE_ENDED,
  NOTHING_OWED,
  STATEMENT,
  STUDENT,
  TERM_1,
  TERM_2,
  YEAR,
} from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read", "payments.collect"];

function term(base: typeof TERM_1, yearId: number) {
  return {
    id: base.id + (yearId - 5) * 10,
    half: base.half,
    half_label: base.half_label,
    actual_start: null,
    cutoff_date: null,
    effective_cutoff: null,
  };
}
const FEE = [
  { currency: "SDG", amount: "30000.00" },
  { currency: "USD", amount: "30.00" },
];
// STATEMENT registers the student in the first term of 2026-2027.
const STUDIED = { ...YEAR, terms: [term(TERM_1, 5), term(TERM_2, 5)], exam_fee: FEE };
const NEXT_YEAR = {
  ...YEAR,
  id: 6,
  start_year: 2027,
  name: "2027-2028",
  terms: [term(TERM_1, 6), term(TERM_2, 6)],
  exam_fee: FEE,
};
const MARKED_YEAR = { ...NEXT_YEAR, id: 7, start_year: 2028, name: "2028-2029", terms: [] };
const LAST_YEAR = { ...CLOSED, terms: [term(TERM_1, 4), term(TERM_2, 4)], exam_fee: FEE };

function withExaminee(rows: unknown[], changes: Record<string, unknown> = {}) {
  return { ...STUDENT, enrollments: [{ ...ENROLLMENT, ...changes, examinee_years: rows }] };
}

/** The registrar has the file open, with its statement, its permits and the years. */
function desk({
  permissions = REGISTRAR,
  student = withExaminee([EXAMINEE]) as unknown,
  statement = STATEMENT as unknown,
  years = [NEXT_YEAR, STUDIED, LAST_YEAR] as unknown[],
} = {}): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  server.on("GET", "/college/years/", () => json(years));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

async function card() {
  const enrollment = await screen.findByRole("region", { name: /علوم الحاسوب/ });
  await within(enrollment).findByRole("heading", { name: t("decisions.title") });
  return enrollment;
}

const inYear = (name: string) => ({ name: `${t("examinee.inYear")} ${name}` });

describe("the external examinee in the file", () => {
  it("shows a standing year with its grounds, and what the registrar may do in it", async () => {
    desk();
    renderApp("/students/3");

    const enrollment = await card();
    expect(within(enrollment).getByText(t("enrollment.externalExaminee"))).toBeVisible();
    const row = within(enrollment).getByRole("article", inYear("2027-2028"));
    expect(row).toHaveTextContent("يجلس لامتحان مادتين");
    expect(row).toHaveTextContent("طلب اصطناعي 4");
    expect(row).toHaveTextContent("مسجل تقانة المعلومات");
    expect(within(row).getByRole("link", { name: t("examinee.issuePermit") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/exam-permit",
    );
    expect(within(row).getByRole("button", { name: t("examinee.end") })).toBeVisible();
    expect(within(enrollment).getByRole("link", { name: t("examinee.mark") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/examinee",
    );
  });

  it("shows how an ended year ended, without the badge and with nothing to do in it", async () => {
    desk({ student: withExaminee([EXAMINEE_ENDED]) });
    renderApp("/students/3");

    const enrollment = await card();
    const row = within(enrollment).getByRole("article", inYear("2026-2027"));
    expect(row).toHaveTextContent("عدل عن الامتحان");
    expect(row).toHaveTextContent("كبير المسجلين");
    expect(within(row).getByText(t("examinee.endedOn"))).toBeVisible();
    expect(within(row).queryByRole("link")).toBeNull();
    expect(within(row).queryByRole("button")).toBeNull();
    expect(within(enrollment).queryByText(t("enrollment.externalExaminee"))).toBeNull();
  });

  it("shows finance the years and offers nothing", async () => {
    desk({ permissions: FINANCE });
    renderApp("/students/3");

    const enrollment = await card();
    const row = within(enrollment).getByRole("article", inYear("2027-2028"));
    expect(within(row).queryByRole("link")).toBeNull();
    expect(within(row).queryByRole("button")).toBeNull();
    expect(within(enrollment).queryByRole("link", { name: t("examinee.mark") })).toBeNull();
  });

  it("says none yet and offers an active enrollment the mark", async () => {
    desk({ student: STUDENT });
    renderApp("/students/3");

    const enrollment = await card();
    expect(within(enrollment).getByText(t("examinee.none"))).toBeVisible();
    expect(within(enrollment).getByRole("link", { name: t("examinee.mark") })).toBeVisible();
  });

  it("offers a frozen enrollment neither the mark nor the section", async () => {
    desk({ student: withExaminee([], { admin_status: "frozen" }) });
    renderApp("/students/3");

    const enrollment = await card();
    expect(within(enrollment).queryByRole("heading", { name: t("examinee.heading") })).toBeNull();
  });

  it("offers no exam permit while the admission papers are missing", async () => {
    desk({ student: withExaminee([EXAMINEE], { docs_status: "pending", docs_note: "أصل الشهادة" }) });
    renderApp("/students/3");

    const row = within(await card()).getByRole("article", inYear("2027-2028"));
    expect(within(row).queryByRole("link", { name: t("examinee.issuePermit") })).toBeNull();
    expect(within(row).getByRole("button", { name: t("examinee.end") })).toBeVisible();
  });

  it("ends the status on a reason, and the file shows it ended", async () => {
    const server = desk();
    const ended = {
      ...EXAMINEE,
      ends_on: "2027-10-01",
      end_reason: "سُجّل في الفصل",
      ended_by: { id: 4, full_name: "مسجل تقانة المعلومات" },
    };
    server.on("POST", "/students/external-examinees/41/end/", () => {
      server.on("GET", "/students/3/", () => json(withExaminee([ended])));
      return json(withExaminee([ended]));
    });
    const user = userEvent.setup();
    renderApp("/students/3");

    const row = within(await card()).getByRole("article", inYear("2027-2028"));
    await user.click(within(row).getByRole("button", { name: t("examinee.end") }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(t("examinee.endDescription"));
    await user.click(within(dialog).getByRole("button", { name: t("examinee.end") }));
    expect(await within(dialog).findByText(t("field.required"))).toBeVisible();
    expect(server.callsTo("POST", "/students/external-examinees/41/end/")).toEqual([]);

    await user.type(within(dialog).getByLabelText(t("examinee.endReason")), "سُجّل في الفصل");
    await user.click(within(dialog).getByRole("button", { name: t("examinee.end") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const after = within(await card()).getByRole("article", inYear("2027-2028"));
    expect(after).toHaveTextContent("سُجّل في الفصل");
    expect(within(after).queryByRole("button")).toBeNull();
    expect(server.callsTo("POST", "/students/external-examinees/41/end/")[0]?.body).toEqual({
      reason: "سُجّل في الفصل",
    });
  });

  it("keeps the dialog open with the server's refusal", async () => {
    const server = desk();
    server.on("POST", "/students/external-examinees/41/end/", () =>
      apiError(409, "YEAR_CLOSED", "العام مقفل."),
    );
    const user = userEvent.setup();
    renderApp("/students/3");

    const row = within(await card()).getByRole("article", inYear("2027-2028"));
    await user.click(within(row).getByRole("button", { name: t("examinee.end") }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(t("examinee.endReason")), "سبب");
    await user.click(within(dialog).getByRole("button", { name: t("examinee.end") }));

    expect(await within(dialog).findByText("العام مقفل.")).toBeVisible();
  });
});

describe("marking an external examinee", () => {
  const route = "/students/3/enrollments/9/examinee";
  const marking = (server: FakeServer) =>
    server.callsTo("POST", "/students/enrollments/9/external-examinee/");

  it("offers the open years the student neither studies nor sat before", async () => {
    // 2026-2027 is studied, 2025-2026 is before the student started, 2028-2029 was sat
    // and ended already, and 2029-2030 is closed.
    const sat = { ...EXAMINEE_ENDED, year: { ...EXAMINEE_ENDED.year, id: 7, name: "2028-2029" } };
    const closedLater = { ...MARKED_YEAR, id: 8, start_year: 2029, name: "2029-2030", status: "closed" };
    desk({
      student: withExaminee([sat]),
      years: [closedLater, MARKED_YEAR, NEXT_YEAR, STUDIED, { ...LAST_YEAR, status: "open" }],
    });
    renderApp(route);

    const year = await screen.findByLabelText(t("examineeMark.year"));
    const offered = within(year)
      .getAllByRole("option")
      .slice(1)
      .map((option) => option.textContent);
    expect(offered).toEqual(["2027-2028"]);
    expect(screen.getByText(t("examineeMark.intro"))).toBeVisible();
  });

  it("asks for the year, the reason and the reference before sending", async () => {
    const server = desk({ student: STUDENT });
    const user = userEvent.setup();
    renderApp(route);

    await user.click(await screen.findByRole("button", { name: t("examineeMark.submit") }));

    expect(await screen.findAllByText(t("field.required"))).toHaveLength(3);
    expect(marking(server)).toEqual([]);
  });

  it("sends the year and its grounds, and the file says so", async () => {
    const server = desk({ student: STUDENT });
    server.on("POST", "/students/enrollments/9/external-examinee/", () => {
      server.on("GET", "/students/3/", () => json(withExaminee([EXAMINEE])));
      return json(withExaminee([EXAMINEE]), 201);
    });
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("examineeMark.year")), "2027-2028");
    await user.type(screen.getByLabelText(t("decisions.reason")), "يجلس لامتحان مادتين");
    await user.type(screen.getByLabelText(t("decisions.reference")), "طلب اصطناعي 4");
    await user.click(screen.getByRole("button", { name: t("examineeMark.submit") }));

    expect(await screen.findByText(t("examineeMark.done"))).toBeVisible();
    expect(within(await card()).getByRole("article", inYear("2027-2028"))).toBeVisible();
    expect(marking(server)[0]?.body).toEqual({
      year_id: 6,
      reason: "يجلس لامتحان مادتين",
      reference: "طلب اصطناعي 4",
    });
  });

  it("says so when no year is left to mark", async () => {
    desk({ student: STUDENT, years: [STUDIED, LAST_YEAR] });
    renderApp(route);

    expect(await screen.findByText(t("examineeMark.noYear"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("examineeMark.submit") })).toBeNull();
  });

  it("shows the server's refusal and stays on the form", async () => {
    const server = desk({ student: STUDENT });
    server.on("POST", "/students/enrollments/9/external-examinee/", () =>
      apiError(409, "DECISION_PENDING", "للطالب طلب ينتظر تحصيل إذنه."),
    );
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("examineeMark.year")), "2027-2028");
    await user.type(screen.getByLabelText(t("decisions.reason")), "سبب");
    await user.type(screen.getByLabelText(t("decisions.reference")), "مرجع");
    await user.click(screen.getByRole("button", { name: t("examineeMark.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("طلب ينتظر تحصيل إذنه");
    expect(screen.getByRole("button", { name: t("examineeMark.submit") })).toBeEnabled();
  });
});

describe("issuing an exam permit", () => {
  const route = "/students/3/enrollments/9/exam-permit";
  const EXAM_PERMIT = {
    ...PERMIT,
    id: 51,
    number: 9,
    kind: "exam",
    kind_label: "امتحانات",
    total: "30000.00",
    lines: [
      {
        charge_id: 61,
        fee_type: "exam",
        fee_label: "رسوم الامتحانات",
        term: { ...TERM_1, id: 21, year_id: 6, year_name: "2027-2028" },
        amount: "30000.00",
      },
    ],
  };
  const issuing = (server: FakeServer) => server.callsTo("POST", "/permits/exam/");
  const shown = (label: string) =>
    screen.getByText(
      (_, element) =>
        element?.tagName === "P" && (element.textContent ?? "").startsWith(`${label}:`),
    );

  it("offers the terms of the year sat, with its fee in the student's currency", async () => {
    desk();
    const user = userEvent.setup();
    renderApp(route);

    const term = await screen.findByLabelText(t("issue.term"));
    const offered = within(term)
      .getAllByRole("option")
      .slice(1)
      .map((option) => option.textContent);
    expect(offered).toEqual(["الفصل الأول 2027-2028", "الفصل الثاني 2027-2028"]);
    await user.selectOptions(term, "الفصل الأول 2027-2028");
    expect(shown(t("examPermit.fee"))).toHaveTextContent("30,000 ج.س");
    expect(screen.queryByText(new RegExp(`^${t("examPermit.credit")}:`))).toBeNull();
  });

  it("shows the credit the fee is paid from first", async () => {
    desk({ statement: { ...(STATEMENT as object), credit: "10000.00", credit_available: "10000.00" } });
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");

    expect(shown(t("examPermit.fee"))).toHaveTextContent("30,000 ج.س");
    expect(shown(t("examPermit.credit"))).toHaveTextContent("10,000 ج.س");
    // Credit short of the fee leaves the permit for the rest.
    expect(screen.queryByText(t("examPermit.covers"))).toBeNull();
    expect(screen.getByLabelText(t("issue.expiresOn"))).toBeVisible();
    expect(screen.getByRole("button", { name: t("issue.submit") })).toBeVisible();
  });

  describe("when the credit covers the whole fee", () => {
    const spending = (server: FakeServer) => server.callsTo("POST", "/permits/credit/");
    const covering = { ...(STATEMENT as object), credit: "30000.00", credit_available: "30000.00" };

    it("pays it from the credit with no permit, retrying with the same key", async () => {
      const server = desk({ statement: covering });
      let answered = 0;
      server.on("POST", "/permits/credit/", () =>
        answered++ === 0 ? apiError(503, "UNAVAILABLE", "الخادم مشغول") : json(STATEMENT, 201),
      );
      const user = userEvent.setup();
      renderApp(route);

      await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");
      expect(screen.getByText(t("examPermit.covers"))).toBeVisible();
      expect(screen.queryByLabelText(t("issue.expiresOn"))).toBeNull();
      expect(screen.queryByRole("button", { name: t("issue.submit") })).toBeNull();
      await user.click(screen.getByRole("button", { name: t("examPermit.spend") }));
      expect(await screen.findByText("الخادم مشغول")).toBeVisible();
      await user.click(screen.getByRole("button", { name: t("examPermit.spend") }));

      expect(await screen.findByText(t("examPermit.spent"))).toBeVisible();
      expect(screen.getByRole("heading", { level: 1, name: STUDENT.name_ar })).toBeVisible();
      const [first, second] = spending(server);
      expect(first?.body).toMatchObject({ enrollment_id: 9, term_id: 21 });
      expect((second?.body as { attempt_key: string }).attempt_key).toBe(
        (first?.body as { attempt_key: string }).attempt_key,
      );
      expect(issuing(server)).toEqual([]);
    });

    it("measures the credit against what is left of a raised charge", async () => {
      const raised = {
        ...NOTHING_OWED,
        credit: "20000.00", credit_available: "20000.00",
        terms: [
          {
            term: { ...TERM_1, id: 21, year_id: 6, year_name: "2027-2028" },
            registration: null,
            charges: [charge(61, ["exam", "رسوم الامتحانات"], "25000.00", "5000.00", "20000.00")],
            net: "25000.00",
            paid: "5000.00",
            remaining: "20000.00",
          },
        ],
      };
      desk({ statement: raised });
      const user = userEvent.setup();
      renderApp(route);

      await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");

      expect(screen.getByText(t("examPermit.covers"))).toBeVisible();
      expect(screen.getByRole("button", { name: t("examPermit.spend") })).toBeVisible();
    });

    it("shows the server's refusal and stays on the form", async () => {
      const server = desk({ statement: covering });
      server.on("POST", "/permits/credit/", () =>
        apiError(409, "CREDIT_SHORT", "رصيد الطالب 20000.00 أقل من المتبقي 30000.00."),
      );
      const user = userEvent.setup();
      renderApp(route);

      await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");
      await user.click(screen.getByRole("button", { name: t("examPermit.spend") }));

      expect(await screen.findByText(/أقل من المتبقي/)).toBeVisible();
      expect(screen.getByRole("button", { name: t("examPermit.spend") })).toBeVisible();
    });
  });

  it("sends the term with the same attempt key when sent again, and opens the permit", async () => {
    const server = desk();
    let answered = 0;
    server.on("POST", "/permits/exam/", () =>
      answered++ === 0 ? apiError(503, "UNAVAILABLE", "الخادم مشغول") : json(EXAM_PERMIT, 201),
    );
    server.on("GET", "/permits/51/", () => json(EXAM_PERMIT));
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));
    expect(await screen.findByText("الخادم مشغول")).toBeVisible();
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    expect(
      await screen.findByRole("heading", { level: 1, name: `${t("permit.title")} 9` }),
    ).toBeVisible();
    expect(screen.getByText(t("permit.issuedDone"))).toBeVisible();
    const [first, second] = issuing(server);
    expect(first?.body).toMatchObject({ enrollment_id: 9, term_id: 21 });
    expect((first?.body as { expires_on: string }).expires_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect((second?.body as { attempt_key: string }).attempt_key).toBe(
      (first?.body as { attempt_key: string }).attempt_key,
    );
  });

  it("asks for the term before sending", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp(route);

    await user.click(await screen.findByRole("button", { name: t("issue.submit") }));

    expect(await screen.findByText(t("field.required"))).toBeVisible();
    expect(issuing(server)).toEqual([]);
  });

  it("shows what is left of the term's charge once raised, not today's fee", async () => {
    const raised = {
      ...NOTHING_OWED,
      terms: [
        {
          term: { ...TERM_1, id: 21, year_id: 6, year_name: "2027-2028" },
          registration: null,
          charges: [charge(61, ["exam", "رسوم الامتحانات"], "25000.00", "5000.00", "20000.00")],
          net: "25000.00",
          paid: "5000.00",
          remaining: "20000.00",
        },
      ],
    };
    desk({ statement: raised });
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");

    expect(shown(t("examPermit.owed"))).toHaveTextContent("20,000 ج.س");
    expect(screen.queryByText(new RegExp(`^${t("examPermit.fee")}:`))).toBeNull();
  });

  it("warns when the year has no exam fee in the student's currency", async () => {
    desk({ years: [{ ...NEXT_YEAR, exam_fee: [] }, STUDIED] });
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الثاني 2027-2028");

    expect(screen.getByText(t("examPermit.noFee"))).toBeVisible();
  });

  it("names the permit already open and leads to it", async () => {
    const server = desk();
    server.on("POST", "/permits/exam/", () =>
      json(
        {
          code: "PERMIT_OPEN",
          message: "للطالب إذن قائم رقم 9. يُلغى بسببه قبل إصدار غيره.",
          field_errors: {},
          current_state: { permit_id: 51, number: 9, state: "issued" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await screen.findByLabelText(t("issue.term")), "الفصل الأول 2027-2028");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    expect(await screen.findByText(/للطالب إذن قائم رقم 9/)).toBeVisible();
    expect(screen.getByRole("link", { name: t("issue.openHeld") })).toHaveAttribute(
      "href",
      "/permits/51",
    );
  });

  it("says so when the student sits no open year from outside", async () => {
    desk({ student: withExaminee([EXAMINEE_ENDED]) });
    renderApp(route);

    expect(await screen.findByText(t("examPermit.noTerm"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("issue.submit") })).toBeNull();
  });
});
