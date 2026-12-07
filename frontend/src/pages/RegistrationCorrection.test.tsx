import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { charge, REGISTRATION_FEE, STATEMENT, STUDENT, TERM_1, TERM_2, TUITION } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];
const ROUTE = "/students/3/enrollments/9/registration-correction";
const COMMAND = "/students/registrations/22/correct/";
const SUSPEND = "/payments/registrations/22/suspend/";

const TERM_NEXT = { id: 13, year_id: 6, year_name: "2027-2028", half: 1, half_label: "الفصل الأول" };
const TERM_NEXT_2 = { ...TERM_NEXT, id: 14, half: 2, half_label: "الفصل الثاني" };

function registration(id: number, semester: number, decision: [string, string]) {
  return {
    id,
    level_no: Math.ceil(semester / 2),
    semester_no: semester,
    kind: "regular",
    kind_label: "عادي",
    academic_decision: decision[0],
    academic_decision_label: decision[1],
    payment_status: "fully_registered",
    payment_status_label: "تم التسجيل",
    created_at: "2027-09-03T08:00:00Z",
  };
}
const APPROVED: [string, string] = ["approved", "معتمد"];
const PENDING: [string, string] = ["pending_review", "بانتظار المراجعة"];

function entry(term: typeof TERM_NEXT, row: ReturnType<typeof registration>) {
  return { term, registration: row, charges: [], net: "0.00", paid: "0.00", remaining: "0.00" };
}

/** Semester 4 in the second term of 2026-2027, then moved straight to 5 awaiting review. */
const PROMOTED = {
  ...STATEMENT,
  terms: [
    entry(TERM_2, registration(20, 4, APPROVED)),
    entry(TERM_NEXT, registration(22, 5, PENDING)),
  ],
};

function desk(permissions: string[] = REGISTRAR, statement: unknown = PROMOTED): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(STUDENT));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

const termBlock = (name: string) => screen.findByRole("region", { name });

describe("the way to a registration correction from the file", () => {
  it("is on the latest registration of a writer's file, with the review still shown", async () => {
    desk();
    renderApp("/students/3");

    const latest = await termBlock("الفصل الأول 2027-2028");
    expect(within(latest).getByText(/بانتظار المراجعة/)).toBeInTheDocument();
    expect(
      within(latest).getByRole("link", { name: t("registrationCorrection.open") }),
    ).toHaveAttribute("href", ROUTE);
    const earlier = await termBlock("الفصل الثاني 2026-2027");
    expect(
      within(earlier).queryByRole("link", { name: t("registrationCorrection.open") }),
    ).not.toBeInTheDocument();
    // An approved registration says nothing more than its semester and level.
    expect(within(earlier).queryByText(/معتمد/)).not.toBeInTheDocument();
  });

  it("is not there when nothing comes before the registration", async () => {
    desk(REGISTRAR, STATEMENT);
    renderApp("/students/3");

    await termBlock("الفصل الأول 2026-2027");
    expect(
      screen.queryByRole("link", { name: t("registrationCorrection.open") }),
    ).not.toBeInTheDocument();
  });

  it("is not there for a reader who does not change files", async () => {
    desk(FINANCE);
    renderApp("/students/3");

    await termBlock("الفصل الأول 2027-2028");
    expect(
      screen.queryByRole("link", { name: t("registrationCorrection.open") }),
    ).not.toBeInTheDocument();
  });
});

