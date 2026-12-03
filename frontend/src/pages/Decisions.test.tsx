import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { DEATH, FREEZE_CANCELLED, FREEZE_WAITING } from "../test/decisions";
import { PERMIT } from "../test/permits";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { ENROLLMENT, NOTHING_OWED, STATEMENT, STUDENT, TERM_2 } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read", "payments.collect"];

const DECISIONS = "/students/enrollments/9/decisions/";

function withStatus(admin_status: string) {
  return { ...STUDENT, enrollments: [{ ...ENROLLMENT, admin_status }] };
}

/** Both terms registered: the second is the latest. */
const TWO_TERMS = {
  ...STATEMENT,
  terms: STATEMENT.terms.map((entry) => ({
    ...entry,
    registration: entry.registration ?? { ...STATEMENT.terms[0]?.registration, id: 22 },
  })),
};

/** The registrar has the file open with its statement, its permits and its decisions. */
function desk({
  permissions = REGISTRAR,
  student = STUDENT as unknown,
  statement = STATEMENT as unknown,
  decisions = [] as unknown[],
} = {}): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", DECISIONS, () => json(decisions));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

async function statusArea() {
  const enrollment = await screen.findByRole("region", { name: /علوم الحاسوب/ });
  await within(enrollment).findByRole("heading", { name: t("decisions.title") });
  return enrollment;
}

function posts(server: FakeServer, path: string) {
  return server.callsTo("POST", path).map((call) => call.body as Record<string, unknown>);
}

