import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT } from "../test/students";

const ACCOUNTANT = ["students.read", "payments.collect"];
const REPORT = "/reports/clearance/";
const REVIEWS = "/reports/clearance/reviews/";
const FEES = "/reports/clearance/fees/";
const EXTRACTED = "2026-12-06T10:30:00Z";

const count = (kind: number, kind_name: string, currency: string, changes: Record<string, unknown> = {}) => ({
  kind,
  kind_name,
  currency,
  cleared: 0,
  settlement: 0,
  owed: "0.00",
  unpaid: 0,
  remaining: "0.00",
  unconfirmed: 0,
  unconfirmed_amount: "0.00",
  confirmed: 0,
  confirmed_amount: "0.00",
  ...changes,
});

const CLEARANCE = {
  extracted_at: EXTRACTED,
  since: "2026-12-06",
  until: "2026-12-06",
  department: null,
  rows: [
    count(3, "إفادة", "SDG", { settlement: 1, owed: "25000.00" }),
    count(2, "كشف درجات", "SDG", {
      cleared: 2,
      unpaid: 1,
      remaining: "25000.00",
      unconfirmed: 1,
      unconfirmed_amount: "40000.00",
    }),
    count(2, "كشف درجات", "USD", { cleared: 1, confirmed: 1, confirmed_amount: "40.00" }),
  ],
  totals: [
    count(0, "", "SDG", {
      cleared: 2,
      settlement: 1,
      owed: "25000.00",
      unpaid: 1,
      remaining: "25000.00",
      unconfirmed: 1,
      unconfirmed_amount: "40000.00",
    }),
    count(0, "", "USD", { cleared: 1, confirmed: 1, confirmed_amount: "40.00" }),
  ],
};

const QUIET = {
  "/reports/certificates/": { extracted_at: EXTRACTED, kind: null, department: null, statuses: [] },
  "/reports/certificate-decisions/": {
    extracted_at: EXTRACTED,
    kind: null,
    department: null,
    since: null,
    until: null,
    counts: [],
    returns: [],
    returns_total: 0,
  },
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(CLEARANCE));
  for (const [path, body] of Object.entries(QUIET)) server.on("GET", path, () => json(body));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.clearance") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.clearanceReviews") });
  return section();
}