describe("correcting a registration", () => {
  const reference = () => screen.getByLabelText(t("registrationCorrection.reference"));
  const reason = () => screen.getByLabelText(t("registrationCorrection.reason"));
  const submit = () => screen.getByRole("button", { name: t("registrationCorrection.submit") });

  it("shows the registration and the one it is measured on", async () => {
    desk();
    renderApp(ROUTE);

    const current = await screen.findByRole("region", { name: t("registrationCorrection.current") });
    expect(current).toHaveTextContent("الفصل الأول 2027-2028");
    expect(current).toHaveTextContent("الفصل الدراسي 5");
    expect(current).toHaveTextContent("بانتظار المراجعة");
    const before = screen.getByRole("region", { name: t("registrationCorrection.before") });
    expect(before).toHaveTextContent("الفصل الثاني 2026-2027");
    expect(before).toHaveTextContent("الفصل الدراسي 4");
    // A repeat starts again from the first semester of the level before.
    expect(screen.getByRole("radio", { name: /إعادة المستوى/ })).toBeEnabled();
    expect(screen.getByText(/الفصل الدراسي 3 · المستوى 2/)).toBeInTheDocument();
  });

  it("corrects to a repeat and comes back to the file with the term as it now stands", async () => {
    const server = desk();
    const repeated = {
      ...PROMOTED,
      terms: [PROMOTED.terms[0], entry(TERM_NEXT, registration(22, 3, ["repeat", "معيد"]))],
    };
    server.on("POST", COMMAND, () => {
      // The statement is read once more, before the file opens; any read after never
      // returns, so the file shows the corrected term without waiting for one.
      let reads = 0;
      server.on("GET", "/fees/enrollments/9/statement/", () =>
        reads++ === 0 ? json(repeated) : new Promise<Response>(() => undefined),
      );
      server.on("GET", "/students/3/", () => new Promise<Response>(() => undefined));
      return json(STUDENT);
    });
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /إعادة المستوى/ }));
    await user.type(reference(), "  كشف اصطناعي 7 ");
    await user.type(reason(), " قرار لجنة النتائج ");
    await user.click(submit());

    expect(await screen.findByText(t("registrationCorrection.done"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
    // On arrival, not after a read of the file's own: the old semester is never shown.
    const latest = screen.getByRole("region", { name: "الفصل الأول 2027-2028" });
    expect(latest).toHaveTextContent("الفصل الدراسي 3");
    expect(latest).toHaveTextContent("معيد");
    expect(server.callsTo("POST", COMMAND)[0]?.body).toEqual({
      outcome: "repeat",
      reference: "كشف اصطناعي 7",
      reason: "قرار لجنة النتائج",
    });
  });

  it("approves the move as it was opened", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => json(STUDENT));
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /اعتماد الترحيل/ }));
    await user.type(reference(), "كشف اصطناعي 8");
    await user.type(reason(), "نجح في المواد كلها");
    await user.click(submit());

    expect(await screen.findByText(t("registrationCorrection.done"))).toBeInTheDocument();
    expect(server.callsTo("POST", COMMAND)[0]?.body).toMatchObject({ outcome: "approved" });
  });

  it("asks for the decision, the reference and the reason before sending", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp(ROUTE);

    await screen.findByRole("region", { name: t("registrationCorrection.current") });
    await user.type(reason(), "   ");
    await user.click(submit());

    const outcome = screen.getByRole("group", { name: t("registrationCorrection.outcome") });
    expect(within(outcome).getByText(t("field.required"))).toBeInTheDocument();
    expect(reference()).toHaveAccessibleDescription(
      expect.stringContaining(t("field.required")) as string,
    );
    expect(reason()).toHaveAccessibleDescription(
      expect.stringContaining(t("field.required")) as string,
    );
    expect(server.callsTo("POST", COMMAND)).toHaveLength(0);
  });

  it("offers no repeat on a registration in the second term of a year", async () => {
    desk(REGISTRAR, {
      ...PROMOTED,
      terms: [
        entry(TERM_NEXT, registration(20, 5, APPROVED)),
        entry(TERM_NEXT_2, registration(22, 6, PENDING)),
      ],
    });
    renderApp(ROUTE);

    expect(await screen.findByRole("radio", { name: /إعادة المستوى/ })).toBeDisabled();
    expect(screen.getByText(t("registrationCorrection.repeatSecondHalf"))).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /اعتماد الترحيل/ })).toBeEnabled();
  });

  it("shows the server's refusal and keeps what was typed", async () => {
    const server = desk();
    server.on("POST", COMMAND, () =>
      apiError(409, "NOTHING_TO_CORRECT", "القيد في الفصل الدراسي 3 و«معيد» من قبل، فلا تصحيح."),
    );
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /إعادة المستوى/ }));
    await user.type(reference(), "كشف اصطناعي 7");
    await user.type(reason(), "قرار لجنة النتائج");
    await user.click(submit());

    expect(await screen.findByRole("alert")).toHaveTextContent("فلا تصحيح");
    expect(screen.getByRole("radio", { name: /إعادة المستوى/ })).toBeChecked();
    expect(reference()).toHaveValue("كشف اصطناعي 7");
    expect(reason()).toHaveValue("قرار لجنة النتائج");
    expect(screen.queryByText(t("registrationCorrection.done"))).not.toBeInTheDocument();
  });

  it("puts the server's word on a field under that field", async () => {
    const server = desk();
    server.on("POST", COMMAND, () =>
      apiError(400, "VALIDATION_ERROR", "تحقق من الحقول.", {
        reference: ["تأكد أن عدد الحروف لا يزيد عن 200."],
      }),
    );
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /اعتماد الترحيل/ }));
    await user.type(reference(), "كشف");
    await user.type(reason(), "قرار");
    await user.click(submit());

    await waitFor(() =>
      expect(reference()).toHaveAccessibleDescription(
        expect.stringContaining("لا يزيد عن 200") as string,
      ),
    );
    expect(screen.queryByText("تحقق من الحقول.")).not.toBeInTheDocument();
  });

  it("says so when nothing comes before the latest registration", async () => {
    desk(REGISTRAR, STATEMENT);
    renderApp(ROUTE);

    expect(await screen.findByText(t("registrationCorrection.nothingBefore"))).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: t("registrationCorrection.submit") }),
    ).not.toBeInTheDocument();
  });
});

