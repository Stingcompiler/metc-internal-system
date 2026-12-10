import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const OPERATOR = ["treasury.read", "treasury.keep"];
const REPORT = "/reports/cash-counts/";
const EXTRACTED = "2026-12-05T10:30:00Z";

const DAY = {
  session: 23,
  business_date: "2026-12-05",
  opened_at: "2026-12-05T06:00:00Z",
  status: "closed",
  closed_automatically: false,
  currency: "SDG",
  opening_counted: "195000.00",
  opening_difference: "-5000.00",
  opening_explanation: "نقص عن إقفال أمس",
  cash_in: "30000.00",
  cash_out: "10000.00",
  expected: "215000.00",
  closing_counted: "214000.00",
  closing_difference: "-1000.00",
  closing_explanation: "ألف ناقصة عند العد",
};

const COUNTS = {
  extracted_at: EXTRACTED,
  since: "2026-12-01",
  until: "2026-12-05",
  differences_only: false,
  days: [
    DAY,
    {
      ...DAY,
      session: 22,
      business_date: "2026-12-04",
      opened_at: "2026-12-04T06:30:00Z",
      status: "open",
      currency: "USD",
      opening_counted: "50.00",
      opening_difference: "0.00",
      opening_explanation: "",
      cash_in: "0.00",
      cash_out: "0.00",
      expected: "50.00",
      closing_counted: null,
      closing_difference: null,
      closing_explanation: "",
    },
  ],
  totals: [
    { currency: "SDG", days: 3, cash_in: "30000.00", cash_out: "10000.00", differences: 1, difference: "-6000.00" },
    { currency: "USD", days: 3, cash_in: "0.00", cash_out: "0.00", differences: 0, difference: "0.00" },
  ],
};

function treasury(permissions = OPERATOR): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", REPORT, () => json(COUNTS));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.cashCounts") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.cashTotals") });
  return section();
}

describe("the cash count", () => {
  it("totals each currency over the days, its cash in and out and what the counts differed by", async () => {
    treasury();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.businessDays")}: ${formatDate("2026-12-01")} – ${formatDate("2026-12-05")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const totals = within(report).getByRole("table", { name: t("reports.cashTotals") });
    expect(within(totals).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.currency"),
      t("reports.cashDays"),
      t("cash.in"),
      t("cash.out"),
      t("reports.daysDiffering"),
      t("cash.difference"),
    ]);
    const [pounds, dollars] = within(totals).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(pounds as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "3",
      "30,000 ج.س",
      "10,000 ج.س",
      "1",
      "-6,000 ج.س",
    ]);
    expect(dollars).toHaveTextContent(/^دولار30 دولار0 دولار00 دولار$/);
  });

  it("shows each day as its session does, opening it, with each difference and its reason", async () => {
    treasury();
    renderApp("/reports");
    const report = await shown();

    const days = within(report).getByRole("table", { name: t("reports.cashCounts") });
    expect(within(days).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.session"),
      t("cash.openingCounted"),
      t("cash.in"),
      t("cash.out"),
      t("cash.expected"),
      t("cash.closingCounted"),
    ]);
    const [closed, open] = within(days).getAllByRole("row").slice(1) as HTMLElement[];
    // A day may hold several sessions, so a row is told by when its session opened.
    const openedAt = formatDateTime("2026-12-05T06:00:00Z");
    expect(within(closed as HTMLElement).getByRole("link", { name: openedAt })).toHaveAttribute(
      "href",
      "/treasury/sessions/23",
    );
    expect(within(closed as HTMLElement).getByRole("rowheader").textContent).toBe(`${openedAt}ج.س`);
    const [opening, cashIn, cashOut, expected, closing] = within(closed as HTMLElement).getAllByRole("cell");
    expect(opening).toHaveTextContent(`195,000 ج.س${t("cash.difference")}: -5,000 ج.س · نقص عن إقفال أمس`);
    expect(cashIn).toHaveTextContent(/^30,000 ج\.س$/);
    expect(cashOut).toHaveTextContent(/^10,000 ج\.س$/);
    expect(expected).toHaveTextContent(/^215,000 ج\.س$/);
    expect(closing).toHaveTextContent(`214,000 ج.س${t("cash.difference")}: -1,000 ج.س · ألف ناقصة عند العد`);

    expect(within(open as HTMLElement).getByRole("rowheader")).toHaveTextContent(t("cash.open"));
    const cells = within(open as HTMLElement).getAllByRole("cell");
    expect(cells[0]).toHaveTextContent(/^50 دولار$/);
    expect(cells[4]).toHaveTextContent(t("reports.stillOpen"));
  });

  it("says a session that closed on its own was not counted, and not that it is still open", async () => {
    const server = treasury();
    const left = {
      ...DAY,
      closed_automatically: true,
      closing_counted: null,
      closing_difference: null,
      closing_explanation: "",
    };
    server.on("GET", REPORT, () => json({ ...COUNTS, days: [left] }));
    renderApp("/reports");
    const report = await shown();

    const [row] = within(within(report).getByRole("table", { name: t("reports.cashCounts") }))
      .getAllByRole("row")
      .slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(t("cash.closedAuto"));
    const cells = within(row as HTMLElement).getAllByRole("cell");
    expect(cells[4]).toHaveTextContent(t("reports.notCounted"));
    expect(cells[4]).not.toHaveTextContent(t("reports.stillOpen"));
  });

  it("is narrowed to days and to the days that differed", async () => {
    const server = treasury();
    const narrowed = `${REPORT}?from=2026-11-01&to=2026-11-30&differences=1`;
    server.on("GET", narrowed, () =>
      json({ ...COUNTS, since: "2026-11-01", until: "2026-11-30", differences_only: true, days: [DAY] }),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.type(within(section()).getByLabelText(t("reports.from")), "2026-11-01");
    await user.type(within(section()).getByLabelText(t("reports.to")), "2026-11-30");
    await user.click(within(section()).getByLabelText(t("reports.differencesOnly")));
    await waitFor(() => expect(server.callsTo("GET", narrowed)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.businessDays")}: ${formatDate("2026-11-01")} – ${formatDate("2026-11-30")} · ${t("reports.differencesOnly")}`,
      ),
    );
  });

  it("says when the box had no days", async () => {
    const server = treasury();
    server.on("GET", REPORT, () => json({ ...COUNTS, days: [], totals: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.cashCounts") })).findByText(t("reports.noCashDays")),
    ).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = treasury();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.cashCounts") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("shows who reads the box alone no other office's reports, and is reached from the menu", async () => {
    const server = treasury();
    renderApp("/reports");
    await shown();
    expect(screen.getAllByRole("link", { name: t("nav.reports") }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("region", { name: t("reports.certificates") })).toBeNull();
    expect(server.callsTo("GET", "/reports/certificates/")).toHaveLength(0);
    expect(server.callsTo("GET", "/reports/certificate-decisions/")).toHaveLength(0);
  });

  it("is not shown to who does not read the box", async () => {
    const server = serverFor(["certificates.decide"]);
    server.on("GET", "/reports/certificates/", () =>
      json({ extracted_at: EXTRACTED, kind: null, department: null, statuses: [] }),
    );
    server.on("GET", "/reports/certificate-decisions/", () =>
      json({ extracted_at: EXTRACTED, kind: null, department: null, since: null, until: null, counts: [], returns: [], returns_total: 0 }),
    );
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.certificates") });
    expect(screen.queryByRole("region", { name: t("reports.cashCounts") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});
