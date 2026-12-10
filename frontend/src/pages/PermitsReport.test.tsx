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
const REPORT = "/reports/permits/";
const LIST = "/reports/permits/list/";
const EXCLUDED = "/reports/permits/excluded/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const SCIENCE = { department: 1, department_name: IT.name, program: 7, program_name: "علوم الحاسوب" };
const BUSINESS = { department: 2, department_name: BA.name, program: 11, program_name: "المحاسبة" };

const PERMITS = {
  extracted_at: EXTRACTED,
  year: { id: YEAR.id, name: "2026-2027" },
  department: null,
  kind: null,
  rows: [
    { ...BUSINESS, issued: 1, expired: 0, collected: 0, cancelled: 0, replaced: 0 },
    { ...SCIENCE, issued: 2, expired: 1, collected: 3, cancelled: 1, replaced: 1 },
  ],
  issued: 3,
  expired: 1,
  collected: 3,
  cancelled: 1,
  replaced: 1,
  exclusions: [
    { reason: "ENROLLMENT_NOT_ACTIVE", reason_label: "ليس نشطاً", count: 2 },
    { reason: "DOCS_PENDING", reason_label: "مستند القبول لم يكتمل", count: 1 },
  ],
  excluded: 3,
};

function registry(permissions = REGISTRAR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", REPORT, () => json(PERMITS));
  server.on("GET", "/reports/certificates/", () => json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }));
  server.on("GET", "/reports/certificate-decisions/", () =>
    json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.permits") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.permits") });
  return section();
}