const CANCELLED: [string, string] = ["cancelled", "أُلغي بالتعليق الأكاديمي"];
const EXAM_FEE: [string, string] = ["exam", "رسوم الامتحان"];

function term(
  at: typeof TERM_NEXT,
  row: ReturnType<typeof registration> | null,
  charges: ReturnType<typeof charge>[],
) {
  return { term: at, registration: row, charges, net: "0.00", paid: "0.00", remaining: "0.00" };
}

/**
 * Moved straight to semester 5 and paid part of the year. What was owed last year and
 * the exam fee stay outside what a suspension moves.
 */
const PAID_IN_PART = {
  ...PROMOTED,
  terms: [
    term(TERM_2, registration(20, 4, APPROVED), [
      charge(41, TUITION, "250000.00", "100000.00", "150000.00"),
    ]),
    term(TERM_NEXT, registration(22, 5, PENDING), [
      charge(51, REGISTRATION_FEE, "50000.00", "50000.00", "0.00"),
      charge(52, TUITION, "250000.00", "100000.00", "150000.00"),
      charge(53, EXAM_FEE, "20000.00", "20000.00", "0.00"),
    ]),
    term(TERM_NEXT_2, null, [
      charge(54, REGISTRATION_FEE, "50000.00", "0.00", "50000.00"),
      charge(55, TUITION, "250000.00", "0.00", "250000.00"),
    ]),
  ],
};

/** The same year after the suspension: the registration stays, cancelled. */
const TAKEN_BACK = {
  ...PROMOTED,
  terms: [
    term(TERM_2, registration(20, 4, ["suspended_academic", "معلَّق أكاديمياً"]), []),
    term(TERM_NEXT, { ...registration(22, 5, CANCELLED), payment_status: "unregistered" }, []),
  ],
};

