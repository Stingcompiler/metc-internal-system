import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { STATEMENT, STUDENT, TERM_2 } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];
const ROUTE = "/students/3/enrollments/9/registration-correction";
const COMMAND = "/students/registrations/22/correct/";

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
    expect(current).toHaveTextContent("الفصل الدراسي ٥");
    expect(current).toHaveTextContent("بانتظار المراجعة");
    const before = screen.getByRole("region", { name: t("registrationCorrection.before") });
    expect(before).toHaveTextContent("الفصل الثاني 2026-2027");
    expect(before).toHaveTextContent("الفصل الدراسي ٤");
    // A repeat starts again from the first semester of the level before.
    expect(screen.getByRole("radio", { name: /إعادة المستوى/ })).toBeEnabled();
    expect(screen.getByText(/الفصل الدراسي ٣ · المستوى ٢/)).toBeInTheDocument();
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
    await user.type(reference(), "  كشف اصطناعي ٧ ");
    await user.type(reason(), " قرار لجنة النتائج ");
    await user.click(submit());

    expect(await screen.findByText(t("registrationCorrection.done"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
    // On arrival, not after a read of the file's own: the old semester is never shown.
    const latest = screen.getByRole("region", { name: "الفصل الأول 2027-2028" });
    expect(latest).toHaveTextContent("الفصل الدراسي ٣");
    expect(latest).toHaveTextContent("معيد");
    expect(server.callsTo("POST", COMMAND)[0]?.body).toEqual({
      outcome: "repeat",
      reference: "كشف اصطناعي ٧",
      reason: "قرار لجنة النتائج",
    });
  });

  it("approves the move as it was opened", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => json(STUDENT));
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.click(await screen.findByRole("radio", { name: /اعتماد الترحيل/ }));
    await user.type(reference(), "كشف اصطناعي ٨");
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
    await user.type(reference(), "كشف اصطناعي ٧");
    await user.type(reason(), "قرار لجنة النتائج");
    await user.click(submit());

    expect(await screen.findByRole("alert")).toHaveTextContent("فلا تصحيح");
    expect(screen.getByRole("radio", { name: /إعادة المستوى/ })).toBeChecked();
    expect(reference()).toHaveValue("كشف اصطناعي ٧");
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
