import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatCount } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { STATEMENT, STUDENT, TERM_1, TERM_2, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const ROUTE = "/students/3/enrollments/9/past-terms";
const COMMAND = "/students/enrollments/9/past-terms/correct/";

function past(semester: number, decision = "approved") {
  return {
    term: {
      ...TERM_1,
      id: 100 + semester,
      year_id: 50 + Math.ceil(semester / 2),
      year_name: `${2018 + Math.ceil(semester / 2)}-${2019 + Math.ceil(semester / 2)}`,
      half: semester % 2 === 1 ? 1 : 2,
    },
    registration: {
      ...STATEMENT.terms[0]!.registration!,
      id: 200 + semester,
      semester_no: semester,
      level_no: Math.ceil(semester / 2),
      kind: "historical",
      kind_label: "تاريخي",
      academic_decision: decision,
      payment_status: "unregistered",
    },
    charges: [],
    net: "0.00",
    paid: "0.00",
    remaining: "0.00",
  };
}

/** Eight past terms of an eight-semester program: nothing can follow them. */
const EIGHT = {
  ...STATEMENT,
  terms: [1, 2, 3, 4, 5, 6, 7, 8].map((n) => past(n)),
  net: "0.00",
  paid: "0.00",
  remaining: "0.00",
};

function desk(statement: unknown = EIGHT, permissions: string[] = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(STUDENT));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

describe("correcting the semester an old student studies now", () => {
  it("is offered on a file that has past terms alone, to a writer", async () => {
    desk();
    const { unmount } = renderApp("/students/3");
    expect(await screen.findByRole("link", { name: t("pastTerms.open") })).toHaveAttribute(
      "href",
      ROUTE,
    );
    unmount();

    desk(EIGHT, ["students.read"]);
    renderApp("/students/3");
    await screen.findByRole("heading", { level: 1, name: STUDENT.name_ar });
    expect(screen.queryByRole("link", { name: t("pastTerms.open") })).toBeNull();
  });

  it("is not offered once the student is registered in a term", async () => {
    desk(STATEMENT);
    renderApp("/students/3");
    const card = await screen.findByRole("region", { name: new RegExp(`^${t("enrollment.title")}:`) });
    await within(card).findByRole("link", { name: t("enrollment.register") });
    await within(card).findAllByRole("region", { name: /2026-2027/ });
    expect(screen.queryByRole("link", { name: t("pastTerms.open") })).toBeNull();
  });

  it("gives back what a correction took: a semester after those standing, as far as was cancelled", async () => {
    const server = desk({
      ...EIGHT,
      terms: [...[1, 2, 3, 4, 5].map((n) => past(n)), ...[6, 7, 8].map((n) => past(n, "cancelled"))],
    });
    server.on("POST", COMMAND, () => json(STUDENT));
    const user = userEvent.setup();
    renderApp(ROUTE);

    const semester = await screen.findByLabelText(t("pastTerms.semester"));
    // The sixth is where the student stands already; the seventh and eighth give terms back.
    expect(within(semester).getAllByRole("option").map((option) => option.getAttribute("value"))).toEqual(
      ["", "1", "2", "3", "4", "5", "7", "8"],
    );
    await user.selectOptions(semester, "7");
    expect(
      screen.getByText(new RegExp(`${t("pastTerms.willRestore")} ${formatCount(1)}\\.`)),
    ).toBeVisible();
    await user.type(screen.getByLabelText(t("pastTerms.reason")), "أتمّ السادس");
    await user.type(screen.getByLabelText(t("pastTerms.reference")), "كشف 13");
    await user.click(screen.getByRole("button", { name: t("pastTerms.submit") }));

    expect(await screen.findByText(t("pastTerms.done"))).toBeVisible();
    expect(server.callsTo("POST", COMMAND)[0]?.body).toMatchObject({ current_semester: 7 });
  });

  it("says how many terms it takes back, sends the semester with why, and says it is done", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => json(STUDENT));
    const user = userEvent.setup();
    renderApp(ROUTE);

    const semester = await screen.findByLabelText(t("pastTerms.semester"));
    expect(screen.getByText(t("pastTerms.none"))).toBeVisible();
    await user.selectOptions(semester, "6");
    expect(
      screen.getByText(new RegExp(`${t("pastTerms.willCancel")} ${formatCount(3)}\\.`)),
    ).toBeVisible();
    await user.type(screen.getByLabelText(t("pastTerms.reason")), "توقف عن الدراسة عامين");
    await user.type(screen.getByLabelText(t("pastTerms.reference")), "كشف 12");
    await user.click(screen.getByRole("button", { name: t("pastTerms.submit") }));

    expect(await screen.findByText(t("pastTerms.done"))).toBeVisible();
    expect(server.callsTo("POST", COMMAND)[0]?.body).toEqual({
      current_semester: 6,
      reason: "توقف عن الدراسة عامين",
      reference: "كشف 12",
    });
  });

  it("asks for the semester, the reason and the reference before sending", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("button", { name: t("pastTerms.submit") }));

    expect(await screen.findAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", COMMAND)).toHaveLength(0);
  });

  it("shows what the server refuses", async () => {
    const server = desk();
    const refusal = "للطالب قيد في فصل بعد فصوله السابقة، فيُصحَّح ذلك القيد على قرار المراجعة.";
    server.on("POST", COMMAND, () => apiError(409, "REGISTERED_SINCE", refusal));
    const user = userEvent.setup();
    renderApp(ROUTE);
    await user.selectOptions(await screen.findByLabelText(t("pastTerms.semester")), "5");
    await user.type(screen.getByLabelText(t("pastTerms.reason")), "سبب");
    await user.type(screen.getByLabelText(t("pastTerms.reference")), "مرجع");

    await user.click(screen.getByRole("button", { name: t("pastTerms.submit") }));

    expect(await screen.findByText(refusal)).toBeVisible();
  });

  it("has nothing to correct on a file registered since", async () => {
    desk(STATEMENT);
    renderApp(ROUTE);
    expect(await screen.findByText(t("pastTerms.notHere"))).toBeVisible();
  });
});

describe("the register form after a correction", () => {
  it("proposes the semester after the last term still standing, not after a cancelled one", async () => {
    const term = (base: typeof TERM_1) => ({
      id: base.id,
      half: base.half,
      half_label: base.half_label,
      actual_start: null,
      cutoff_date: null,
      effective_cutoff: null,
    });
    // Four standing and four cancelled: the fifth semester follows, in the first term.
    const server = desk({
      ...EIGHT,
      terms: [...[1, 2, 3, 4].map((n) => past(n)), ...[5, 6, 7, 8].map((n) => past(n, "cancelled"))],
    });
    server.on("GET", "/college/years/", () => json([{ ...YEAR, terms: [term(TERM_1), term(TERM_2)] }]));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/register");

    const chooseTerm = await screen.findByLabelText(t("register.term"));
    await screen.findAllByRole("option", { name: /2026-2027/ });
    await user.selectOptions(chooseTerm, String(TERM_1.id));

    expect(screen.getByLabelText(t("register.semester"))).toHaveValue("5");
  });
});
