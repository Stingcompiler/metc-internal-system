import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, FOREIGN, IT, PROGRAM, SUDANESE, TARIFFS, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];

const ROSTER = {
  id: 5,
  file_name: "قائمة علوم الحاسوب.xlsx",
  status: "ready",
  status_label: "جاهزة للترحيل",
  program_name: "علوم الحاسوب",
  department_code: "IT",
  admission_year_name: "2026-2027",
  term_label: "الفصل الأول",
  certificate_name: "شهادة سودانية",
  currency: "SDG",
  tuition_annual: "450000.00",
  uploaded_by: "مسجل تقانة المعلومات",
  uploaded_at: "2026-12-10T08:00:00Z",
  posted_by: null,
  posted_at: null,
};
const SUMMARY = { rows: 3, with_problems: 0, on_file: 1, opened: 0, refused: 0, left: 2 };
const ON_FILE = {
  row_no: 3,
  name_ar: "خالد بشير حمد",
  university_no: "U-2026-0042",
  problems: [],
  outcome: "",
  outcome_label: "",
  student_id: null,
  system_no: null,
  refusal: null,
};
const READY = { ...ROSTER, summary: SUMMARY, flagged: [] };
const PROBLEMS = {
  ...ROSTER,
  status: "problems",
  status_label: "فيها أخطاء",
  summary: { ...SUMMARY, with_problems: 1, on_file: 0, left: 2 },
  flagged: [
    {
      ...ON_FILE,
      row_no: 4,
      name_ar: "",
      university_no: "U-2026-0043",
      problems: [{ code: "NAME_REQUIRED", message: "«اسم الطالب» فارغ." }],
    },
  ],
};
const POSTED = {
  ...ROSTER,
  status: "posted",
  status_label: "رُحِّلت",
  posted_by: "مسجل تقانة المعلومات",
  posted_at: "2026-12-10T08:05:00Z",
  summary: { rows: 3, with_problems: 0, on_file: 1, opened: 1, refused: 1, left: 0 },
  flagged: [
    { ...ON_FILE, outcome: "on_file", outcome_label: "له ملف من قبل", student_id: 4, system_no: "IT-00002" },
    {
      ...ON_FILE,
      row_no: 4,
      name_ar: "سلمى عثمان النور",
      university_no: "U-2026-0043",
      outcome: "refused",
      outcome_label: "رُفض",
      refusal: { code: "PROGRAM_INACTIVE", message: "البرنامج موقوف." },
    },
  ],
};

function serving(permissions: string[] = REGISTRAR, departments: unknown[] = [IT]): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/rosters/", () => json([ROSTER]));
  server.on("GET", "/college/departments/", () => json(departments));
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", "/students/certificate-types/", () => json([SUDANESE, FOREIGN]));
  serveList(server, "/college/programs/", [PROGRAM], "department=1");
  serveList(server, "/college/programs/", [], "department=2");
  server.on("GET", "/college/programs/7/tariffs/", () => json(TARIFFS));
  return server;
}

async function choose(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(
    await screen.findByLabelText(t("enrollment.program")),
    await screen.findByRole("option", { name: /علوم الحاسوب/ }),
  );
  await user.selectOptions(screen.getByLabelText(t("student.certificateType")), "1");
}

describe("the lists of students", () => {
  it("is in the navigation of whoever opens files, and of no one else", async () => {
    serving();
    const first = renderApp("/");
    expect(await screen.findByRole("link", { name: t("nav.rosters") })).toHaveAttribute(
      "href",
      "/rosters",
    );
    first.unmount();

    const finance = serving(FINANCE);
    renderApp("/rosters");
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.rosters") })).not.toBeInTheDocument();
    expect(finance.callsTo("GET", "/rosters/")).toHaveLength(0);
  });

  it("lists the uploaded lists with their program, cohort and state", async () => {
    serving();
    renderApp("/rosters");

    const list = await screen.findByRole("list", { name: t("rosters.uploaded") });
    const [item] = within(list).getAllByRole("listitem");
    expect(within(item!).getByRole("link", { name: ROSTER.file_name })).toHaveAttribute(
      "href",
      "/rosters/5",
    );
    expect(within(item!).getByText(t("roster.ready"))).toHaveAttribute("data-tone", "info");
    expect(item).toHaveTextContent("علوم الحاسوب · 2026-2027");
    expect(screen.getByRole("button", { name: t("rosters.template") })).toBeInTheDocument();
  });

  it("suggests the tuition from the tariff once the program and the certificate are chosen", async () => {
    serving();
    const user = userEvent.setup();
    renderApp("/rosters");

    // One department and one open year: neither is asked.
    await screen.findByLabelText(t("enrollment.program"));
    expect(screen.queryByLabelText(t("programs.department"))).not.toBeInTheDocument();
    expect(screen.queryByLabelText(t("rosters.tuition"))).not.toBeInTheDocument();
    await choose(user);

    await waitFor(() =>
      expect(screen.getByLabelText(t("rosters.tuition"))).toHaveValue("600000.00"),
    );
    expect(screen.getByLabelText(t("enrollment.admissionYear"))).toHaveValue(String(YEAR.id));
    await user.selectOptions(screen.getByLabelText(t("student.certificateType")), "2");
    await waitFor(() => expect(screen.getByLabelText(t("rosters.tuition"))).toHaveValue("600.50"));
  });

  it("sends the file with what was chosen for all its students and opens the list", async () => {
    const server = serving();
    server.on("POST", "/rosters/", () => json(READY, 201));
    const user = userEvent.setup();
    renderApp("/rosters");

    await choose(user);
    const tuition = await screen.findByLabelText(t("rosters.tuition"));
    await user.clear(tuition);
    await user.type(tuition, "450,000");
    await user.upload(screen.getByLabelText(t("rosters.file")), new File(["xlsx"], "قائمة.xlsx"));
    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(await screen.findByText(t("rosters.uploadedReady"))).toBeInTheDocument();
    const [sent] = server.callsTo("POST", "/rosters/");
    const form = sent!.body as FormData;
    expect((form.get("file") as File).name).toBe("قائمة.xlsx");
    expect(form.get("program_id")).toBe("7");
    expect(form.get("admission_year_id")).toBe(String(YEAR.id));
    expect(form.get("prior_certificate_type_id")).toBe("1");
    expect(form.get("tuition_annual")).toBe("450000.00");
  });

  it("asks for the file and every choice before sending", async () => {
    const server = serving(REGISTRAR, [IT, BA]);
    const user = userEvent.setup();
    renderApp("/rosters");

    await screen.findByLabelText(t("programs.department"));
    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(screen.getByText(t("rosters.fileRequired"))).toBeInTheDocument();
    expect(screen.getByLabelText(t("enrollment.program"))).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(t("student.certificateType"))).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(server.callsTo("POST", "/rosters/")).toHaveLength(0);
  });

  it("says why a list was refused whole", async () => {
    const server = serving();
    server.on("POST", "/rosters/", () =>
      apiError(409, "REGISTRATION_FEE_NOT_SET", "لم تُحدَّد رسوم التسجيل للعام 2026-2027."),
    );
    const user = userEvent.setup();
    renderApp("/rosters");

    await choose(user);
    await screen.findByLabelText(t("rosters.tuition"));
    await user.upload(screen.getByLabelText(t("rosters.file")), new File(["xlsx"], "قائمة.xlsx"));
    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("لم تُحدَّد رسوم التسجيل");
  });
});

