import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, CLOSED, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const REPORT = "/reports/moves/";
const BEHIND = "/reports/students/registrations/";
const EXTRACTED = "2026-12-05T10:30:00Z";
const NEXT = { ...YEAR, id: 6, start_year: 2027, name: "2027-2028", terms: [] };
const YEARS = [CLOSED, NEXT, YEAR];

const SCIENCE = { department: 1, department_name: IT.name, program: 7, program_name: "علوم الحاسوب" };
const BUSINESS = { department: 2, department_name: BA.name, program: 11, program_name: "المحاسبة" };

const MOVES = {
  extracted_at: EXTRACTED,
  year: { id: 6, name: "2027-2028" },
  department: null,
  rows: [
    { ...BUSINESS, moved_within: 0, moved_in: 1, repeating: 0, pending_review: 1, suspended: 0 },
    { ...SCIENCE, moved_within: 3, moved_in: 4, repeating: 1, pending_review: 2, suspended: 1 },
  ],
  moved_within: 3,
  moved_in: 5,
  repeating: 1,
  pending_review: 3,
  suspended: 1,
};

const NOTHING = { moved_within: 0, moved_in: 0, repeating: 0, pending_review: 0, suspended: 0 };

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json(YEARS));
  server.on("GET", REPORT, () => json(MOVES));
  server.on("GET", "/reports/students/", () =>
    json({ extracted_at: EXTRACTED, term: null, department: null, rows: [], unregistered: 0, registered: 0, fully_registered: 0, students: 0 }),
  );
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  server.on("GET", "/reports/discount-delegations/", () => json({ extracted_at: EXTRACTED, in_force_only: true, delegations: [] }));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.moves") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.moves") });
  return section();
}

describe("the moves report", () => {
  it("counts each program's moves and decisions in the year, every number opening its registrations", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    const line = within(report).getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(
      `${t("reports.year")}: 2027-2028 · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    expect(within(line).getByText("2027-2028")).toHaveAttribute("dir", "ltr");
    expect(within(report).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.program"),
      t("reports.moves.within"),
      t("reports.moves.in"),
      t("reports.moves.repeating"),
      t("reports.moves.pending"),
      t("reports.moves.suspended"),
    ]);
    const rows = within(report).getAllByRole("row") as HTMLElement[];
    expect(rows).toHaveLength(4);
    expect(rows[1]).toHaveTextContent("المحاسبة");
    expect(within(rows[1] as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["0", "1", "0", "1", "0"]);
    // A zero opens nothing.
    expect(within(rows[1] as HTMLElement).getAllByRole("link")).toHaveLength(2);

    const science = rows[2] as HTMLElement;
    const opens = (label: string, count: string) =>
      within(science).getByRole("link", { name: `علوم الحاسوب · ${label}: ${count}` }).getAttribute("href");
    expect(opens(t("reports.moves.within"), "3")).toBe("/reports/students/registrations?year=6&program=7&moved=within_year");
    expect(opens(t("reports.moves.in"), "4")).toBe("/reports/students/registrations?year=6&program=7&moved=between_years");
    expect(opens(t("reports.moves.repeating"), "1")).toBe("/reports/students/registrations?year=6&program=7&decision=repeat");
    expect(opens(t("reports.moves.pending"), "2")).toBe("/reports/students/registrations?year=6&program=7&decision=pending_review");
    expect(opens(t("reports.moves.suspended"), "1")).toBe("/reports/students/registrations?year=6&program=7&decision=suspended_academic");

    const totals = rows[3] as HTMLElement;
    expect(within(totals).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["3", "5", "1", "3", "1"]);
    expect(within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("reports.moves.in")}: 5` })).toHaveAttribute(
      "href",
      "/reports/students/registrations?year=6&moved=between_years",
    );
  });

  it("is narrowed to a year and a department, and its numbers keep both", async () => {
    const server = registry();
    server.on("GET", `${REPORT}?year=5&department=1`, () =>
      json({ ...MOVES, year: { id: 5, name: "2026-2027" }, department: 1, rows: [MOVES.rows[1]] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    const years = within(section()).getByLabelText(t("reports.year"));
    // The latest first.
    expect(within(years).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("reports.latestYear"),
      "2027-2028",
      "2026-2027",
      "2025-2026",
    ]);
    await user.selectOptions(years, "5");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");

    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?year=5&department=1`)).toHaveLength(1));
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() => expect(line).toHaveTextContent(`${t("reports.year")}: 2026-2027`));
    expect(line).toHaveTextContent(`${t("reports.department")}: ${IT.name}`);
    expect(
      within(section()).getByRole("link", { name: `علوم الحاسوب · ${t("reports.moves.repeating")}: 1` }),
    ).toHaveAttribute("href", "/reports/students/registrations?year=5&department=1&program=7&decision=repeat");
  });

  it("says when no one studied a year yet, or nothing moved in this one", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...MOVES, ...NOTHING, year: null, rows: [] }));
    server.on("GET", `${REPORT}?year=4`, () => json({ ...MOVES, ...NOTHING, year: { id: 4, name: "2025-2026" }, rows: [] }));
    const user = userEvent.setup();
    renderApp("/reports");

    expect(await within(await screen.findByRole("region", { name: t("reports.moves") })).findByText(t("reports.noYear"))).toBeVisible();
    await user.selectOptions(within(section()).getByLabelText(t("reports.year")), "4");
    expect(await within(section()).findByText(t("reports.noMoves"))).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(await within(await screen.findByRole("region", { name: t("reports.moves") })).findByText("الخادم مشغول")).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.moves") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

describe("the registrations behind a move", () => {
  it("names the year and the move or decision, and shows each one's decision", async () => {
    const server = registry();
    serveList(
      server,
      BEHIND,
      [
        {
          id: 1,
          student: 101,
          system_no: "METC-2026-0001",
          name_ar: "طالب تجريبي 1",
          enrollment: 201,
          department_name: IT.name,
          program_name: "علوم الحاسوب",
          level_no: 1,
          semester_no: 1,
          kind: "repeat",
          kind_label: "إعادة",
          payment_status: "unregistered",
          payment_label: "غير مسجل",
          academic_decision: "repeat",
          academic_label: "معيد",
        },
      ],
      "year=6&program=7&decision=repeat",
    );
    renderApp("/reports/students/registrations?year=6&program=7&decision=repeat");

    const table = await screen.findByRole("table", { name: t("reports.registrationsBehind") });
    const line = screen.getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(
      `${t("reports.year")}: 2027-2028 · ${t("reports.program")}: علوم الحاسوب · ${t("reports.moves.repeating")}`,
    );
    expect(within(line).getByText("2027-2028")).toHaveAttribute("dir", "ltr");
    // The payment is not what this number is about.
    expect(line).not.toHaveTextContent(t("reports.registrationStatus"));
    expect(within(table).getByRole("columnheader", { name: t("reports.academicDecision") })).toBeVisible();
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("معيد");
  });

  it("names the move that opened them", async () => {
    const server = registry();
    serveList(server, BEHIND, [], "year=5&moved=within_year");
    renderApp("/reports/students/registrations?year=5&moved=within_year");
    await screen.findByText(t("reports.noRegistrations"));
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.moves.within")}`,
    );
  });
});
