import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import {
  CLOSED,
  ENROLLMENT,
  EXAMINEE,
  EXAMINEE_ENDED,
  LISTED,
  NEXT,
  NOTHING_OWED,
  STATEMENT,
  STUDENT,
  TERM_1,
  TERM_2,
  YEAR,
} from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];

function term(base: typeof TERM_1, yearId = 5) {
  return {
    id: base.id + (yearId - 5) * 10,
    half: base.half,
    half_label: base.half_label,
    actual_start: null,
    cutoff_date: null,
    effective_cutoff: null,
  };
}
const OPEN_YEAR = { ...YEAR, terms: [term(TERM_1), term(TERM_2)] };
const NEXT_YEAR = {
  ...YEAR,
  id: 6,
  start_year: 2027,
  name: "2027-2028",
  terms: [term(TERM_1, 6), term(TERM_2, 6)],
};
const LAST_YEAR = { ...CLOSED, terms: [term(TERM_1, 4), term(TERM_2, 4)] };

/** A desk where the registrar has the file open and its statement at hand. */
function desk(
  permissions: string[] = REGISTRAR,
  student: unknown = STUDENT,
  statement: unknown = NOTHING_OWED,
): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  server.on("GET", "/college/years/", () => json([NEXT_YEAR, OPEN_YEAR, LAST_YEAR]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

/**
 * A command that succeeds and answers with the record as it now stands. The re-read
 * that follows never comes back: the page must show the command's own answer, not sit
 * on the old record until a second request returns.
 */
function accept(server: FakeServer, command: string, read: string, after: unknown, status = 200) {
  server.on("POST", command, () => {
    server.on("GET", read, () => new Promise<Response>(() => undefined));
    return json(after, status);
  });
}

const FORMS = [
  "/students/3/contact",
  "/students/3/correction",
  "/students/3/enrollments/9/docs",
  "/students/3/enrollments/9/register",
];

describe("who may change a file", () => {
  it("offers a writer each form from the part of the file it changes", async () => {
    desk();
    renderApp("/students/3");

    const identity = await screen.findByRole("region", { name: t("student.identity") });
    expect(within(identity).getByRole("link", { name: t("student.correct") })).toHaveAttribute(
      "href",
      "/students/3/correction",
    );
    const contact = screen.getByRole("region", { name: t("student.contact") });
    expect(within(contact).getByRole("link", { name: t("student.editContact") })).toHaveAttribute(
      "href",
      "/students/3/contact",
    );
    const enrollment = screen.getByRole("region", { name: /علوم الحاسوب/ });
    expect(within(enrollment).getByRole("link", { name: t("enrollment.updateDocs") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/docs",
    );
    expect(within(enrollment).getByRole("link", { name: t("enrollment.register") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/register",
    );
  });

  it("offers a reader none of them", async () => {
    desk(FINANCE);
    renderApp("/students/3");

    await screen.findByRole("region", { name: t("student.identity") });
    for (const key of [
      "student.correct",
      "student.editContact",
      "enrollment.updateDocs",
      "enrollment.register",
    ] as const) {
      expect(screen.queryByRole("link", { name: t(key) })).not.toBeInTheDocument();
    }
  });

  it.each(FORMS)("sends a reader home from %s", async (route) => {
    desk(FINANCE);
    renderApp(route);

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });

  it("offers no registration for an enrollment that is not active", async () => {
    desk(REGISTRAR, { ...STUDENT, enrollments: [{ ...ENROLLMENT, admin_status: "frozen" }] });
    renderApp("/students/3");

    const enrollment = await screen.findByRole("region", { name: /علوم الحاسوب/ });
    expect(within(enrollment).getByRole("link", { name: t("enrollment.updateDocs") })).toBeVisible();
    expect(within(enrollment).queryByRole("link", { name: t("enrollment.register") })).toBeNull();
  });

  it.each(FORMS)("says a file outside the registrar's departments is not there: %s", async (route) => {
    serverFor(REGISTRAR);
    renderApp(route);

    expect(await screen.findByText(t("student.notFound"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("common.back") })).toHaveAttribute("href", "/students");
    // No form and nothing to send: the page itself holds no button.
    expect(within(screen.getByRole("main")).queryByRole("button")).toBeNull();
  });

  it("gives the server's own words when the file cannot be read for another reason", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/students/3/", () => apiError(500, "ERROR", "الخادم مشغول."));
    renderApp("/students/3/contact");

    expect(await screen.findByText("الخادم مشغول.")).toBeInTheDocument();
    expect(screen.queryByText(t("student.notFound"))).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("common.back") })).toHaveAttribute(
      "href",
      "/students/3",
    );
  });

  it.each(FORMS.slice(2))("says so when the file has no such enrollment: %s", async (route) => {
    desk();
    renderApp(route.replace("/9/", "/99/"));

    expect(await screen.findByText(t("enrollment.notFound"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("common.back") })).toHaveAttribute(
      "href",
      "/students/3",
    );
  });
});

describe("changing how to reach a student", () => {
  const AFTER = { ...STUDENT, phone: "0999000111", guardian_address: "أم درمان" };

  it("opens with what the file holds and saves what changed", async () => {
    const server = desk();
    accept(server, "/students/3/contact/", "/students/3/", AFTER);
    const user = userEvent.setup();
    renderApp("/students/3/contact");

    const phone = await screen.findByLabelText(t("student.phone"));
    expect(screen.getByRole("heading", { level: 1, name: t("contact.title") })).toBeInTheDocument();
    expect(screen.getByText(/منى أحمد علي/)).toHaveTextContent("IT-00001");
    expect(phone).toHaveValue("0912345678");
    expect(screen.getByLabelText(t("student.guardianName"))).toHaveValue("أحمد علي");
    expect(screen.getByLabelText(t("student.email"))).toHaveValue("");

    await user.clear(phone);
    await user.type(phone, "0999000111");
    await user.type(screen.getByLabelText(t("student.guardianAddress")), "أم درمان");
    await user.click(screen.getByRole("button", { name: t("contact.submit") }));

    // Back on the file, which already shows what the server answered.
    expect(await screen.findByText(t("common.saved"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
    expect(screen.getByText("0999000111")).toBeInTheDocument();
    expect(screen.getByText("أم درمان")).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/3/contact/")[0]?.body).toEqual({
      phone: "0999000111",
      email: "",
      guardian_name: "أحمد علي",
      guardian_phone: "0912000000",
      guardian_address: "أم درمان",
      guardian_occupation: "",
    });
  });

  it("asks for what a file cannot do without, and sends nothing", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/3/contact");

    await user.clear(await screen.findByLabelText(t("student.phone")));
    await user.clear(screen.getByLabelText(t("student.guardianName")));
    // Spaces are nothing typed.
    await user.type(screen.getByLabelText(t("student.guardianName")), "   ");
    await user.clear(screen.getByLabelText(t("student.guardianPhone")));
    await user.click(screen.getByRole("button", { name: t("contact.submit") }));

    expect(screen.getAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", "/students/3/contact/")).toHaveLength(0);
  });

  it("shows the server's refusal, as a whole or under its field", async () => {
    const server = desk();
    server.on("POST", "/students/3/contact/", () =>
      apiError(400, "PHONE_INVALID", "اكتب هاتف الطالب بالأرقام، من 7 إلى 15 رقماً."),
    );
    const user = userEvent.setup();
    renderApp("/students/3/contact");

    await user.click(await screen.findByRole("button", { name: t("contact.submit") }));
    expect(await screen.findByRole("alert")).toHaveTextContent("اكتب هاتف الطالب بالأرقام");

    server.on("POST", "/students/3/contact/", () =>
      apiError(400, "INVALID_INPUT", "راجع الحقول.", { email: ["بريد غير صحيح."] }),
    );
    await user.click(screen.getByRole("button", { name: t("contact.submit") }));
    expect(await screen.findByText("بريد غير صحيح.")).toBeInTheDocument();
    expect(screen.getByLabelText(t("student.email"))).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("a documented correction", () => {
  const SENT = {
    name_ar: "منى أحمد علي",
    name_en: "Mona Ahmed Aly",
    birth_date: "2007-03-15",
    nationality: "سودانية",
    id_document_kind: "national_id",
    id_document_no: "A1234567",
    university_no: "",
    reason: "خطأ إدخال عند القبول",
  };

  it("opens with who the file says the student is, and explains what a correction is", async () => {
    desk();
    renderApp("/students/3/correction");

    expect(await screen.findByLabelText(t("student.nameAr"))).toHaveValue("منى أحمد علي");
    expect(screen.getByLabelText(t("student.nameEn"))).toHaveValue("Mona Ahmed Ali");
    expect(screen.getByLabelText(t("student.birthDate"))).toHaveValue("2007-03-15");
    expect(screen.getByLabelText(t("student.idKind"))).toHaveValue("national_id");
    expect(screen.getByLabelText(t("student.idNo"))).toHaveValue("A1234567");
    expect(screen.getByText(t("correction.intro"))).toBeInTheDocument();
    expect(screen.getByLabelText(t("correction.reason"))).toHaveAccessibleDescription(
      t("correction.reasonHint"),
    );
  });

  it("is not sent without its reason", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/3/correction");

    await user.type(await screen.findByLabelText(t("correction.reason")), "   ");
    await user.click(screen.getByRole("button", { name: t("correction.submit") }));

    expect(screen.getByLabelText(t("correction.reason"))).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/students/3/correction/")).toHaveLength(0);
  });

  it("does not accept an emptied name", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/3/correction");

    await user.clear(await screen.findByLabelText(t("student.nameAr")));
    await user.type(screen.getByLabelText(t("correction.reason")), "سبب");
    await user.click(screen.getByRole("button", { name: t("correction.submit") }));

    expect(screen.getByLabelText(t("student.nameAr"))).toHaveAttribute("aria-invalid", "true");
    // The university number may stay empty: most students get theirs later.
    expect(screen.getByLabelText(t("student.universityNo"))).not.toHaveAttribute("aria-invalid");
    expect(server.callsTo("POST", "/students/3/correction/")).toHaveLength(0);
  });

  it("sends the corrected identity with its reason and returns to the file", async () => {
    const server = desk();
    accept(server, "/students/3/correction/", "/students/3/", {
      ...STUDENT,
      name_en: "Mona Ahmed Aly",
    });
    const user = userEvent.setup();
    renderApp("/students/3/correction");

    const name = await screen.findByLabelText(t("student.nameEn"));
    await user.clear(name);
    await user.type(name, "Mona Ahmed Aly");
    await user.type(screen.getByLabelText(t("correction.reason")), "  خطأ إدخال عند القبول ");
    await user.click(screen.getByRole("button", { name: t("correction.submit") }));

    expect(await screen.findByText(t("common.saved"))).toBeInTheDocument();
    expect(screen.getByText("Mona Ahmed Aly")).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/3/correction/")[0]?.body).toEqual(SENT);
  });

  it("leads to the other file when the corrected document belongs to it", async () => {
    const server = desk();
    server.on("POST", "/students/3/correction/", () =>
      json(
        {
          code: "STUDENT_EXISTS",
          message: "رقم إثبات الهوية مسجَّل للطالب خالد عمر (IT-00002).",
          field_errors: {},
          current_state: { student_id: 4, system_no: "IT-00002" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/students/3/correction");

    await user.type(await screen.findByLabelText(t("correction.reason")), "سبب");
    await user.click(screen.getByRole("button", { name: t("correction.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("خالد عمر");
    expect(screen.getByRole("link", { name: t("admit.openExisting") })).toHaveAttribute(
      "href",
      "/students/4",
    );
  });
});

describe("a file opened from a list", () => {
  const SENT = {
    name_ar: "منى أحمد علي",
    name_en: "Mona Ahmed Ali",
    birth_date: "2007-03-15",
    nationality: "سودانية",
    id_document_kind: "national_id",
    id_document_no: "A1234567",
    university_no: "U-2026-0041",
    phone: "0912345678",
    email: "",
    guardian_name: "أحمد علي",
    guardian_phone: "0912000000",
    guardian_address: "",
    guardian_occupation: "",
    prior_certificate_date: "2025-07-01",
  };

  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.type(await screen.findByLabelText(t("student.nameEn")), SENT.name_en);
    await user.type(screen.getByLabelText(t("student.birthDate")), SENT.birth_date);
    await user.type(screen.getByLabelText(t("student.nationality")), SENT.nationality);
    await user.selectOptions(screen.getByLabelText(t("student.idKind")), SENT.id_document_kind);
    await user.type(screen.getByLabelText(t("student.idNo")), SENT.id_document_no);
    await user.type(screen.getByLabelText(t("student.certificateDate")), SENT.prior_certificate_date);
    await user.type(screen.getByLabelText(t("student.phone")), SENT.phone);
    await user.type(screen.getByLabelText(t("student.guardianName")), SENT.guardian_name);
    await user.type(screen.getByLabelText(t("student.guardianPhone")), SENT.guardian_phone);
  }

  it("says the file is incomplete and offers its writer the one form that completes it", async () => {
    desk(REGISTRAR, LISTED);
    renderApp("/students/3");

    expect(await screen.findByText(t("incomplete.notice"))).toBeInTheDocument();
    expect(screen.getByText(t("student.incomplete"))).toHaveAttribute("data-tone", "warning");
    expect(screen.getByRole("link", { name: t("incomplete.complete") })).toHaveAttribute(
      "href",
      "/students/3/completion",
    );
    // What the list gave is shown; what is missing is not drawn as empty dates and numbers.
    const identity = screen.getByRole("region", { name: t("student.identity") });
    expect(within(identity).getByText("U-2026-0041")).toBeInTheDocument();
    expect(within(identity).getByText("شهادة سودانية")).toBeInTheDocument();
    expect(within(identity).queryByText(t("student.birthDate"))).not.toBeInTheDocument();
    // Corrections and contact edits wait for the completion.
    expect(screen.queryByRole("link", { name: t("student.correct") })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("student.editContact") })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: t("student.contact") })).not.toBeInTheDocument();
    // The student is registered as any other.
    const enrollment = screen.getByRole("region", { name: /علوم الحاسوب/ });
    expect(within(enrollment).getByRole("link", { name: t("enrollment.register") })).toBeInTheDocument();
  });

  it("tells a reader who completes it, and offers them no form", async () => {
    desk(FINANCE, { ...LISTED, identity_shown: false });
    renderApp("/students/3");

    expect(await screen.findByText(t("incomplete.noticeReader"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("incomplete.complete") })).not.toBeInTheDocument();
  });

  it("says nothing of the kind on a complete file", async () => {
    desk();
    renderApp("/students/3");

    await screen.findByRole("region", { name: t("student.identity") });
    expect(screen.queryByText(t("student.incomplete"))).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("incomplete.complete") })).not.toBeInTheDocument();
  });

  it("opens the form with the name and the number the list gave, and nothing chosen for the rest", async () => {
    desk(REGISTRAR, LISTED);
    renderApp("/students/3/completion");

    expect(await screen.findByLabelText(t("student.nameAr"))).toHaveValue("منى أحمد علي");
    expect(screen.getByLabelText(t("student.universityNo"))).toHaveValue("U-2026-0041");
    expect(screen.getByLabelText(t("student.nameEn"))).toHaveValue("");
    expect(screen.getByLabelText(t("student.idKind"))).toHaveValue("");
    expect(screen.getByLabelText(t("student.certificateDate"))).toHaveValue("");
    expect(screen.getByText(t("completion.intro"))).toBeInTheDocument();
  });

  it("is not sent with a part of the admission form left empty", async () => {
    const server = desk(REGISTRAR, LISTED);
    const user = userEvent.setup();
    renderApp("/students/3/completion");

    await user.clear(await screen.findByLabelText(t("student.universityNo")));
    await user.click(screen.getByRole("button", { name: t("completion.submit") }));

    for (const label of [
      "student.nameEn",
      "student.birthDate",
      "student.nationality",
      "student.idKind",
      "student.idNo",
      "student.universityNo",
      "student.certificateDate",
      "student.phone",
      "student.guardianName",
      "student.guardianPhone",
    ] as const) {
      expect(screen.getByLabelText(t(label))).toHaveAttribute("aria-invalid", "true");
    }
    expect(screen.getByLabelText(t("student.email"))).not.toHaveAttribute("aria-invalid");
    expect(server.callsTo("POST", "/students/3/completion/")).toHaveLength(0);
  });

  it("sends the whole form once and returns to a file that is complete", async () => {
    const server = desk(REGISTRAR, LISTED);
    accept(server, "/students/3/completion/", "/students/3/", {
      ...STUDENT,
      university_no: "U-2026-0041",
    });
    const user = userEvent.setup();
    renderApp("/students/3/completion");

    await fill(user);
    await user.click(screen.getByRole("button", { name: t("completion.submit") }));

    expect(await screen.findByText(t("common.saved"))).toBeInTheDocument();
    expect(screen.queryByText(t("student.incomplete"))).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("student.correct") })).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/3/completion/")[0]?.body).toEqual(SENT);
  });

  it("leads to the other file when the identity document belongs to it", async () => {
    const server = desk(REGISTRAR, LISTED);
    server.on("POST", "/students/3/completion/", () =>
      json(
        {
          code: "STUDENT_EXISTS",
          message: "رقم إثبات الهوية مسجَّل للطالب خالد عمر (IT-00002).",
          field_errors: {},
          current_state: { student_id: 4, system_no: "IT-00002" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/students/3/completion");

    await fill(user);
    await user.click(screen.getByRole("button", { name: t("completion.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("خالد عمر");
    expect(screen.getByRole("link", { name: t("admit.openExisting") })).toHaveAttribute(
      "href",
      "/students/4",
    );
  });

  it("offers no form for a file that is already complete", async () => {
    desk();
    renderApp("/students/3/completion");

    expect(await screen.findByText(t("completion.already"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("completion.submit") })).not.toBeInTheDocument();
  });
});

describe("admission documents", () => {
  const PENDING = {
    ...STUDENT,
    enrollments: [{ ...ENROLLMENT, docs_status: "pending", docs_note: "أصل الشهادة" }],
  };

  it("opens on what is recorded and marks the documents complete, dropping the old note", async () => {
    const server = desk(REGISTRAR, PENDING);
    accept(server, "/students/enrollments/9/docs-status/", "/students/3/", STUDENT);
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/docs");

    const complete = await screen.findByRole("checkbox", { name: t("enrollment.docsComplete") });
    expect(complete).not.toBeChecked();
    expect(screen.getByLabelText(t("admit.docsNote"))).toHaveValue("أصل الشهادة");
    expect(screen.getByText("علوم الحاسوب")).toBeInTheDocument();

    await user.click(complete);
    expect(screen.queryByLabelText(t("admit.docsNote"))).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("docs.submit") }));

    expect(await screen.findByText(t("common.saved"))).toBeInTheDocument();
    expect(screen.queryByText(t("admission.docsPending"))).not.toBeInTheDocument();
    expect(server.callsTo("POST", "/students/enrollments/9/docs-status/")[0]?.body).toEqual({
      complete: true,
      note: "",
    });
  });

  it("records what is missing, and insists on it", async () => {
    const server = desk();
    accept(server, "/students/enrollments/9/docs-status/", "/students/3/", PENDING);
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/docs");

    const complete = await screen.findByRole("checkbox", { name: t("enrollment.docsComplete") });
    expect(complete).toBeChecked();
    await user.click(complete);
    await user.click(screen.getByRole("button", { name: t("docs.submit") }));
    expect(screen.getByLabelText(t("admit.docsNote"))).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/students/enrollments/9/docs-status/")).toHaveLength(0);

    await user.type(screen.getByLabelText(t("admit.docsNote")), " أصل الشهادة ");
    await user.click(screen.getByRole("button", { name: t("docs.submit") }));

    expect(await screen.findByText(t("common.saved"))).toBeInTheDocument();
    expect(screen.getAllByText(t("admission.docsPending"))).not.toHaveLength(0);
    expect(server.callsTo("POST", "/students/enrollments/9/docs-status/")[0]?.body).toEqual({
      complete: false,
      note: "أصل الشهادة",
    });
  });

  it("shows the server's refusal and stays on the form", async () => {
    const server = desk();
    server.on("POST", "/students/enrollments/9/docs-status/", () =>
      apiError(409, "ENROLLMENT_NOT_FOUND", "الالتحاق غير موجود أو خارج أقسامك."),
    );
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/docs");

    await user.click(await screen.findByRole("button", { name: t("docs.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("خارج أقسامك");
    expect(screen.getByRole("button", { name: t("docs.submit") })).toBeEnabled();
  });
});

describe("registering for a term", () => {
  const route = "/students/3/enrollments/9/register";
  const termField = () => screen.findByLabelText(t("register.term"));
  const semesterField = () => screen.getByLabelText(t("register.semester"));
  const semesterName = (semester: string, level: string) =>
    `${t("statement.semester")} ${semester} · ${t("enrollment.level")} ${level}`;
  const offered = (select: HTMLElement) =>
    within(select)
      .getAllByRole("option")
      .slice(1)
      .map((option) => option.textContent);

  it("offers the terms of open years the student is not registered in", async () => {
    // STATEMENT: registered in the first term of 2026-2027, charged for its second.
    desk(REGISTRAR, STUDENT, STATEMENT);
    renderApp(route);

    // The earliest first, whatever order the years come in: it is the one due next.
    expect(offered(await termField())).toEqual([
      // Charged already, but not registered in: still to be registered.
      "الفصل الثاني 2026-2027",
      "الفصل الأول 2027-2028",
      "الفصل الثاني 2027-2028",
    ]);
    expect(screen.getByText(t("register.intro"))).toBeInTheDocument();
  });

  it("offers no term before the year the student started in", async () => {
    const later = { ...ENROLLMENT, study_start_year: { ...ENROLLMENT.study_start_year, start_year: 2027 } };
    desk(REGISTRAR, { ...STUDENT, enrollments: [later] });
    renderApp(route);

    expect(offered(await termField())).toEqual(["الفصل الأول 2027-2028", "الفصل الثاني 2027-2028"]);
  });

  it("offers no term of a year the student sits as an external examinee", async () => {
    // Standing in 2027-2028; ended in 2026-2027, so studied there again.
    const examinee = {
      ...ENROLLMENT,
      examinee_years: [EXAMINEE, { ...EXAMINEE_ENDED, year: { ...NEXT, id: 5 } }],
    };
    desk(REGISTRAR, { ...STUDENT, enrollments: [examinee] });
    renderApp(route);

    expect(offered(await termField())).toEqual(["الفصل الأول 2026-2027", "الفصل الثاني 2026-2027"]);
  });

  it("offers no term of a closed year, even the student's own", async () => {
    const server = desk();
    server.on("GET", "/college/years/", () => json([NEXT_YEAR, { ...OPEN_YEAR, status: "closed" }]));
    renderApp(route);

    expect(offered(await termField())).toEqual(["الفصل الأول 2027-2028", "الفصل الثاني 2027-2028"]);
  });

  it("says so when no term is left to register in", async () => {
    const server = desk();
    server.on("GET", "/college/years/", () => json([LAST_YEAR]));
    renderApp(route);

    expect(await screen.findByText(t("register.noTerm"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("register.submit") })).not.toBeInTheDocument();
  });

  it("asks for the term first, and offers only the semesters taught in it", async () => {
    desk();
    const user = userEvent.setup();
    renderApp(route);

    const term = await termField();
    expect(within(semesterField()).getAllByRole("option")).toHaveLength(1);
    expect(screen.getByRole("option", { name: t("register.chooseTermFirst") })).toBeInTheDocument();

    await user.selectOptions(term, "الفصل الأول 2026-2027");
    // Odd semesters in the first term, up to the program's last (the eighth).
    expect(offered(semesterField())).toEqual([
      semesterName("1", "1"),
      semesterName("3", "2"),
      semesterName("5", "3"),
      semesterName("7", "4"),
    ]);
    await user.selectOptions(term, "الفصل الثاني 2026-2027");
    expect(offered(semesterField())).toEqual([
      semesterName("2", "1"),
      semesterName("4", "2"),
      semesterName("6", "3"),
      semesterName("8", "4"),
    ]);
  });

  it.each([
    ["a new student in a first term", 1, "الفصل الأول 2026-2027", "1"],
    ["a new student arriving in a second term", 1, "الفصل الثاني 2026-2027", "2"],
    ["a transfer into the third level, first term", 3, "الفصل الأول 2026-2027", "5"],
    ["a transfer into the third level, second term", 3, "الفصل الثاني 2026-2027", "6"],
  ])("suggests where %s stands", async (_, level, termName, expected) => {
    desk(REGISTRAR, { ...STUDENT, enrollments: [{ ...ENROLLMENT, entry_level_no: level }] });
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await termField(), termName);

    expect(semesterField()).toHaveValue(expected);
  });

  it("suggests the semester after the latest, and none in a term that cannot hold it", async () => {
    // Latest registration: the third semester.
    desk(REGISTRAR, STUDENT, STATEMENT);
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await termField(), "الفصل الثاني 2026-2027");
    expect(semesterField()).toHaveValue("4");

    // The fourth semester is not taught in a first term: nothing is suggested there.
    await user.selectOptions(screen.getByLabelText(t("register.term")), "الفصل الأول 2027-2028");
    expect(semesterField()).toHaveValue("");
    await user.click(screen.getByRole("button", { name: t("register.submit") }));
    expect(semesterField()).toHaveAttribute("aria-invalid", "true");
  });

  it("forgets a semester chosen under another term", async () => {
    desk();
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await termField(), "الفصل الأول 2026-2027");
    await user.selectOptions(semesterField(), "3");
    await user.selectOptions(screen.getByLabelText(t("register.term")), "الفصل الثاني 2026-2027");

    expect(semesterField()).toHaveValue("2");
  });

  it("asks for both choices before sending anything", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp(route);

    await termField();
    await user.click(screen.getByRole("button", { name: t("register.submit") }));

    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(server.callsTo("POST", "/students/enrollments/9/registrations/")).toHaveLength(0);
  });

  it("registers the student and shows the statement the server answered with", async () => {
    const server = desk();
    accept(
      server,
      "/students/enrollments/9/registrations/",
      "/fees/enrollments/9/statement/",
      STATEMENT,
      201,
    );
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await termField(), "الفصل الأول 2026-2027");
    await user.selectOptions(semesterField(), "3");
    await user.click(screen.getByRole("button", { name: t("register.submit") }));

    expect(await screen.findByText(t("register.done"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "الفصل الأول 2026-2027" })).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/enrollments/9/registrations/")[0]?.body).toEqual({
      term_id: 11,
      semester_no: 3,
    });
  });

  it("shows the server's refusal and keeps the choices", async () => {
    const server = desk();
    server.on("POST", "/students/enrollments/9/registrations/", () =>
      apiError(409, "SEMESTER_NOT_NEXT", "آخر قيد للطالب في الفصل الدراسي 1."),
    );
    const user = userEvent.setup();
    renderApp(route);

    await user.selectOptions(await termField(), "الفصل الأول 2026-2027");
    await user.click(screen.getByRole("button", { name: t("register.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("آخر قيد للطالب");
    expect(screen.getByLabelText(t("register.term"))).toHaveValue("11");
    expect(semesterField()).toHaveValue("1");
  });

  it("shows the statement's failure instead of a form that would guess", async () => {
    const server = desk();
    server.on("GET", "/fees/enrollments/9/statement/", () =>
      apiError(500, "ERROR", "تعذّر حساب الكشف."),
    );
    renderApp(route);

    expect(await screen.findByText("تعذّر حساب الكشف.")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: t("register.submit") })).not.toBeInTheDocument(),
    );
  });
});

describe("the word about a change", () => {
  it("is not on the file when nothing was just saved", async () => {
    desk();
    renderApp("/students/3");

    await screen.findByRole("region", { name: t("student.identity") });
    expect(screen.queryByText(t("common.saved"))).not.toBeInTheDocument();
    expect(screen.queryByText(t("register.done"))).not.toBeInTheDocument();
  });
});