describe("the permits issued and left out", () => {
  it("counts each program's permits by their state today, every number opening its permits", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.permitKind")}: ${t("reports.allPermitKinds")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const table = within(report).getByRole("table", { name: t("reports.permits") });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.program"),
      t("permit.issued"),
      t("permit.expired"),
      t("permit.collected"),
      t("permit.cancelled"),
      t("permit.replaced"),
    ]);
    const rows = within(table).getAllByRole("row") as HTMLElement[];
    expect(rows).toHaveLength(4);
    expect(within(rows[1] as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["1", "0", "0", "0", "0"]);

    const science = rows[2] as HTMLElement;
    const opens = (label: string, count: string) =>
      within(science).getByRole("link", { name: `علوم الحاسوب · ${label}: ${count}` }).getAttribute("href");
    expect(opens(t("permit.issued"), "2")).toBe("/reports/permits/list?year=5&program=7&state=issued");
    expect(opens(t("permit.expired"), "1")).toBe("/reports/permits/list?year=5&program=7&state=expired");
    expect(opens(t("permit.collected"), "3")).toBe("/reports/permits/list?year=5&program=7&state=collected");
    expect(opens(t("permit.cancelled"), "1")).toBe("/reports/permits/list?year=5&program=7&state=cancelled");
    expect(opens(t("permit.replaced"), "1")).toBe("/reports/permits/list?year=5&program=7&state=replaced");

    const totals = rows[3] as HTMLElement;
    expect(within(totals).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["3", "1", "3", "1", "1"]);
    expect(
      within(totals).getByRole("link", { name: `${t("reports.total")} · ${t("permit.collected")}: 3` }),
    ).toHaveAttribute("href", "/reports/permits/list?year=5&state=collected");
  });

  it("counts who the year's batches left out by reason, each opening the students", async () => {
    registry();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByRole("heading", { level: 3, name: t("reports.excluded") })).toBeVisible();
    const table = within(report).getByRole("table", { name: t("reports.excluded") });
    const rows = within(table).getAllByRole("row") as HTMLElement[];
    expect(rows.map((row) => row.textContent)).toEqual([
      `${t("reports.reason")}${t("reports.count")}`,
      "ليس نشطاً2",
      "مستند القبول لم يكتمل1",
      `${t("reports.total")}3`,
    ]);
    expect(within(table).getByRole("link", { name: "ليس نشطاً: 2" })).toHaveAttribute(
      "href",
      "/reports/permits/excluded?year=5&reason=ENROLLMENT_NOT_ACTIVE",
    );
    expect(
      within(table).getByRole("link", { name: `${t("reports.excluded")} · ${t("reports.total")}: 3` }),
    ).toHaveAttribute("href", "/reports/permits/excluded?year=5");
  });

  it("is narrowed to a year, a department and a kind; the kind leaves the exclusions alone", async () => {
    const server = registry();
    const narrowed = `${REPORT}?year=5&department=1&kind=batch`;
    server.on("GET", narrowed, () =>
      json({ ...PERMITS, department: 1, kind: "batch", rows: [PERMITS.rows[1]] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.selectOptions(within(section()).getByLabelText(t("reports.year")), "5");
    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "1");
    const kinds = within(section()).getByLabelText(t("reports.permitKind"));
    expect(within(kinds).getAllByRole("option").map((option) => option.textContent)).toEqual([
      t("reports.allPermitKinds"),
      t("reports.permitKinds.batch"),
      t("reports.permitKinds.individual"),
      t("reports.permitKinds.advance"),
      t("reports.permitKinds.freeze"),
      t("reports.permitKinds.withdrawal"),
      t("reports.permitKinds.exam"),
      t("reports.permitKinds.settlement"),
      t("reports.permitKinds.certificate"),
    ]);
    await user.selectOptions(kinds, "batch");

    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    const line = within(section()).getByLabelText(t("reports.filters"));
    await waitFor(() =>
      expect(line).toHaveTextContent(
        `${t("reports.department")}: ${IT.name} · ${t("reports.permitKind")}: ${t("reports.permitKinds.batch")}`,
      ),
    );
    expect(
      within(section()).getByRole("link", { name: `علوم الحاسوب · ${t("permit.issued")}: 2` }),
    ).toHaveAttribute("href", "/reports/permits/list?year=5&department=1&kind=batch&program=7&state=issued");
    // A batch's exclusions are of no kind but the batch's: they keep the year and department.
    expect(within(section()).getByRole("link", { name: "ليس نشطاً: 2" })).toHaveAttribute(
      "href",
      "/reports/permits/excluded?year=5&department=1&reason=ENROLLMENT_NOT_ACTIVE",
    );
  });

  it("says when the year has no permits and no one was left out", async () => {
    const server = registry();
    server.on("GET", REPORT, () =>
      json({ ...PERMITS, rows: [], issued: 0, expired: 0, collected: 0, cancelled: 0, replaced: 0, exclusions: [], excluded: 0 }),
    );
    renderApp("/reports");
    const report = await screen.findByRole("region", { name: t("reports.permits") });
    expect(await within(report).findByText(t("reports.noPermits"))).toBeVisible();
    expect(within(report).getByText(t("reports.noExcluded"))).toBeVisible();
    expect(within(report).queryByRole("table")).toBeNull();
  });

  it("says when no year was studied yet", async () => {
    const server = registry();
    server.on("GET", REPORT, () => json({ ...PERMITS, year: null, rows: [], exclusions: [], excluded: 0 }));
    renderApp("/reports");
    const report = await screen.findByRole("region", { name: t("reports.permits") });
    expect(await within(report).findByText(t("reports.noYear"))).toBeVisible();
    expect(within(report).queryByText(t("reports.noExcluded"))).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = registry();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.permits") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not read student files", async () => {
    const server = registry(["certificates.decide"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.permits") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const REPLACED = {
  id: 41,
  number: 260041,
  student: 101,
  system_no: "METC-2026-0001",
  name_ar: "طالب تجريبي 1",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  year_name: "2026-2027",
  kind: "batch",
  kind_label: "جماعي",
  total: "350000.00",
  currency: "SDG",
  state: "replaced",
  state_label: "مستبدل",
  expires_on: "2026-12-12",
  created_at: "2026-11-20T09:00:00Z",
};

const LEFT_OUT = {
  id: 5,
  student: 102,
  system_no: "METC-2026-0002",
  name_ar: "طالب تجريبي 2",
  department_name: IT.name,
  program_name: "علوم الحاسوب",
  semester_no: 3,
  term: { id: 9, year_name: "2026-2027", half_label: "الفصل الأول" },
  reason: "DOCS_PENDING",
  reason_label: "مستند القبول لم يكتمل",
  note: "مستند القبول ناقص: أصل الشهادة",
  batch_started_at: "2026-11-01T08:00:00Z",
};

describe("the permits behind a number", () => {
  it("names the year, the program, the kind and the state, and lists each permit", async () => {
    const server = registry();
    serveList(server, LIST, [REPLACED], "year=5&program=7&kind=batch&state=replaced");
    renderApp("/reports/permits/list?year=5&program=7&kind=batch&state=replaced");

    const table = await screen.findByRole("table", { name: t("reports.permitsBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.permitsBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.program")}: علوم الحاسوب · ${t("reports.permitKind")}: ${t("reports.permitKinds.batch")} · ${t("permit.replaced")}`,
    );
    expect(within(screen.getByLabelText(t("reports.filters"))).getByText("2026-2027")).toHaveAttribute("dir", "ltr");
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 1`);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "260041" })).toHaveAttribute("href", "/permits/41");
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 1" })).toHaveAttribute("href", "/students/101");
    expect(row).toHaveTextContent("جماعي");
    expect(row).toHaveTextContent("350,000 ج.س");
    expect(row).toHaveTextContent(t("permit.replaced"));
    expect(row).toHaveTextContent(`${t("permit.expiresOn")}: ${formatDate("2026-12-12")}`);
    expect(row).toHaveTextContent(formatDateTime("2026-11-20T09:00:00Z"));
  });

  it("says when no permit matches", async () => {
    const server = registry();
    serveList(server, LIST, [], "year=5&state=expired");
    renderApp("/reports/permits/list?year=5&state=expired");
    expect(await screen.findByText(t("reports.noPermits"))).toBeVisible();
  });
});

describe("who a batch left out for a reason", () => {
  it("names the reason and lists each student with the semester and the batch's note", async () => {
    const server = registry();
    serveList(server, EXCLUDED, [LEFT_OUT], "year=5&reason=DOCS_PENDING");
    renderApp("/reports/permits/excluded?year=5&reason=DOCS_PENDING");

    const table = await screen.findByRole("table", { name: t("reports.excludedBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.excludedBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.year")}: 2026-2027 · ${t("reports.reason")}: مستند القبول لم يكتمل`,
    );
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "طالب تجريبي 2" })).toHaveAttribute("href", "/students/102");
    expect(within(row as HTMLElement).getAllByRole("cell")[0]).toHaveTextContent(/^3الفصل الأول 2026-2027$/);
    expect(row).toHaveTextContent("مستند القبول ناقص: أصل الشهادة");
  });

  it("says when no one was left out", async () => {
    const server = registry();
    serveList(server, EXCLUDED, [], "year=5&reason=GRADUATED");
    renderApp("/reports/permits/excluded?year=5&reason=GRADUATED");
    expect(await screen.findByText(t("reports.noExcluded"))).toBeVisible();
  });
});