describe("clearance and certificate fees", () => {
  it("counts the reviews by outcome and the fees by stage, each kind in each currency", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.clearanceDays")}: ${formatDate("2026-12-06")} · ${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const reviews = within(report).getByRole("table", { name: t("reports.clearanceReviews") });
    expect(within(reviews).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.certificateKind"),
      t("reports.clearedCount"),
      t("reports.settlementCount"),
      t("reports.foundOwed"),
    ]);
    const [, statement, transcript, dollars, poundsTotal] = within(reviews).getAllByRole("row") as HTMLElement[];
    expect(statement).toHaveTextContent(/^إفادة · ج\.س0125,000 ج\.س$/);
    expect(
      within(statement as HTMLElement).getByRole("link", { name: "إفادة · ج.س · عليه مستحقات: 1" }),
    ).toHaveAttribute("href", "/reports/clearance/reviews?kind=3&outcome=settlement&currency=SDG");
    // Nothing to open behind a zero.
    expect(within(statement as HTMLElement).getAllByRole("link")).toHaveLength(1);
    expect(transcript).toHaveTextContent(/^كشف درجات · ج\.س200 ج\.س$/);
    expect(dollars).toHaveTextContent(/^كشف درجات · دولار100 دولار$/);
    expect(poundsTotal).toHaveTextContent(/^المجموع · ج\.س2125,000 ج\.س$/);
    expect(
      within(poundsTotal as HTMLElement).getByRole("link", { name: "المجموع · ج.س · خالي الطرف: 2" }),
    ).toHaveAttribute("href", "/reports/clearance/reviews?outcome=cleared&currency=SDG");

    const fees = within(report).getByRole("table", { name: t("reports.certificateFees") });
    expect(within(fees).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.certificateKind"),
      t("reports.feeUnpaid"),
      t("reports.feeUnconfirmed"),
      t("reports.feeConfirmed"),
    ]);
    const [, , feeTranscript, feeDollars] = within(fees).getAllByRole("row") as HTMLElement[];
    expect(feeTranscript).toHaveTextContent(
      `كشف درجات · ج.س1${t("reports.feeRemaining")}: 25,000 ج.س10`,
    );
    expect(
      within(feeTranscript as HTMLElement).getByRole("link", { name: "كشف درجات · ج.س · لم يُسدَّد كاملاً: 1" }),
    ).toHaveAttribute("href", "/reports/clearance/fees?stage=unpaid&kind=2&currency=SDG");
    expect(
      within(feeTranscript as HTMLElement).getByRole("link", { name: "كشف درجات · ج.س · سُدِّد ولم يؤكَّد: 1" }),
    ).toHaveAttribute("href", "/reports/clearance/fees?stage=unconfirmed&kind=2&currency=SDG");
    expect(feeDollars).toHaveTextContent(`كشف درجات · دولار001${t("reports.feeConfirmedAmount")}: 40 دولار`);
  });

  it("is read for the department and days chosen, and its numbers open with them", async () => {
    const server = finance();
    const chosen = "department=2&from=2026-12-01&to=2026-12-06";
    server.on("GET", `${REPORT}?${chosen}`, () =>
      json({ ...CLEARANCE, department: 2, since: "2026-12-01", until: "2026-12-06" }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), "2");
    await user.type(within(section()).getByLabelText(t("reports.from")), "2026-12-01");
    await user.type(within(section()).getByLabelText(t("reports.to")), "2026-12-06");
    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?${chosen}`)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${formatDate("2026-12-01")} – ${formatDate("2026-12-06")} · ${t("reports.department")}: ${BA.name}`,
      ),
    );
    expect(
      within(section()).getByRole("link", { name: "كشف درجات · دولار · أُكِّد في الأيام: 1" }),
    ).toHaveAttribute("href", `/reports/clearance/fees?stage=confirmed&${chosen}&kind=2&currency=USD`);
    expect(within(section()).getByRole("link", { name: "إفادة · ج.س · عليه مستحقات: 1" })).toHaveAttribute(
      "href",
      `/reports/clearance/reviews?${chosen}&kind=3&outcome=settlement&currency=SDG`,
    );
  });

  it("says when the days had nothing", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...CLEARANCE, rows: [], totals: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.clearance") })).findByText(
        t("reports.noClearance"),
      ),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.clearance") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is finance's alone", async () => {
    const server = finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.clearance") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const STUDENT = { id: 7, system_no: "IT-00007", university_no: "", name_ar: "أحمد علي" };

const REVIEW = {
  id: 41,
  request: { id: 12, number: 1012, student: STUDENT, department_name: IT.name, kind_name: "إفادة" },
  outcome: "settlement",
  outcome_label: "عليه مستحقات",
  owed: "25000.00",
  currency: "SDG",
  reviewed_by: "المدير المالي",
  reviewed_at: "2026-12-06T09:00:00Z",
};

describe("the reviews behind a clearance number", () => {
  it("names what it was opened by and lists each review with who made it", async () => {
    const server = finance();
    serveList(server, REVIEWS, [REVIEW], "kind=3&outcome=settlement&currency=SDG");
    renderApp("/reports/clearance/reviews?kind=3&outcome=settlement&currency=SDG");

    const table = await screen.findByRole("table", { name: t("reports.clearanceReviewsBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.clearanceReviewsBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.clearanceDays")}: ${t("reports.today")} · ${t("reports.certificateKind")}: إفادة · ${t("reports.outcome")}: عليه مستحقات · ${t("reports.currency")}: ج.س`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: 1`);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "1012" })).toHaveAttribute("href", "/certificates/12");
    expect(within(row as HTMLElement).getByRole("link", { name: "أحمد علي" })).toHaveAttribute("href", "/students/7");
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      `أحمد عليIT-00007 · ${IT.name}`,
      "عليه مستحقات",
      "25,000 ج.س",
      `المدير المالي${formatDateTime("2026-12-06T09:00:00Z")}`,
    ]);
  });

  it("names the days it was opened with", async () => {
    const server = finance();
    serveList(server, REVIEWS, [], "from=2026-12-01&to=2026-12-06");
    renderApp("/reports/clearance/reviews?from=2026-12-01&to=2026-12-06");
    expect(await screen.findByText(t("reports.noClearanceRows"))).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.clearanceDays")}: ${formatDate("2026-12-01")} – ${formatDate("2026-12-06")}`,
    );
  });
});

const FEE = {
  id: 12,
  number: 1012,
  student: STUDENT,
  department_name: IT.name,
  kind_name: "كشف درجات",
  currency: "SDG",
  amount: "40000.00",
  remaining: "25000.00",
  since: "2026-12-04T08:00:00Z",
};

describe("the requests behind a fee number", () => {
  it("lists what is left of each fee and since when it waits, as it stands today", async () => {
    const server = finance();
    serveList(server, FEES, [FEE], "stage=unpaid&kind=2&currency=SDG");
    renderApp("/reports/clearance/fees?stage=unpaid&kind=2&currency=SDG");

    const table = await screen.findByRole("table", { name: t("reports.clearanceFeesBehind") });
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.feeStage")}: ${t("reports.feeUnpaid")} · ${t("reports.certificateKind")}: كشف درجات · ${t("reports.currency")}: ج.س`,
    );
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.request"),
      t("reports.student"),
      t("reports.feeAmount"),
      t("reports.feeRemaining"),
      t("reports.waitingSince"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "1012" })).toHaveAttribute("href", "/certificates/12");
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      `أحمد عليIT-00007 · ${IT.name}`,
      "40,000 ج.س",
      "25,000 ج.س",
      formatDateTime("2026-12-04T08:00:00Z"),
    ]);
  });

  it("dates what was confirmed by its confirmation, on the days it was opened with", async () => {
    const server = finance();
    serveList(server, FEES, [{ ...FEE, remaining: "0.00" }], "stage=confirmed&from=2026-12-01");
    renderApp("/reports/clearance/fees?stage=confirmed&from=2026-12-01");

    const table = await screen.findByRole("table", { name: t("reports.clearanceFeesBehind") });
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.feeStage")}: ${t("reports.feeConfirmed")} · ${t("reports.clearanceDays")}: ${formatDate("2026-12-01")} – …`,
    );
    expect(within(table).getAllByRole("columnheader").at(-1)).toHaveTextContent(t("reports.confirmedOn"));
  });
});
