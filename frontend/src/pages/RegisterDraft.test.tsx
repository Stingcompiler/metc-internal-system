/**
 * A term's registration prepared without a connection (developer's decision of 2026-12-11:
 * reading and preparing work offline, and nothing reaches the server but by the employee).
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { keepDraft, readDraft, registrationDraft } from "../api/drafts";
import type { RegistrationValues } from "../api/drafts";
import { ask, markOutOfReach } from "../api/reach";
import { t } from "../i18n";
import { ADMIN, renderAppAsBuilt, serveList, serverFor } from "../test/app";
import { apiError, json, noAnswer } from "../test/server";
import type { FakeServer } from "../test/server";
import { CLOSED, NOTHING_OWED, STATEMENT, STUDENT, TERM_1, TERM_2, YEAR } from "../test/students";

const ROUTE = "/students/3/enrollments/9/register";
const COMMAND = "/students/enrollments/9/registrations/";
const FIRST_TERM = "الفصل الأول 2026-2027";
const term = (base: typeof TERM_1) => ({
  id: base.id,
  half: base.half,
  half_label: base.half_label,
  actual_start: null,
  cutoff_date: null,
  effective_cutoff: null,
});
const OPEN_YEAR = { ...YEAR, terms: [term(TERM_1), term(TERM_2)] };
const PREPARED: RegistrationValues = {
  student: { id: STUDENT.id, name: STUDENT.name_ar, number: STUDENT.system_no },
  enrollmentId: 9,
  termId: "11",
  termLabel: FIRST_TERM,
  semester: "1",
};

/** A registrar's desk with the student's file and statement at hand. */
function desk(statement: unknown = NOTHING_OWED): FakeServer {
  const server = serverFor(["students.read", "students.write"]);
  server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
  server.on("GET", "/students/3/", () => json(STUDENT));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  server.on("GET", "/college/years/", () => json([OPEN_YEAR, CLOSED]));
  serveList(server, "/permits/", [], "enrollment=9");
  serveList(server, "/students/", []);
  return server;
}

/** The line goes: no request is answered, and the app has noticed. */
async function cut(server: FakeServer) {
  server.on("GET", "/health/", noAnswer);
  server.on("POST", COMMAND, noAnswer);
  await act(async () => {
    markOutOfReach();
    await Promise.resolve();
  });
}

const termField = () => screen.findByLabelText(t("register.term"));
const kept = () => readDraft<RegistrationValues>(registrationDraft(9), ADMIN.id);

describe("a term's registration while the server is out of reach", () => {
  it("is kept on the device as a draft, and nothing is registered", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);
    await termField();

    await cut(server);
    expect(await screen.findByText(t("register.offline"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("register.submit") })).not.toBeInTheDocument();
    await user.selectOptions(await termField(), FIRST_TERM);
    await user.click(screen.getByRole("button", { name: t("register.keepDraft") }));

    const said = await screen.findByText(new RegExp(t("register.draftKept")));
    expect(said).toHaveTextContent(t("register.draftSendLater"));
    expect(said).toHaveTextContent(FIRST_TERM);
    expect(server.callsTo("POST", COMMAND)).toEqual([]);
    expect((await kept())?.values).toEqual(PREPARED);
  });

  it("asks for both choices before keeping anything", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);
    await termField();
    await cut(server);

    await user.click(await screen.findByRole("button", { name: t("register.keepDraft") }));

    expect(await screen.findAllByText(t("field.required"))).not.toHaveLength(0);
    expect(await kept()).toBeNull();
  });

  it("keeps the choices when the answer to the registration never comes", async () => {
    const server = desk();
    server.on("POST", COMMAND, noAnswer);
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);
    server.on("GET", "/health/", noAnswer);

    await user.selectOptions(await termField(), FIRST_TERM);
    await user.click(screen.getByRole("button", { name: t("register.submit") }));

    expect(await screen.findByText(new RegExp(t("register.draftKept")))).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect((await kept())?.values).toEqual(PREPARED);
  });
});

