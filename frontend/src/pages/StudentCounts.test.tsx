import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, CLOSED, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const REPORT = "/reports/students/";
const BEHIND = "/reports/students/registrations/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const YEARS = [
  {
    ...CLOSED,
    terms: [
      { id: 7, half: 1, half_label: "الفصل الأول" },
      { id: 8, half: 2, half_label: "الفصل الثاني" },
    ],
  },
  {
    ...YEAR,
    terms: [
      { id: 9, half: 1, half_label: "الفصل الأول" },
      { id: 10, half: 2, half_label: "الفصل الثاني" },
    ],
  },
];

const SCIENCE = { department: 1, department_name: IT.name, program: 7, program_name: "علوم الحاسوب" };
const BUSINESS = { department: 2, department_name: BA.name, program: 11, program_name: "المحاسبة" };

const COUNTS = {
  extracted_at: EXTRACTED,
  term: { id: 9, year_name: "2026-2027", half_label: "الفصل الأول" },
  department: null,
  rows: [
    { ...BUSINESS, level_no: 1, semester_no: 1, unregistered: 1, registered: 0, fully_registered: 1 },
    { ...SCIENCE, level_no: 1, semester_no: 1, unregistered: 1, registered: 1, fully_registered: 1 },
    { ...SCIENCE, level_no: 2, semester_no: 3, unregistered: 0, registered: 1, fully_registered: 0 },
  ],
  unregistered: 2,
  registered: 2,
  fully_registered: 2,
  students: 5,
};

function registration(id: number, name: string, payment: string, label: string, more: object = {}) {
  return {
    id,
    student: id + 100,
    system_no: `METC-2026-${String(id).padStart(4, "0")}`,
    name_ar: name,
    enrollment: id + 200,
    department_name: IT.name,
    program_name: "علوم الحاسوب",
    level_no: 1,
    semester_no: 1,
    kind: "regular",
    kind_label: "عادي",
    payment_status: payment,
    payment_label: label,
    ...more,
  };
}

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json(YEARS));
  server.on("GET", REPORT, () => json(COUNTS));
  // Other reports on the same page answer with nothing to say.
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  server.on("GET", "/reports/discount-delegations/", () => json({ extracted_at: EXTRACTED, in_force_only: true, delegations: [] }));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.students") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.students") });
  return section();
}

describe("the student counts", () => {
  it("counts each program's semesters by payment, every number opening its registrations", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    const line = within(report).getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(
      `${t("reports.term")}: الفصل الأول 2026-2027 · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    // The year keeps its own direction inside the Arabic line, so it never reads backwards.
    expect(within(line).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    const rows = within(report).getAllByRole("row");
    // The heading, three semesters, and the totals.
    expect(rows).toHaveLength(5);
    expect(rows[1]).toHaveTextContent("المحاسبة");
    expect(rows[1]).toHaveTextContent(BA.name);
    expect(rows[3]).toHaveTextContent("علوم الحاسوب");

    const registered = within(report).getByRole("link", {
      name: `علوم الحاسوب · ${t("reports.semester")} 1 · ${t("payment.registered")}: 1`,
    });
    expect(registered).toHaveAttribute(
      "href",
      "/reports/students/registrations?term=9&program=7&semester=1&payment=registered",
    );
    expect(within(report).getByRole("link", { name: `علوم الحاسوب · ${t("reports.semester")} 1: 3` })).toHaveAttribute(
      "href",
      "/reports/students/registrations?term=9&program=7&semester=1",
    );
    // A zero opens nothing.
    expect(within(rows[1] as HTMLElement).getAllByRole("link").map((link) => link.textContent)).toEqual(["1", "1", "2"]);
    expect(within(rows[3] as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "2",
      "3",
      "0",
      "1",
      "0",
      "1",
    ]);

    const totals = rows[4] as HTMLElement;
    expect(within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("payment.unregistered")}: 2` })).toHaveAttribute(
      "href",
      "/reports/students/registrations?term=9&payment=unregistered",
    );
    expect(within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("reports.registrations")}: 6` })).toHaveAttribute(
      "href",
      "/reports/students/registrations?term=9",
    );
    // Six registrations, five students: each counted once.
    expect(report).toHaveTextContent(`${t("reports.studentsTotal")}: 5`);
  });

  it("is narrowed to a term and a department, and its numbers keep the department", async () => {
    const server = registry();
    server.on("GET", `${REPORT}?term=7&department=1`, () =>
      json({
        ...COUNTS,
        term: { id: 7, year_name: "2025-2026", half_label: "الفصل الأول" },
        department: 1,
        rows: [COUNTS.rows[1]],
        unregistered: 1,
        registered: 1,
        fully_registered: 1,
        students: 3,
      }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    const terms = within(section()).getByLabelText(t("reports.term"));
    // The latest first, each named by its year.
    expect(within(terms).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("reports.latestTerm"),
      "2026-2027 · الفصل الثاني",
      "2026-2027 · الفصل الأول",
      "2025-2026 · الفصل الثاني",
      "2025-2026 · الفصل الأول",
    ]);
    await user.selectOptions(terms, "7");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");

    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?term=7&department=1`)).toHaveLength(1));
    const report = section();
    await waitFor(() => expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent("الفصل الأول 2025-2026"));
    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(`${t("reports.department")}: ${IT.name}`);
    expect(within(report).getByRole("link", { name: `${t("reports.total")} · ${t("payment.registered")}: 1` })).toHaveAttribute(
      "href",
      "/reports/students/registrations?term=7&department=1&payment=registered",
    );
    expect(report).toHaveTextContent(`${t("reports.studentsTotal")}: 3`);
  });

  it("says when no one studied a term yet, or no one studies this one", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...COUNTS, term: null, rows: [], unregistered: 0, registered: 0, fully_registered: 0, students: 0 }));
    server.on("GET", `${REPORT}?term=10`, () =>
      json({ ...COUNTS, term: { id: 10, year_name: "2026-2027", half_label: "الفصل الثاني" }, rows: [], unregistered: 0, registered: 0, fully_registered: 0, students: 0 }),
    );
    const user = userEvent.setup();
    renderApp("/reports");

    expect(await within(await screen.findByRole("region", { name: t("reports.students") })).findByText(t("reports.noTerm"))).toBeVisible();
    await user.selectOptions(within(section()).getByLabelText(t("reports.term")), "10");
    expect(await within(section()).findByText(t("reports.noStudents"))).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(await within(await screen.findByRole("region", { name: t("reports.students") })).findByText("الخادم مشغول")).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.students") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

