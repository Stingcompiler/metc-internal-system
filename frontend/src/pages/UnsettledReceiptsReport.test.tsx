import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const COLLECTOR = ["students.read", "payments.collect"];
const REPORT = "/reports/unsettled-receipts/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const PAPER = {
  id: 7,
  paper_number: "B-0001",
  business_date: "2026-12-01",
  age: 4,
  currency: "USD",
  amount: "350.00",
  outcome: "credited",
  outcome_label: "رصيد للطالب قيد المراجعة",
  reason: "PERMIT_NOT_ISSUED_YET",
  student: { id: 101, system_no: "METC-2026-0001", university_no: "", name_ar: "طالب تجريبي ١" },
  written_student_no: "METC-2026-0001",
  written_name: "",
  posted_by: "موظف الحسابات التجريبي",
  posted_at: "2026-12-05T09:00:00Z",
};

const UNSETTLED = {
  extracted_at: EXTRACTED,
  totals: [
    { outcome: "credited", outcome_label: "رصيد للطالب قيد المراجعة", currency: "USD", papers: 1, amount: "350.00", oldest: "2026-12-01" },
    { outcome: "held", outcome_label: "قيد التعريف", currency: "SDG", papers: 2, amount: "95000.00", oldest: "2026-11-20" },
  ],
  papers: [
    PAPER,
    {
      ...PAPER,
      id: 8,
      paper_number: "B-0002",
      business_date: "2026-12-05",
      age: 0,
      currency: "SDG",
      amount: "75000.00",
      outcome: "held",
      outcome_label: "قيد التعريف",
      reason: "STUDENT_UNKNOWN",
      student: null,
      written_student_no: "",
      written_name: "منى",
    },
    {
      ...PAPER,
      id: 9,
      paper_number: "B-0003",
      outcome: "held",
      reason: "SOMETHING_NEW",
      student: null,
      written_student_no: "",
      written_name: "",
    },
  ],
};

const QUIET = {
  "/reports/collection/": {
    extracted_at: EXTRACTED,
    since: "2026-12-05",
    until: "2026-12-05",
    department: null,
    totals: [],
    collectors: [],
    fees: [],
    credited: [],
    methods: [],
    change: [],
  },
  "/reports/arrears/": { extracted_at: EXTRACTED, department: null, status: null, fees: [], totals: [] },
  "/reports/credits/": { extracted_at: EXTRACTED, department: null, rows: [], totals: [] },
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

function finance(permissions = COLLECTOR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([]));
  server.on("GET", REPORT, () => json(UNSETTLED));
  for (const [path, body] of Object.entries(QUIET)) server.on("GET", path, () => json(body));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.unsettled") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.unsettledTotals") });
  return section();
}

describe("paper receipts not settled", () => {
  it("counts them by outcome and currency, with the oldest day of each", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const totals = within(report).getByRole("table", { name: t("reports.unsettledTotals") });
    expect(within(totals).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.outcome"),
      t("reports.currency"),
      t("reports.papers"),
      t("reports.amount"),
      t("reports.oldestDay"),
    ]);
    const [credited, held] = within(totals).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(credited as HTMLElement).getByRole("rowheader")).toHaveTextContent(t("paper.credited"));
    expect(within(credited as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "دولار",
      "١",
      "٣٥٠ دولار",
      formatDate("2026-12-01"),
    ]);
    expect(within(held as HTMLElement).getByRole("rowheader")).toHaveTextContent(t("paper.held"));
    expect(held).toHaveTextContent(`ج.س٢٩٥٬٠٠٠ ج.س${formatDate("2026-11-20")}`);
  });

  it("lists each paper, the oldest first, with its age, who paid, why, and who posted it", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    const papers = within(report).getByRole("table", { name: t("reports.unsettled") });
    expect(within(papers).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("paper.one"),
      t("paper.businessDate"),
      t("reports.ageDays"),
      t("reports.payer"),
      t("reports.amount"),
      t("paper.reason"),
      t("paper.postedBy"),
    ]);
    const [first, named, unknown] = within(papers).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(first as HTMLElement).getByRole("link", { name: "B-0001" })).toHaveAttribute(
      "href",
      "/receipts/paper/7",
    );
    expect(within(first as HTMLElement).getByRole("rowheader")).toHaveTextContent(`B-0001${t("paper.credited")}`);
    expect(within(first as HTMLElement).getByRole("link", { name: "طالب تجريبي ١" })).toHaveAttribute(
      "href",
      "/students/101",
    );
    expect(within(first as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      formatDate("2026-12-01"),
      "٤",
      "طالب تجريبي ١",
      "٣٥٠ دولار",
      t("paper.reasonPermitNotIssuedYet"),
      "موظف الحسابات التجريبي",
    ]);
    const cells = within(named as HTMLElement).getAllByRole("cell");
    expect(cells[1]).toHaveTextContent(/^٠$/);
    expect(cells[2]).toHaveTextContent(/^منى$/);
    expect(cells[3]).toHaveTextContent(/^٧٥٬٠٠٠ ج\.س$/);
    expect(cells[4]).toHaveTextContent(t("paper.reasonStudentUnknown"));
    expect(within(named as HTMLElement).queryByRole("link", { name: "منى" })).toBeNull();
    // Nothing written of who paid, and a reason the page does not know yet, are still said.
    const last = within(unknown as HTMLElement).getAllByRole("cell");
    expect(last[2]).toHaveTextContent(t("paper.payerUnknown"));
    expect(last[4]).toHaveTextContent(/^SOMETHING_NEW$/);
  });

  it("says when every paper was settled", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...UNSETTLED, totals: [], papers: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.unsettled") })).findByText(
        t("reports.noUnsettled"),
      ),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.unsettled") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not collect", async () => {
    const server = serverFor(["students.read", "treasury.read"]);
    server.on("GET", "/reports/cash-counts/", () =>
      json({ extracted_at: EXTRACTED, since: "2026-12-01", until: "2026-12-05", differences_only: false, days: [], totals: [] }),
    );
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.cashCounts") });
    expect(screen.queryByRole("region", { name: t("reports.unsettled") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});
