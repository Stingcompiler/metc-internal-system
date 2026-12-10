import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT, YEAR } from "../test/students";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const REPORT = "/reports/graduates/";
const LIST = "/reports/graduates/list/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const SCIENCE = { department: 1, department_name: IT.name, program: 7, program_name: "علوم الحاسوب" };
const BUSINESS = { department: 2, department_name: BA.name, program: 11, program_name: "المحاسبة" };

const GRADUATES = {
  extracted_at: EXTRACTED,
  year: { id: YEAR.id, name: "2026-2027" },
  department: null,
  rows: [
    { ...BUSINESS, graduates: 1, owing: 0 },
    { ...SCIENCE, graduates: 3, owing: 2 },
  ],
  graduates: 4,
  owing: 2,
};

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", REPORT, () => json(GRADUATES));
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.graduates") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.graduates") });
  return section();
}

describe("the graduates of a year", () => {
  it("counts each program's graduates and who still owes, every number opening the graduates", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    expect(within(within(report).getByLabelText(t("reports.filters"))).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    const table = within(report).getByRole("table", { name: t("reports.graduates") });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.program"),
      t("reports.graduated"),
      t("reports.stillOwing"),
    ]);
    const rows = within(table).getAllByRole("row") as HTMLElement[];
    expect(rows).toHaveLength(4);
    expect(rows[1]).toHaveTextContent(BA.name);
    expect(within(rows[1] as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["1", "0"]);

    const science = rows[2] as HTMLElement;
    expect(
      within(science).getByRole("link", { name: `علوم الحاسوب · ${t("reports.graduated")}: 3` }),
    ).toHaveAttribute("href", "/reports/graduates/list?year=5&program=7");
    expect(
      within(science).getByRole("link", { name: `علوم الحاسوب · ${t("reports.stillOwing")}: 2` }),
    ).toHaveAttribute("href", "/reports/graduates/list?year=5&program=7&owing=1");

    const totals = rows[3] as HTMLElement;
    expect(within(totals).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["4", "2"]);
    expect(
      within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("reports.stillOwing")}: 2` }),
    ).toHaveAttribute("href", "/reports/graduates/list?year=5&owing=1");
    expect(
      within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("reports.graduated")}: 4` }),
    ).toHaveAttribute("href", "/reports/graduates/list?year=5");
  });

  it("is narrowed to a year and a department, and so is every number", async () => {
    const server = registry();
    const narrowed = `${REPORT}?year=5&department=1`;
    server.on("GET", narrowed, () => json({ ...GRADUATES, department: 1, rows: [GRADUATES.rows[1]] }));
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.selectOptions(within(section()).getByLabelText(t("reports.year")), "5");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() => expect(line).toHaveTextContent(`${t("reports.department")}: ${IT.name}`));
    expect(
      within(section()).getByRole("link", { name: `علوم الحاسوب · ${t("reports.stillOwing")}: 2` }),
    ).toHaveAttribute("href", "/reports/graduates/list?year=5&department=1&program=7&owing=1");
  });

  it("says when no one graduated in the year", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...GRADUATES, rows: [], graduates: 0, owing: 0 }));
    renderApp("/reports");
    const report = await screen.findByRole("region", { name: t("reports.graduates") });
    expect(await within(report).findByText(t("reports.noGraduates"))).toBeVisible();
    expect(within(report).queryByRole("table")).toBeNull();
  });

  it("says when no year was studied yet", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...GRADUATES, year: null, rows: [], graduates: 0, owing: 0 }));
    renderApp("/reports");
    const report = await screen.findByRole("region", { name: t("reports.graduates") });
    expect(await within(report).findByText(t("reports.noYear"))).toBeVisible();
    expect(within(report).queryByText(t("reports.noGraduates"))).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.graduates") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.graduates") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const OWING = {
  id: 31,
  enrollment: 201,
  student: 101,
  system_no: "METC-2026-0001",
  university_no: "U-2023-0007",
  name_ar: "طالب تجريبي 1",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  term: { id: 9, year_name: "2026-2027", half_label: "الفصل الثاني" },
  reference: "قرار مجلس الشؤون العلمية 4",
  approved_at: "2026-11-30T09:00:00Z",
  owed: "150.00",
  currency: "USD",
};

describe("the graduates behind a number", () => {
  it("names the year, the program and that they owe, and lists each with what is owed today", async () => {
    const server = registry();
    serveList(server, LIST, [OWING], "year=5&program=7&owing=1");
    renderApp("/reports/graduates/list?year=5&program=7&owing=1");

    const table = await screen.findByRole("table", { name: t("reports.graduatesBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.graduatesBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.program")}: علوم الحاسوب · ${t("reports.stillOwing")}`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 1`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.graduationTerm"),
      t("reports.reference"),
      t("reports.owedNow"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(within(row as HTMLElement).getByText("U-2023-0007")).toHaveAttribute("dir", "ltr");
    const [term, reference, owed] = within(row as HTMLElement).getAllByRole("cell");
    expect(term).toHaveTextContent(/^الفصل الثاني 2026-2027$/);
    expect(reference).toHaveTextContent(`قرار مجلس الشؤون العلمية 4${formatDate("2026-11-30T09:00:00Z")}`);
    expect(owed).toHaveTextContent(/^150 دولار$/);
  });

  it("leaves out the university number a student was not given yet", async () => {
    const server = registry();
    serveList(server, LIST, [{ ...OWING, university_no: "" }], "year=5");
    renderApp("/reports/graduates/list?year=5");
    const table = await screen.findByRole("table", { name: t("reports.graduatesBehind") });
    expect(within(table).getAllByRole("rowheader")[0]).toHaveTextContent(/^طالب تجريبي 1METC-2026-0001 · علوم الحاسوب$/);
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(/^[^·]*$/);
  });

  it("says when no graduate matches", async () => {
    const server = registry();
    serveList(server, LIST, [], "year=5&owing=1");
    renderApp("/reports/graduates/list?year=5&owing=1");
    expect(await screen.findByText(t("reports.noGraduates"))).toBeVisible();
  });
});