describe("one list", () => {
  it("shows a list in error with its lines, and offers no posting", async () => {
    const server = serving();
    server.on("GET", "/rosters/5/", () => json(PROBLEMS));
    renderApp("/rosters/5");

    expect(await screen.findByText(t("rosters.problemsHint"))).toBeInTheDocument();
    const table = screen.getByRole("table", { name: t("rosters.flagged") });
    const [, line] = within(table).getAllByRole("row");
    expect(line).toHaveTextContent("4");
    expect(line).toHaveTextContent("U-2026-0043");
    expect(line).toHaveTextContent("«اسم الطالب» فارغ.");
    expect(screen.queryByRole("button", { name: t("rosters.post") })).not.toBeInTheDocument();
  });

  it("shows a clean list with what posting will do, and what was chosen for it", async () => {
    const server = serving();
    server.on("GET", "/rosters/5/", () => json(READY));
    renderApp("/rosters/5");

    const about = await screen.findByRole("region", { name: new RegExp(`^${t("rosters.about")}`) });
    expect(about).toHaveTextContent("علوم الحاسوب");
    expect(about).toHaveTextContent("الفصل الأول 2026-2027");
    expect(about).toHaveTextContent("450,000");
    const counts = screen.getByRole("region", { name: t("rosters.counts") });
    expect(within(counts).getByText(t("rosters.count.left")).parentElement).toHaveTextContent("2");
    expect(within(counts).getByText(t("rosters.count.onFile")).parentElement).toHaveTextContent("1");
    expect(screen.getByText(t("rosters.readyHint"))).toBeInTheDocument();
    expect(screen.getByText(t("rosters.nothingFlagged"))).toBeInTheDocument();
  });

  it("posts after a confirmation, again and again until the server says it is done", async () => {
    const server = serving();
    const answers: object[] = [{ ...READY, summary: { ...SUMMARY, opened: 1, left: 1 } }, POSTED];
    let current: object = READY;
    server.on("GET", "/rosters/5/", () => json(current));
    server.on("POST", "/rosters/5/post/", () => {
      current = answers.shift()!;
      return json(current);
    });
    const user = userEvent.setup();
    renderApp("/rosters/5");

    await user.click(await screen.findByRole("button", { name: t("rosters.post") }));
    expect(server.callsTo("POST", "/rosters/5/post/")).toHaveLength(0);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(t("rosters.postConfirm"));
    await user.click(within(dialog).getByRole("button", { name: t("rosters.post") }));

    expect(await screen.findByText(t("rosters.postedHint"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/rosters/5/post/")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: t("rosters.post") })).not.toBeInTheDocument();
  });

  it("shows a posted list with who was left as they were and who was refused", async () => {
    const server = serving();
    server.on("GET", "/rosters/5/", () => json(POSTED));
    renderApp("/rosters/5");

    const table = await screen.findByRole("table", { name: t("rosters.flagged") });
    const [, onFile, refused] = within(table).getAllByRole("row");
    expect(within(onFile!).getByText(t("rosterRow.on_file"))).toHaveAttribute("data-tone", "neutral");
    expect(within(onFile!).getByRole("link", { name: "IT-00002" })).toHaveAttribute(
      "href",
      "/students/4",
    );
    expect(within(refused!).getByText(t("rosterRow.refused"))).toHaveAttribute("data-tone", "danger");
    expect(refused).toHaveTextContent("البرنامج موقوف.");
    expect(screen.getByRole("link", { name: t("rosters.openStudents") })).toHaveAttribute(
      "href",
      "/students",
    );
    const counts = screen.getByRole("region", { name: t("rosters.counts") });
    expect(within(counts).getByText(t("rosters.count.opened")).parentElement).toHaveTextContent("1");
  });
});
