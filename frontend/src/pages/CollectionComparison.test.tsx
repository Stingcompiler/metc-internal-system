import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { BA, IT } from "../test/students";

const ACCOUNTANT = ["students.read", "payments.collect"];
const REPORT = "/reports/collection/comparison/";
const RECEIPTS = "/reports/collection/receipts/";
const EXTRACTED = "2026-12-06T10:30:00Z";
const OLD = { id: 4, name: "2025-2026" };
const NOW = { id: 7, name: "2026-2027" };

const COMPARISON = {
  extracted_at: EXTRACTED,
  department: null,
  base_currency: "SDG",
  years: [OLD, NOW],
  departments: [
    { id: BA.id, name: BA.name },
    { id: IT.id, name: IT.name },
  ],
  cells: [
    { year: NOW.id, department: BA.id, currency: "SDG", receipts: 1, amount: "250000.00" },
    { year: OLD.id, department: IT.id, currency: "SDG", receipts: 1, amount: "350000.00" },
    { year: NOW.id, department: IT.id, currency: "SDG", receipts: 2, amount: "700000.00" },
    { year: NOW.id, department: IT.id, currency: "USD", receipts: 1, amount: "350.00" },
  ],
  totals: [
    { year: OLD.id, currency: "SDG", receipts: 1, amount: "350000.00" },
    { year: NOW.id, currency: "SDG", receipts: 3, amount: "950000.00" },
    { year: NOW.id, currency: "USD", receipts: 1, amount: "350.00" },
  ],
  base_totals: [
    { year: OLD.id, amount: null },
    { year: NOW.id, amount: "1825000.00" },
  ],
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(COMPARISON));
  server.on("GET", "/college/years/", () =>
    json([
      { ...OLD, start_year: 2025, status: "closed", terms: [] },
      { ...NOW, start_year: 2026, status: "open", terms: [] },
    ]),
  );
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.comparison") });
}

const POUNDS = `${t("reports.comparisonIn")} ج.س`;
const DOLLARS = `${t("reports.comparisonIn")} دولار`;

async function shown() {
  await screen.findByRole("table", { name: POUNDS });
  return section();
}

function width(bar: HTMLElement): string | null {
  return bar.querySelectorAll("rect")[1]?.getAttribute("width") ?? null;
}

