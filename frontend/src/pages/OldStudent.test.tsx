import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { ADMISSION_DRAFT, OLD_STUDENT_DRAFT, readDraft } from "../api/drafts";
import { ADMIN, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import {
  BRIEF,
  CLOSED,
  FOREIGN,
  IT,
  NOTHING_OWED,
  PROGRAM,
  RETIRED,
  STUDENT,
  SUDANESE,
  TARIFFS,
  YEAR,
} from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const OLD = "/students/old/";

function terms(first: number) {
  return [
    { id: first, half: 1, half_label: "الفصل الأول" },
    { id: first + 1, half: 2, half_label: "الفصل الثاني" },
  ];
}
// The open year and two the college closed before the system.
const THIS_YEAR = { ...YEAR, terms: terms(51) };
const LAST_YEAR = { ...CLOSED, terms: terms(41) };
const YEAR_BEFORE = { ...CLOSED, id: 3, start_year: 2024, name: "2024-2025", terms: terms(31) };

function desk(years: unknown[] = [THIS_YEAR, LAST_YEAR, YEAR_BEFORE]): FakeServer {
  const server = serverFor(REGISTRAR);
  server.on("GET", "/college/departments/", () => json([IT]));
  server.on("GET", "/college/years/", () => json(years));
  server.on("GET", "/students/certificate-types/", () => json([SUDANESE, FOREIGN]));
  serveList(server, "/college/programs/", [PROGRAM, RETIRED], "department=1");
  server.on("GET", "/college/programs/7/tariffs/", () => json(TARIFFS));
  return server;
}

/** Everything but the past terms and the tuition, typed as a registrar would. */
async function fill(user: UserEvent, admitted = "2024-2025") {
  const program = await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
  await user.selectOptions(screen.getByLabelText(t("enrollment.program")), program);
  await user.selectOptions(screen.getByLabelText(t("enrollment.admissionYear")), admitted);
  await screen.findByRole("option", { name: /شهادة سودانية/ });
  await user.selectOptions(screen.getByLabelText(t("student.certificateType")), "1");
  await user.type(screen.getByLabelText(t("student.certificateDate")), "2024-07-01");
  await user.type(screen.getByLabelText(t("student.nameAr")), "منى أحمد علي");
  await user.type(screen.getByLabelText(t("student.nameEn")), "Mona Ahmed Ali");
  await user.type(screen.getByLabelText(t("student.birthDate")), "2005-03-15");
  await user.type(screen.getByLabelText(t("student.nationality")), "سودانية");
  await user.selectOptions(screen.getByLabelText(t("student.idKind")), "national_id");
  await user.type(screen.getByLabelText(t("student.idNo")), "A1234567");
  await user.type(screen.getByLabelText(t("student.phone")), "0912345678");
  await user.type(screen.getByLabelText(t("student.guardianName")), "أحمد علي");
  await user.type(screen.getByLabelText(t("student.guardianPhone")), "0912000000");
}

const past = () => screen.getByRole("group", { name: t("old.terms") });
const submit = (user: UserEvent) =>
  user.click(screen.getByRole("button", { name: t("old.submit") }));

describe("adding an old student", () => {
  it("is offered beside a new admission to whoever writes files, and to no one else", async () => {
    const server = desk();
    serveList(server, "/students/", [BRIEF]);
    const { unmount } = renderApp("/students");

    expect(await screen.findByRole("link", { name: t("old.link") })).toHaveAttribute(
      "href",
      "/students/old/new",
    );
    unmount();

    const finance = serverFor(["students.read"]);
    serveList(finance, "/students/", [BRIEF]);
    const list = renderApp("/students");
    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("old.link") })).not.toBeInTheDocument();
    list.unmount();
    renderApp("/students/old/new");
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });

  it("opens the file with each past term in its semester, and says what comes next", async () => {
    const server = desk();
    server.on("POST", OLD, () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      serveList(server, "/permits/", [], "enrollment=9");
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/old/new");

    expect(await screen.findByRole("heading", { level: 1, name: t("old.title") })).toBeVisible();
    await fill(user);
    // The tariff is of this year's cohort, so an older cohort's tuition starts empty.
    const tuition = await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) });
    expect(tuition).toHaveValue("");
    await user.type(tuition, "450000");
    for (const name of [
      "2024-2025 · الفصل الأول",
      "2024-2025 · الفصل الثاني",
      "2025-2026 · الفصل الأول",
      "2025-2026 · الفصل الثاني",
    ]) {
      await user.click(within(past()).getByRole("checkbox", { name }));
    }
    // Each term takes the semester after the one before it; a repeated one is chosen by hand.
    const last = within(past()).getByLabelText(`${t("old.semester")}: 2025-2026 · الفصل الثاني`);
    expect(last).toHaveValue("4");
    expect(within(last).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "2",
      "4",
      "6",
      "8",
    ]);
    await user.selectOptions(
      within(past()).getByLabelText(`${t("old.semester")}: 2025-2026 · الفصل الأول`),
      "1",
    );
    await user.selectOptions(last, "2");
    await submit(user);

    await waitFor(() => expect(server.callsTo("POST", OLD)).toHaveLength(1));
    expect(server.callsTo("POST", OLD)[0]?.body).toMatchObject({
      program_id: 7,
      admission_year_id: 3,
      study_start_year_id: null,
      tuition_annual: "450000.00",
      registrations: [
        { term_id: 31, semester_no: 1 },
        { term_id: 32, semester_no: 2 },
        { term_id: 41, semester_no: 1 },
        { term_id: 42, semester_no: 2 },
      ],
      name_ar: "منى أحمد علي",
      docs_complete: true,
    });
    // No present term chosen: none is sent, and the file says where the student is registered.
    expect(server.callsTo("POST", OLD)[0]?.body).not.toHaveProperty("term_id");
    expect(server.callsTo("POST", OLD)[0]?.body).not.toHaveProperty("semester_no");
    expect(server.callsTo("POST", "/students/")).toEqual([]);
    expect(await screen.findByText(t("old.done"))).toBeVisible();
    expect(screen.queryByText(t("register.done"))).not.toBeInTheDocument();
    expect(screen.queryByText(t("student.admitted"))).not.toBeInTheDocument();
  });

  it("registers the present term with the file, in the semester after the last past one", async () => {
    const server = desk();
    server.on("POST", OLD, () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      serveList(server, "/permits/", [], "enrollment=9");
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/old/new");

    const now = () => screen.getByRole("group", { name: t("admit.register") });
    const term = () => within(now()).getByLabelText(t("register.term"));
    // Until the year study began is known, no term is offered.
    await screen.findByRole("heading", { level: 1, name: t("old.title") });
    expect(within(term()).getAllByRole("option")).toHaveLength(1);
    await fill(user);
    await user.type(
      await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) }),
      "450000",
    );
    for (const name of [
      "2024-2025 · الفصل الأول",
      "2024-2025 · الفصل الثاني",
      "2025-2026 · الفصل الأول",
      "2025-2026 · الفصل الثاني",
    ]) {
      await user.click(within(past()).getByRole("checkbox", { name }));
    }
    expect(within(now()).getByText(t("old.registerHint"))).toBeVisible();
    // The terms of the open year only: a closed year's term is a past one.
    expect(
      within(term())
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      t("admit.registerLater"),
      `الفصل الأول ${THIS_YEAR.name}`,
      `الفصل الثاني ${THIS_YEAR.name}`,
    ]);
    expect(within(now()).queryByLabelText(t("register.semester"))).not.toBeInTheDocument();

    await user.selectOptions(term(), "51");
    const semester = within(now()).getByLabelText(t("register.semester"));
    expect(semester).toHaveValue("5");
    await submit(user);

    await waitFor(() => expect(server.callsTo("POST", OLD)).toHaveLength(1));
    expect(server.callsTo("POST", OLD)[0]?.body).toMatchObject({
      registrations: [
        { term_id: 31, semester_no: 1 },
        { term_id: 32, semester_no: 2 },
        { term_id: 41, semester_no: 3 },
        { term_id: 42, semester_no: 4 },
      ],
      term_id: 51,
      semester_no: 5,
    });
    expect(await screen.findByText(t("old.doneRegistered"))).toBeVisible();
    expect(screen.getByText(t("register.done"))).toBeVisible();
    expect(screen.queryByText(t("old.done"))).not.toBeInTheDocument();
  });

  it("asks for the semester of a present term that does not follow the past ones", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/old/new");

    await fill(user);
    await user.type(
      await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) }),
      "450000",
    );
    // One past term, the first: the second term of the open year is no semester 2 by itself.
    await user.click(within(past()).getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }));
    const now = screen.getByRole("group", { name: t("admit.register") });
    await user.selectOptions(within(now).getByLabelText(t("register.term")), "51");
    const semester = within(now).getByLabelText(t("register.semester"));
    expect(semester).toHaveValue("");
    await submit(user);

    expect(semester).toHaveAccessibleDescription(new RegExp(t("field.required")));
    expect(server.callsTo("POST", OLD)).toEqual([]);
  });

  it("lists the terms of closed years only, from the year study began", async () => {
    desk();
    const user = userEvent.setup();
    renderApp("/students/old/new");

    await fill(user);
    const names = () =>
      within(past())
        .getAllByRole("checkbox")
        .map((box) => box.closest("label")?.textContent);
    expect(names()).toEqual([
      "2024-2025 · الفصل الأول",
      "2024-2025 · الفصل الثاني",
      "2025-2026 · الفصل الأول",
      "2025-2026 · الفصل الثاني",
    ]);

    await user.selectOptions(screen.getByLabelText(t("old.studyStart")), "2025-2026");
    expect(names()).toEqual(["2025-2026 · الفصل الأول", "2025-2026 · الفصل الثاني"]);
    // A program the college stopped still has the students who studied in it.
    expect(
      within(screen.getByLabelText(t("enrollment.program"))).getByRole("option", {
        name: "برنامج موقوف (بكالوريوس)",
      }),
    ).toBeInTheDocument();
  });

  it("keeps its draft with the terms ticked, apart from a new admission's", async () => {
    desk();
    const user = userEvent.setup();
    const view = renderApp("/students/old/new");

    await fill(user);
    await user.click(within(past()).getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }));
    await screen.findByRole("note", { name: t("draft.kept") });
    await waitFor(async () =>
      expect(
        (await readDraft<{ past: Record<string, string> }>(OLD_STUDENT_DRAFT, ADMIN.id))?.values
          .past,
      ).toEqual({ "31": "1" }),
    );
    expect(await readDraft(ADMISSION_DRAFT, ADMIN.id)).toBeNull();

    view.unmount();
    renderApp("/students/old/new");
    expect(
      await within(await screen.findByRole("group", { name: t("old.terms") })).findByRole(
        "checkbox",
        { name: "2024-2025 · الفصل الأول" },
      ),
    ).toBeChecked();
    expect(screen.getByLabelText(t("student.idNo"))).toHaveValue("");
  });

  it("asks for a past term and the tuition, and sends nothing without them", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/old/new");

    await fill(user);
    await submit(user);

    expect(within(past()).getByText(t("old.termsRequired"))).toBeVisible();
    expect(
      screen.getByRole("textbox", { name: new RegExp(t("admit.tuition")) }),
    ).toHaveAccessibleDescription(new RegExp(t("field.required")));
    expect(server.callsTo("POST", OLD)).toEqual([]);
  });

  it("says so when no year is closed, and shows what the server refuses", async () => {
    const server = desk([THIS_YEAR]);
    const user = userEvent.setup();
    const { unmount } = renderApp("/students/old/new");
    expect(await screen.findByText(t("old.noClosedYear"))).toBeVisible();
    unmount();

    const refusing = desk();
    refusing.on("POST", OLD, () =>
      apiError(400, "TERM_YEAR_OPEN", "الفصول السابقة من أعوام مغلقة."),
    );
    renderApp("/students/old/new");
    await fill(user);
    await user.type(
      await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) }),
      "450000",
    );
    await user.click(within(past()).getByRole("checkbox", { name: "2024-2025 · الفصل الأول" }));
    await submit(user);

    expect(await screen.findByText("الفصول السابقة من أعوام مغلقة.")).toBeVisible();
    expect(server.callsTo("POST", OLD)).toEqual([]);
  });
});