describe("the registrations behind a number", () => {
  it("lists them by name with what they were narrowed to, each opening the student", async () => {
    const server = registry();
    serveList(server, BEHIND, [
      registration(1, "بدر صالح", "registered", "مسجل"),
      registration(2, "دعاء حامد", "registered", "مسجل", { kind: "repeat", kind_label: "إعادة" }),
    ], "term=9&program=7&semester=1&payment=registered");
    renderApp("/reports/students/registrations?term=9&program=7&semester=1&payment=registered");

    const table = await screen.findByRole("table", { name: t("reports.registrationsBehind") });
    expect(screen.getByText(`${t("reports.count")}: 2`)).toBeVisible();
    expect(within(screen.getByLabelText(t("reports.filters"))).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.term")}: الفصل الأول 2026-2027 · ${t("reports.program")}: علوم الحاسوب · ${t("reports.semester")}: 1 · ${t("reports.registrationStatus")}: ${t("payment.registered")}`,
    );
    const [, first, second] = within(table).getAllByRole("row") as HTMLElement[];
    expect(within(first as HTMLElement).getByRole("link", { name: "بدر صالح" })).toHaveAttribute("href", "/students/101");
    expect(first).toHaveTextContent("METC-2026-0001");
    expect(first).toHaveTextContent(t("payment.registered"));
    expect(second).toHaveTextContent("إعادة");
    expect(server.callsTo("GET", listPath(BEHIND, "term=9&program=7&semester=1&payment=registered"))).toHaveLength(1);
  });

  it("goes a page at a time, and says when there is nothing", async () => {
    const server = registry();
    const many = Array.from({ length: 51 }, (_, index) => registration(index + 1, `طالب ${index + 1}`, "unregistered", "غير مسجل"));
    serveList(server, BEHIND, many, "term=9&department=1");
    const user = userEvent.setup();
    const { unmount } = renderApp("/reports/students/registrations?term=9&department=1");

    expect(await screen.findByText(`${t("reports.count")}: 51`)).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${IT.name} · ${t("reports.registrationStatus")}: ${t("reports.allStatuses")}`,
    );
    await user.click(screen.getByRole("button", { name: t("pager.next") }));
    expect(await screen.findByRole("link", { name: "طالب 51" })).toBeVisible();
    expect(server.callsTo("GET", listPath(BEHIND, "term=9&department=1", 50))).toHaveLength(1);
    unmount();

    serveList(server, BEHIND, [], "term=9&payment=fully_registered");
    renderApp("/reports/students/registrations?term=9&payment=fully_registered");
    expect(await screen.findByText(t("reports.noRegistrations"))).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("is no one's but who reads student files, even by the address", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports/students/registrations?term=9");
    await screen.findByRole("navigation", { name: t("nav.label") });
    await waitFor(() => expect(screen.queryByRole("heading", { level: 1, name: t("reports.registrationsBehind") })).toBeNull());
    expect(server.callsTo("GET", listPath(BEHIND, "term=9"))).toHaveLength(0);
  });
});