describe("collection compared by year and department", () => {
  it("draws each year against the year that took in the most, and writes its amount beside it", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const pounds = within(report).getByRole("figure", { name: `${POUNDS} · ${t("reports.comparisonBars")}` });
    expect(pounds).toHaveTextContent("2025-2026٣٥٠٬٠٠٠ ج.س2026-2027٩٥٠٬٠٠٠ ج.س");
    expect(width(within(pounds).getByTestId(`bar-SDG-${OLD.id}`))).toBe(`${(350000 / 950000) * 100}%`);
    expect(width(within(pounds).getByTestId(`bar-SDG-${NOW.id}`))).toBe("100%");
    // Dollars are drawn against dollars alone: the one year is the whole bar.
    const dollars = within(report).getByRole("figure", { name: `${DOLLARS} · ${t("reports.comparisonBars")}` });
    expect(dollars).toHaveTextContent("2026-2027٣٥٠ دولار");
    expect(width(within(dollars).getByTestId(`bar-USD-${NOW.id}`))).toBe("100%");
  });

  it("puts every department's year in a table beside the bars, each amount opening its receipts", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    const pounds = within(report).getByRole("table", { name: POUNDS });
    expect(within(pounds).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.department"),
      "2025-2026",
      "2026-2027",
    ]);
    const [business, it, total] = within(pounds).getAllByRole("row").slice(1) as [HTMLElement, HTMLElement, HTMLElement];
    expect(within(business).getByRole("rowheader")).toHaveTextContent(BA.name);
    expect(business).toHaveTextContent(`${BA.name}—٢٥٠٬٠٠٠ ج.س`);
    expect(it).toHaveTextContent(`${IT.name}٣٥٠٬٠٠٠ ج.س٧٠٠٬٠٠٠ ج.س`);
    expect(total).toHaveTextContent(`${t("reports.total")}٣٥٠٬٠٠٠ ج.س٩٥٠٬٠٠٠ ج.س`);
    expect(
      within(it).getByRole("link", { name: `${IT.name} · 2025-2026: ٣٥٠٬٠٠٠ ج.س` }),
    ).toHaveAttribute("href", `/reports/collection/receipts?year=${OLD.id}&department=${IT.id}&currency=SDG`);
    expect(
      within(total).getByRole("link", { name: `${t("reports.total")} · 2026-2027: ٩٥٠٬٠٠٠ ج.س` }),
    ).toHaveAttribute("href", `/reports/collection/receipts?year=${NOW.id}&currency=SDG`);

    // The dollar table has only the department that took dollars, and a dash for the year without.
    const dollars = within(report).getByRole("table", { name: DOLLARS });
    const rows = within(dollars).getAllByRole("row").slice(1) as HTMLElement[];
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent(`${IT.name}—٣٥٠ دولار`);
  });

  it("weighs every year in pounds, and says so when a receipt of the year had no rate", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    const base = within(report).getByRole("figure", { name: `${t("reports.comparisonInBase")} ج.س` });
    expect(base).toHaveTextContent(`2025-2026${t("reports.noRateYear")}2026-2027١٬٨٢٥٬٠٠٠ ج.س`);
    expect(width(within(base).getByTestId(`bar-base-${OLD.id}`))).toBe("0%");
    expect(width(within(base).getByTestId(`bar-base-${NOW.id}`))).toBe("100%");
    expect(within(report).getByText(t("reports.comparisonBaseNote"))).toBeVisible();
  });

  it("asks for one department, and its amounts open that department's receipts", async () => {
    const server = finance();
    server.on("GET", `${REPORT}?department=${BA.id}`, () => json({ ...COMPARISON, department: BA.id }));
    const user = userEvent.setup();
    renderApp("/reports");
    const report = await shown();

    await user.selectOptions(within(report).getByLabelText(t("reports.department")), String(BA.id));
    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?department=${BA.id}`)).toHaveLength(1));
    await waitFor(() =>
      expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.department")}: ${BA.name}`,
      ),
    );
    const pounds = within(report).getByRole("table", { name: POUNDS });
    expect(
      within(pounds).getByRole("link", { name: `${t("reports.total")} · 2025-2026: ٣٥٠٬٠٠٠ ج.س` }),
    ).toHaveAttribute("href", `/reports/collection/receipts?department=${BA.id}&year=${OLD.id}&currency=SDG`);
  });

  it("says when nothing was collected yet", async () => {
    const server = finance();
    server.on("GET", REPORT, () =>
      json({ ...COMPARISON, years: [], departments: [], cells: [], totals: [], base_totals: [] }),
    );
    renderApp("/reports");
    expect(await within(await screen.findByRole("region", { name: t("reports.comparison") })).findByText(
      t("reports.noComparison"),
    )).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
    expect(within(section()).queryByRole("figure")).toBeNull();
  });

  it("shows a refusal", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(403, "NOT_ALLOWED", "ليس من صلاحيتك."));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.comparison") })).findByText("ليس من صلاحيتك."),
    ).toBeVisible();
  });

  it("is not shown to whom does not collect", async () => {
    finance(["students.read"]);
    renderApp("/reports");
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("region", { name: t("reports.comparison") })).toBeNull();
  });
});

describe("the receipts behind a year", () => {
  it("names the whole year when no days are asked for, and asks for the year", async () => {
    const server = finance();
    serveList(server, RECEIPTS, [], `currency=USD&year=${OLD.id}`);
    renderApp(`/reports/collection/receipts?year=${OLD.id}&currency=USD`);
    expect(await screen.findByText(t("reports.noCollection"))).toBeVisible();
    await waitFor(() =>
      expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(`${t("reports.year")}: 2025-2026`),
    );
    expect(screen.getByLabelText(t("reports.filters"))).not.toHaveTextContent(t("reports.businessDays"));
  });

  it("names the days and the year when both are asked for", async () => {
    const server = finance();
    serveList(server, RECEIPTS, [], `from=2026-12-01&to=2026-12-04&year=${NOW.id}`);
    renderApp(`/reports/collection/receipts?from=2026-12-01&to=2026-12-04&year=${NOW.id}`);
    expect(await screen.findByText(t("reports.noCollection"))).toBeVisible();
    await waitFor(() =>
      expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(`${t("reports.year")}: 2026-2027`),
    );
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent(t("reports.businessDays"));
  });
});