describe("a registration draft once the server answers", () => {
  it("is sent by the employee's button, never by itself, and is then held no more", async () => {
    const server = desk();
    await keepDraft(registrationDraft(9), ADMIN.id, PREPARED);
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);
    await termField();
    await cut(server);
    expect(await screen.findByText(new RegExp(t("register.draftRestored")))).toHaveTextContent(
      t("register.draftSendLater"),
    );

    // The line is back: the form says the draft can be sent, and sends nothing.
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    server.on("POST", COMMAND, () => json(STATEMENT, 201));
    await act(async () => {
      await ask();
    });
    expect(await screen.findByText(new RegExp(t("register.draftRestored")))).toHaveTextContent(
      t("register.draftSendNow"),
    );
    expect(await termField()).toHaveValue("11");
    expect(screen.getByLabelText(t("register.semester"))).toHaveValue("1");
    expect(server.callsTo("POST", COMMAND)).toEqual([]);

    await user.click(screen.getByRole("button", { name: t("register.submit") }));

    expect(await screen.findByText(t("register.done"))).toBeInTheDocument();
    expect(server.callsTo("POST", COMMAND).map((call) => call.body)).toEqual([
      { term_id: 11, semester_no: 1 },
    ]);
    expect(await kept()).toBeNull();
  });

  it("stays on the device when the server refuses it, to be corrected and sent again", async () => {
    const server = desk();
    server.on("POST", COMMAND, () =>
      apiError(409, "REGISTRATION_BLOCKED", "على الطالب طلب تجميد ينتظر السداد."),
    );
    await keepDraft(registrationDraft(9), ADMIN.id, PREPARED);
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);

    await user.click(await screen.findByRole("button", { name: t("register.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("طلب تجميد");
    expect((await kept())?.values).toEqual(PREPARED);
  });

  it("says its term is no longer offered when the student was registered in it meanwhile", async () => {
    // STATEMENT: registered in the first term of 2026-2027 already.
    desk(STATEMENT);
    await keepDraft(registrationDraft(9), ADMIN.id, PREPARED);
    const user = userEvent.setup();
    renderAppAsBuilt(ROUTE);

    expect(await screen.findByText(new RegExp(t("register.draftOutdated")))).toBeInTheDocument();
    expect(await termField()).toHaveValue("");

    await user.click(screen.getByRole("button", { name: t("register.draftDiscard") }));

    await waitFor(() =>
      expect(screen.queryByText(new RegExp(t("register.draftOutdated")))).not.toBeInTheDocument(),
    );
    expect(await kept()).toBeNull();
  });
});

describe("the drafts an account has not sent", () => {
  it("are listed with the students, each leading back to its form", async () => {
    desk();
    await keepDraft(registrationDraft(9), ADMIN.id, PREPARED);
    const user = userEvent.setup();
    renderAppAsBuilt("/students");

    const list = await screen.findByRole("region", { name: t("drafts.title") });
    expect(list).toHaveTextContent(t("drafts.hint"));
    expect(list).toHaveTextContent(
      `${t("drafts.registration")}: ${STUDENT.name_ar} (${STUDENT.system_no}) · ${FIRST_TERM}`,
    );
    await user.click(within(list).getByRole("link", { name: t("drafts.open") }));

    expect(await termField()).toHaveValue("11");
    expect(screen.getByText(new RegExp(t("register.draftRestored")))).toBeInTheDocument();
  });

  it("are not shown to another account on the device, and no list is drawn for none", async () => {
    desk();
    await keepDraft(registrationDraft(9), ADMIN.id + 1, PREPARED);
    renderAppAsBuilt("/students");

    await screen.findByRole("heading", { level: 1, name: t("students.title") });
    await screen.findByRole("searchbox", { name: t("students.search") });
    expect(screen.queryByRole("region", { name: t("drafts.title") })).not.toBeInTheDocument();
  });
});