describe("an academic suspension after a direct move", () => {
  const reference = () => screen.getByLabelText(t("registrationCorrection.reference"));
  const reason = () => screen.getByLabelText(t("registrationCorrection.reason"));
  const suspension = () => screen.findByRole("radio", { name: /تعليق أكاديمي/ });
  const send = () =>
    screen.getByRole("button", { name: t("registrationCorrection.suspendSubmit") });

  it("shows what goes to credit and what is relieved before it is sent", async () => {
    desk(REGISTRAR, PAID_IN_PART);
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await suspension());

    // Paid of this year's shares from the term on: 50,000 and 100,000. Left of them:
    // 150,000, 50,000 and 250,000. Last year's tuition and the exam fee are not counted.
    const toCredit = screen.getByText(t("registrationCorrection.toCredit")).parentElement;
    expect(toCredit).toHaveTextContent("150,000");
    const relieved = screen.getByText(t("registrationCorrection.relieved")).parentElement;
    expect(relieved).toHaveTextContent("450,000");
    expect(screen.getByText(t("registrationCorrection.suspendedMoney"))).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: t("registrationCorrection.submit") }),
    ).not.toBeInTheDocument();
  });

  it("shows no money until the suspension is chosen", async () => {
    desk(REGISTRAR, PAID_IN_PART);
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /إعادة المستوى/ }));

    expect(screen.queryByText(t("registrationCorrection.toCredit"))).not.toBeInTheDocument();
    expect(screen.queryByText(t("registrationCorrection.suspendedMoney"))).not.toBeInTheDocument();
  });

  it("suspends with a key and comes back to the file with the registration cancelled", async () => {
    const server = desk(REGISTRAR, PAID_IN_PART);
    let release: () => void = () => undefined;
    const answered = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.on("POST", SUSPEND, () => {
      // The statement is read once before the file opens, held until the test lets it
      // through, and no read after returns: the file shows the cancelled term on arrival.
      let reads = 0;
      server.on("GET", "/fees/enrollments/9/statement/", () =>
        reads++ === 0
          ? answered.then(() => json(TAKEN_BACK))
          : new Promise<Response>(() => undefined),
      );
      server.on("GET", "/students/3/", () => new Promise<Response>(() => undefined));
      return json(STUDENT);
    });
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await suspension());
    await user.type(reference(), "  كشف اصطناعي 9 ");
    await user.type(reason(), " قرار لجنة النتائج ");
    await user.click(send());
    await waitFor(() => expect(server.callsTo("GET", "/fees/enrollments/9/statement/")).toHaveLength(2));
    expect(screen.queryByText(t("registrationCorrection.suspendedDone"))).not.toBeInTheDocument();
    release();

    expect(
      await screen.findByText(t("registrationCorrection.suspendedDone")),
    ).toBeInTheDocument();
    const latest = screen.getByRole("region", { name: "الفصل الأول 2027-2028" });
    expect(latest).toHaveTextContent("أُلغي بالتعليق الأكاديمي");
    expect(
      screen.queryByRole("link", { name: t("registrationCorrection.open") }),
    ).not.toBeInTheDocument();
    const body = server.callsTo("POST", SUSPEND)[0]?.body as Record<string, string>;
    expect(body).toMatchObject({ reference: "كشف اصطناعي 9", reason: "قرار لجنة النتائج" });
    expect(body.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
    expect(server.callsTo("POST", COMMAND)).toHaveLength(0);
  });

  it("sends again with the same key after a refusal, and keeps what was typed", async () => {
    const server = desk(REGISTRAR, PAID_IN_PART);
    server.on("POST", SUSPEND, () =>
      apiError(409, "NOT_A_MOVE_BETWEEN_YEARS", "لم يفتح هذا القيدَ ترحيلٌ بين عامين."),
    );
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await suspension());
    await user.type(reference(), "كشف اصطناعي 9");
    await user.type(reason(), "قرار لجنة النتائج");
    await user.click(send());
    expect(await screen.findByRole("alert")).toHaveTextContent("ترحيلٌ بين عامين");
    await user.click(send());

    await waitFor(() => expect(server.callsTo("POST", SUSPEND)).toHaveLength(2));
    const [first, second] = server.callsTo("POST", SUSPEND).map(
      (call) => (call.body as Record<string, string>).attempt_key,
    );
    expect(second).toBe(first);
    expect(screen.getByRole("radio", { name: /تعليق أكاديمي/ })).toBeChecked();
    expect(reference()).toHaveValue("كشف اصطناعي 9");
  });

  it("is not offered on a move within a year", async () => {
    desk(REGISTRAR, {
      ...PROMOTED,
      terms: [
        entry(TERM_NEXT, registration(20, 5, APPROVED)),
        entry(TERM_NEXT_2, registration(22, 6, PENDING)),
      ],
    });
    renderApp(ROUTE);

    expect(await suspension()).toBeDisabled();
    expect(screen.getByText(t("registrationCorrection.suspendedNotMove"))).toBeInTheDocument();
  });

  it("is not offered when the registration before is in a first term", async () => {
    desk(REGISTRAR, {
      ...PROMOTED,
      terms: [
        entry(TERM_1, registration(20, 3, APPROVED)),
        entry(TERM_NEXT, registration(22, 5, PENDING)),
      ],
    });
    renderApp(ROUTE);

    expect(await suspension()).toBeDisabled();
  });

  it("leaves nothing to correct once the registration is cancelled", async () => {
    desk(REGISTRAR, TAKEN_BACK);
    renderApp(ROUTE);

    expect(await screen.findByText(t("registrationCorrection.cancelled"))).toBeInTheDocument();
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("takes the link off the file once the registration is cancelled", async () => {
    desk(REGISTRAR, TAKEN_BACK);
    renderApp("/students/3");

    const latest = await termBlock("الفصل الأول 2027-2028");
    expect(latest).toHaveTextContent("أُلغي بالتعليق الأكاديمي");
    expect(
      screen.queryByRole("link", { name: t("registrationCorrection.open") }),
    ).not.toBeInTheDocument();
  });
});