describe("the status decisions in the file", () => {
  it("says an enrollment has none yet and offers an active one withdrawal and freeze", async () => {
    desk();
    renderApp("/students/3");

    const area = await statusArea();
    expect(await within(area).findByText(t("decisions.none"))).toBeInTheDocument();
    expect(within(area).getByRole("link", { name: t("decisions.withdraw") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/withdrawal",
    );
    expect(within(area).getByRole("link", { name: t("decisions.freeze") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/freeze",
    );
    expect(within(area).getByRole("link", { name: t("decisions.graduate") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/graduate",
    );
    expect(within(area).queryByRole("link", { name: t("decisions.unfreeze") })).toBeNull();
    expect(within(area).queryByRole("link", { name: t("decisions.return") })).toBeNull();
  });

  it("offers a frozen student unfreezing and a recorded withdrawal, not a second freeze", async () => {
    desk({ student: withStatus("frozen") });
    renderApp("/students/3");

    const area = await statusArea();
    expect(await within(area).findByRole("link", { name: t("decisions.unfreeze") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/unfreeze",
    );
    expect(within(area).getByRole("link", { name: t("decisions.withdraw") })).toBeVisible();
    expect(within(area).queryByRole("link", { name: t("decisions.freeze") })).toBeNull();
    expect(within(area).queryByRole("link", { name: t("decisions.graduate") })).toBeNull();
    expect(within(area).queryByRole("link", { name: t("decisions.return") })).toBeNull();
  });

  it("offers a suspended student the lift and a recorded withdrawal, nothing else", async () => {
    desk({ student: withStatus("financially_suspended") });
    renderApp("/students/3");

    const area = await statusArea();
    expect(await within(area).findByRole("link", { name: t("decisions.unsuspend") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/unsuspend",
    );
    expect(within(area).getByRole("link", { name: t("decisions.withdraw") })).toBeVisible();
    for (const key of [
      "decisions.freeze",
      "decisions.unfreeze",
      "decisions.return",
      "decisions.graduate",
    ] as const) {
      expect(within(area).queryByRole("link", { name: t(key) })).toBeNull();
    }
  });

  it("offers a withdrawn student the way back alone", async () => {
    desk({ student: withStatus("withdrawn"), decisions: [DEATH] });
    renderApp("/students/3");

    const area = await statusArea();
    expect(await within(area).findByRole("link", { name: t("decisions.return") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/return",
    );
    for (const key of [
      "decisions.withdraw",
      "decisions.freeze",
      "decisions.unfreeze",
      "decisions.graduate",
      "decisions.unsuspend",
    ] as const) {
      expect(within(area).queryByRole("link", { name: t(key) })).toBeNull();
    }
    const death = within(area).getByRole("article", { name: "انسحاب" });
    expect(within(death).getByText(t("decision.approved"))).toBeVisible();
    expect(within(death).getByText("وفاة")).toBeVisible();
    // Neither a term nor a timing: a recorded withdrawal says nothing of either.
    expect(within(death).queryByText(t("decisions.timing"))).toBeNull();
    expect(within(death).queryByText("—")).toBeNull();
    expect(within(death).getByText("خطاب الأسرة ١٢")).toBeVisible();
    expect(within(death).queryByRole("button", { name: t("decisions.cancel") })).toBeNull();
  });

  it("marks a transferred enrollment and offers it no decision", async () => {
    desk({ student: withStatus("transferred") });
    renderApp("/students/3");

    const area = await statusArea();
    expect(within(area).getByText(t("enrollment.transferred"))).toBeVisible();
    for (const key of [
      "decisions.withdraw",
      "decisions.freeze",
      "decisions.unfreeze",
      "decisions.graduate",
      "decisions.unsuspend",
      "decisions.return",
    ] as const) {
      expect(within(area).queryByRole("link", { name: t(key) })).toBeNull();
    }
  });

  it("shows a request waiting for its permit, and offers nothing else until it ends", async () => {
    desk({ decisions: [FREEZE_WAITING] });
    renderApp("/students/3");

    const area = await statusArea();
    const freeze = await within(area).findByRole("article", { name: "تجميد" });
    expect(within(area).getByText(t("enrollment.requestPending"))).toBeVisible();
    expect(within(freeze).getByText(t("decision.awaiting_payment"))).toBeVisible();
    expect(within(freeze).queryByText(t("withdraw.cause"))).toBeNull();
    expect(within(freeze).getByText("بعد الحد الفاصل")).toBeVisible();
    expect(within(freeze).getByText(t("decisions.waiting"))).toBeVisible();
    const permits = within(freeze).getByRole("list", { name: t("decisions.permits") });
    expect(within(permits).getByRole("link")).toHaveAttribute("href", "/permits/22");
    expect(within(permits).getByRole("link")).toHaveTextContent(t("permit.issued"));
    expect(within(area).queryByRole("link", { name: t("decisions.withdraw") })).toBeNull();
    expect(within(area).queryByRole("link", { name: t("decisions.freeze") })).toBeNull();
  });

  it("lets a reader see the decisions but neither ask nor cancel", async () => {
    desk({ permissions: FINANCE, decisions: [FREEZE_WAITING] });
    renderApp("/students/3");

    const area = await statusArea();
    await within(area).findByRole("article", { name: "تجميد" });
    expect(within(area).queryByRole("button", { name: t("decisions.cancel") })).toBeNull();
    expect(within(area).queryByRole("link", { name: t("decisions.withdraw") })).toBeNull();
  });

  it("cancels a waiting request only on a written reason, and shows it cancelled", async () => {
    const server = desk({ decisions: [FREEZE_WAITING] });
    server.on("POST", "/students/decisions/41/cancel/", () => {
      server.on("GET", DECISIONS, () => json([FREEZE_CANCELLED]));
      return json(FREEZE_CANCELLED);
    });
    const user = userEvent.setup();
    renderApp("/students/3");

    const area = await statusArea();
    const freeze = await within(area).findByRole("article", { name: "تجميد" });
    await user.click(within(freeze).getByRole("button", { name: t("decisions.cancel") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("decisions.cancel") }));
    expect(await within(dialog).findByText(t("field.required"))).toBeVisible();
    expect(posts(server, "/students/decisions/41/cancel/")).toEqual([]);

    await user.type(within(dialog).getByLabelText(t("decisions.cancelReason")), "عدل الطالب عن التجميد");
    await user.click(within(dialog).getByRole("button", { name: t("decisions.cancel") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(posts(server, "/students/decisions/41/cancel/")).toEqual([
      { reason: "عدل الطالب عن التجميد" },
    ]);
    await waitFor(() => expect(within(area).queryByText(t("enrollment.requestPending"))).toBeNull());
    const cancelled = within(area).getByRole("article", { name: "تجميد" });
    const badges = within(cancelled).getAllByText(t("decision.cancelled"));
    // The request and its permit both read cancelled.
    expect(badges).toHaveLength(2);
    expect(within(cancelled).getByText("عدل الطالب عن التجميد")).toBeVisible();
    expect(within(cancelled).queryByRole("button", { name: t("decisions.cancel") })).toBeNull();
    expect(await within(area).findByRole("link", { name: t("decisions.freeze") })).toBeVisible();
  });

  it("keeps the dialog open with the server's refusal", async () => {
    const server = desk({ decisions: [FREEZE_WAITING] });
    server.on("POST", "/students/decisions/41/cancel/", () =>
      apiError(409, "DECISION_NOT_PENDING", "الطلب معتمد، ولا يُلغى."),
    );
    const user = userEvent.setup();
    renderApp("/students/3");

    const freeze = await screen.findByRole("article", { name: "تجميد" });
    await user.click(within(freeze).getByRole("button", { name: t("decisions.cancel") }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(t("decisions.cancelReason")), "سبب");
    await user.click(within(dialog).getByRole("button", { name: t("decisions.cancel") }));

    expect(await within(dialog).findByText("الطلب معتمد، ولا يُلغى.")).toBeVisible();
  });
});

describe("asking for a withdrawal", () => {
  it("asks a voluntary one in the latest term, for a fee to be collected", async () => {
    const server = desk({ statement: TWO_TERMS });
    server.on("POST", "/students/enrollments/9/withdrawal/", () => {
      server.on("GET", DECISIONS, () => json([{ ...FREEZE_WAITING, kind: "withdrawal" }]));
      return json({ ...FREEZE_WAITING, kind: "withdrawal", kind_label: "انسحاب" }, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/withdrawal");

    await user.selectOptions(
      await screen.findByLabelText(t("withdraw.cause")),
      t("withdraw.cause.voluntary"),
    );
    expect(screen.getByLabelText(t("withdraw.term"))).toHaveValue("12");
    expect((screen.getByLabelText(t("issue.expiresOn")) as HTMLInputElement).value).toMatch(
      /^\d{4}-\d{2}-\d{2}$/,
    );
    await user.type(screen.getByLabelText(t("decisions.reason")), "سفر");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));

    expect(await screen.findByText(t("decisions.requested"))).toBeVisible();
    const [sent] = posts(server, "/students/enrollments/9/withdrawal/");
    expect(sent).toMatchObject({ cause: "voluntary", term_id: 12, reason: "سفر", reference: "" });
    expect(sent?.expires_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(sent?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
  });

  it("records a death on its reference, decided at once with nothing to pay", async () => {
    const server = desk();
    server.on("POST", "/students/enrollments/9/withdrawal/", () => json(DEATH, 201));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/withdrawal");

    await user.selectOptions(await screen.findByLabelText(t("withdraw.cause")), t("withdraw.cause.death"));
    expect(screen.queryByLabelText(t("withdraw.term"))).toBeNull();
    expect(screen.queryByLabelText(t("issue.expiresOn"))).toBeNull();
    await user.type(screen.getByLabelText(t("decisions.reason")), "توفي الطالب");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));
    expect(await screen.findByText(t("field.required"))).toBeVisible();
    expect(posts(server, "/students/enrollments/9/withdrawal/")).toEqual([]);

    await user.type(screen.getByLabelText(t("decisions.reference")), "خطاب الأسرة ١٢");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));

    expect(await screen.findByText(t("decisions.decided"))).toBeVisible();
    expect(posts(server, "/students/enrollments/9/withdrawal/")[0]).toMatchObject({
      cause: "death",
      reference: "خطاب الأسرة ١٢",
      term_id: null,
      expires_on: null,
    });
  });

  it("offers a student who is not active no voluntary withdrawal", async () => {
    desk({ student: withStatus("frozen") });
    renderApp("/students/3/enrollments/9/withdrawal");

    const cause = await screen.findByLabelText(t("withdraw.cause"));
    expect(within(cause).queryByRole("option", { name: t("withdraw.cause.voluntary") })).toBeNull();
    expect(within(cause).getByRole("option", { name: t("withdraw.cause.dropout") })).toBeVisible();
  });

  it("says a student in no term cannot withdraw by choice", async () => {
    desk({ statement: NOTHING_OWED });
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/withdrawal");

    await user.selectOptions(
      await screen.findByLabelText(t("withdraw.cause")),
      t("withdraw.cause.voluntary"),
    );
    expect(screen.getByText(t("withdraw.noTerm"))).toBeVisible();
  });

  it("shows the server's refusal and sends the same key again", async () => {
    const server = desk();
    server.on("POST", "/students/enrollments/9/withdrawal/", () =>
      apiError(409, "WITHDRAWAL_FEE_NOT_SET", "لم يُحدَّد رسم الانسحاب للعام 2026-2027."),
    );
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/withdrawal");

    await user.selectOptions(
      await screen.findByLabelText(t("withdraw.cause")),
      t("withdraw.cause.voluntary"),
    );
    await user.type(screen.getByLabelText(t("decisions.reason")), "سفر");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));
    expect(await screen.findByText("لم يُحدَّد رسم الانسحاب للعام 2026-2027.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));

    await waitFor(() => expect(posts(server, "/students/enrollments/9/withdrawal/")).toHaveLength(2));
    const [first, second] = posts(server, "/students/enrollments/9/withdrawal/");
    expect(second?.attempt_key).toBe(first?.attempt_key);
  });
});

describe("asking for a freeze", () => {
  it("freezes in the latest term registered, and says what follows", async () => {
    const server = desk({ statement: TWO_TERMS });
    server.on("POST", "/students/enrollments/9/freeze/", () => json(FREEZE_WAITING, 201));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/freeze");

    expect(await screen.findByText(t("freeze.term"))).toBeVisible();
    expect(screen.getByText("الفصل الثاني")).toBeVisible();
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));
    expect(await screen.findByText(t("field.required"))).toBeVisible();
    await user.type(screen.getByLabelText(t("decisions.reason")), "ظروف أسرية");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));

    expect(await screen.findByText(t("decisions.requested"))).toBeVisible();
    const [sent] = posts(server, "/students/enrollments/9/freeze/");
    expect(sent).toMatchObject({ term_id: 12, reason: "ظروف أسرية", reference: "" });
    expect(sent?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
  });

  it("says when it is decided at once, with nothing left to collect", async () => {
    const server = desk();
    server.on("POST", "/students/enrollments/9/freeze/", () =>
      json({ ...FREEZE_WAITING, state: "approved", permits: [] }, 201),
    );
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/freeze");

    await user.type(await screen.findByLabelText(t("decisions.reason")), "ظروف");
    await user.click(screen.getByRole("button", { name: t("decisions.submit") }));

    expect(await screen.findByText(t("decisions.decided"))).toBeVisible();
    expect(posts(server, "/students/enrollments/9/freeze/")[0]).toMatchObject({ term_id: 11 });
  });

  it("freezes no one who is in no term", async () => {
    desk({ statement: NOTHING_OWED });
    renderApp("/students/3/enrollments/9/freeze");

    expect(await screen.findByText(t("freeze.noTerm"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("decisions.submit") })).toBeNull();
  });
});

describe.each([
  ["unfreeze", "unfreeze.submit", "frozen"],
  ["return", "return.submit", "withdrawn"],
  ["unsuspend", "unsuspend.submit", "financially_suspended"],
] as const)("coming back by %s", (command, submit, from) => {
  it("is decided at once, on a reason and a reference both", async () => {
    const server = desk({ student: withStatus(from) });
    server.on("POST", `/students/enrollments/9/${command}/`, () =>
      json({ ...DEATH, kind: command }, 201),
    );
    const user = userEvent.setup();
    renderApp(`/students/3/enrollments/9/${command}`);

    await user.type(await screen.findByLabelText(t("decisions.reason")), "انتهت الظروف");
    await user.click(screen.getByRole("button", { name: t(submit) }));
    expect(await screen.findByText(t("field.required"))).toBeVisible();
    expect(posts(server, `/students/enrollments/9/${command}/`)).toEqual([]);

    await user.type(screen.getByLabelText(t("decisions.reference")), "قرار ٣");
    await user.click(screen.getByRole("button", { name: t(submit) }));

    expect(await screen.findByText(t("decisions.decided"))).toBeVisible();
    expect(posts(server, `/students/enrollments/9/${command}/`)).toEqual([
      { reason: "انتهت الظروف", reference: "قرار ٣" },
    ]);
  });
});

/** In the second term, in the last semester of a program of eight: one who may graduate. */
const FINISHING = {
  ...STATEMENT,
  terms: STATEMENT.terms.map((entry, index) => ({
    ...entry,
    registration:
      index === 0
        ? { ...entry.registration, semester_no: 7 }
        : { ...STATEMENT.terms[0]?.registration, id: 22, semester_no: 8 },
  })),
};

/** The program ends on the semester the student is registered in now. */
function endingOn(last_semester_no: number) {
  return {
    ...STUDENT,
    enrollments: [{ ...ENROLLMENT, program: { ...ENROLLMENT.program, last_semester_no } }],
  };
}

const GRADUATION = {
  ...DEATH,
  id: 43,
  kind: "graduation",
  kind_label: "تخرج",
  cause: "",
  cause_label: "—",
  term: TERM_2,
  reason: "أكمل متطلبات البرنامج",
  reference: "قرار ٤",
};

describe("documenting a graduation", () => {
  it("documents it from the last semester on a reference, and says the debt stays", async () => {
    const server = desk({ statement: FINISHING });
    server.on("POST", "/students/enrollments/9/graduate/", () => {
      server.on("GET", "/students/3/", () => json(withStatus("graduated")));
      server.on("GET", DECISIONS, () => json([GRADUATION]));
      return json(GRADUATION, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/graduate");

    expect(await screen.findByText(t("graduate.term"))).toBeVisible();
    expect(screen.getByText("الفصل الثاني")).toBeVisible();
    expect(screen.getByText(t("graduate.semester")).nextSibling).toHaveTextContent("٨");
    expect(screen.getByText(t("program.lastSemester")).nextSibling).toHaveTextContent("٨");
    expect(screen.getByText(t("graduate.remaining")).nextSibling).toHaveTextContent(
      "٥٥٠٬٠٠٠ ج.س",
    );
    expect(screen.getByText(t("graduate.debt"))).toBeVisible();
    await user.type(screen.getByLabelText(t("decisions.reason")), "أكمل متطلبات البرنامج");
    await user.click(screen.getByRole("button", { name: t("graduate.submit") }));
    expect(await screen.findByText(t("field.required"))).toBeVisible();
    expect(posts(server, "/students/enrollments/9/graduate/")).toEqual([]);

    await user.type(screen.getByLabelText(t("decisions.reference")), "قرار ٤");
    await user.click(screen.getByRole("button", { name: t("graduate.submit") }));

    expect(await screen.findByText(t("decisions.decided"))).toBeVisible();
    expect(posts(server, "/students/enrollments/9/graduate/")).toEqual([
      { reason: "أكمل متطلبات البرنامج", reference: "قرار ٤" },
    ]);
    const area = await statusArea();
    const graduation = await within(area).findByRole("article", { name: "تخرج" });
    expect(within(graduation).getByText("قرار ٤")).toBeVisible();
    expect(within(area).getByText(t("enrollment.graduated"))).toBeVisible();
  });

  it("documents no one before the last semester of the program", async () => {
    desk();
    renderApp("/students/3/enrollments/9/graduate");

    expect(await screen.findByText(t("graduate.notLast"))).toBeVisible();
    expect(screen.getByText(t("graduate.semester")).nextSibling).toHaveTextContent("٣");
    expect(screen.queryByRole("button", { name: t("graduate.submit") })).toBeNull();
  });

  it("waits on the college for a program that ends in the first term", async () => {
    desk({ student: endingOn(3) });
    renderApp("/students/3/enrollments/9/graduate");

    expect(await screen.findByText(t("graduate.firstTerm"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("graduate.submit") })).toBeNull();
  });

  it("documents no one who is in no term", async () => {
    desk({ statement: NOTHING_OWED });
    renderApp("/students/3/enrollments/9/graduate");

    expect(await screen.findByText(t("graduate.noTerm"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("graduate.submit") })).toBeNull();
  });

  it("shows the server's refusal", async () => {
    const server = desk({ statement: FINISHING });
    server.on("POST", "/students/enrollments/9/graduate/", () =>
      apiError(409, "DECISION_PENDING", "للطالب طلب بانتظار السداد."),
    );
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/graduate");

    await user.type(await screen.findByLabelText(t("decisions.reason")), "أكمل");
    await user.type(screen.getByLabelText(t("decisions.reference")), "قرار ٤");
    await user.click(screen.getByRole("button", { name: t("graduate.submit") }));

    expect(await screen.findByText("للطالب طلب بانتظار السداد.")).toBeVisible();
  });

  it.each([
    ["graduated", true],
    ["frozen", false],
    ["withdrawn", false],
    ["financially_suspended", false],
  ])("offers a %s student a permit for what is owed: %s", async (status, offered) => {
    desk({ student: withStatus(status) });
    renderApp("/students/3");

    const area = await statusArea();
    const link = within(area).queryByRole("link", { name: t("enrollment.issuePermit") });
    expect(link !== null).toBe(offered);
    // A graduate is asked nothing more.
    if (status === "graduated") {
      expect(within(area).queryByRole("link", { name: t("decisions.withdraw") })).toBeNull();
      expect(within(area).queryByRole("link", { name: t("decisions.graduate") })).toBeNull();
    }
  });
});

describe("who may ask", () => {
  it.each(["withdrawal", "freeze", "unfreeze", "return", "graduate", "unsuspend"])(
    "sends a reader home from the %s form",
    async (form) => {
      desk({ permissions: FINANCE });
      renderApp(`/students/3/enrollments/9/${form}`);

      expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    },
  );
});

describe("a permit of a request", () => {
  it("is cancelled with its request from the file, not on its own", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/22/", () =>
      json({ ...PERMIT, id: 22, kind: "freeze", kind_label: "تجميد" }),
    );
    renderApp("/permits/22");

    expect(await screen.findByText(t("permit.ofRequest"), { exact: false })).toBeVisible();
    expect(screen.getByRole("link", { name: t("permit.openFile") })).toHaveAttribute(
      "href",
      "/students/3",
    );
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
  });
});
