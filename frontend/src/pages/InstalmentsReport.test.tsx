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
const REPORT = "/reports/instalments/";
const PERMITS = "/reports/instalments/permits/";
const AHEAD = "/reports/instalments/advance/";
const EXTRACTED = "2026-12-06T10:30:00Z";

const SECOND = { id: 8, year_name: "2026-2027", half_label: "الفصل الثاني" };

const INSTALMENTS = {
  extracted_at: EXTRACTED,
  today: "2026-12-06",
  department: null,
  due: [
    {
      window: "week",
      window_label: "يحل خلال سبعة أيام",
      currency: "SDG",
      permits: 2,
      amount: "300000.00",
      instalments: 2,
      left_after: "150000.00",
    },
    {
      window: "later",
      window_label: "يحل بعد ذلك",
      currency: "SDG",
      permits: 2,
      amount: "700000.00",
      instalments: 0,
      left_after: "0.00",
    },
    {
      window: "overdue",
      window_label: "فات آخر يوم له",
      currency: "USD",
      permits: 1,
      amount: "100.00",
      instalments: 1,
      left_after: "250.00",
    },
  ],
  advance: [{ term: SECOND, currency: "SDG", students: 1, amount: "350000.00" }],
  advance_totals: [{ currency: "SDG", students: 1, amount: "350000.00" }],
};

function finance(permissions = ACCOUNTANT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", REPORT, () => json(INSTALMENTS));
  return server;
}

function section() {
  return screen.getByRole("region", { name: t("reports.instalments") });
}

async function shown() {
  await screen.findByRole("table", { name: t("reports.duePermits") });
  return section();
}

describe("instalments and advance payments", () => {
  it("counts the live permits by how soon they are due, and the instalments among them open alone", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    expect(within(report).getByLabelText(t("reports.filters"))).toHaveTextContent(
      `${t("reports.department")}: ${t("reports.allDepartments")} · ${t("reports.today")}: ${formatDate("2026-12-06")} · ${t("reports.extractedAt")}: ${formatDateTime(EXTRACTED)}`,
    );
    const due = within(report).getByRole("table", { name: t("reports.duePermits") });
    expect(within(due).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.dueWindow"),
      t("reports.livePermits"),
      t("reports.amount"),
      t("reports.instalmentsCount"),
      t("reports.leftAfter"),
    ]);
    const [week, later, overdue] = within(due).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(week as HTMLElement).getByRole("rowheader")).toHaveTextContent(/^يحل خلال سبعة أيام · ج\.س$/);
    expect(within(week as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "٢",
      "٣٠٠٬٠٠٠ ج.س",
      "٢",
      "١٥٠٬٠٠٠ ج.س",
    ]);
    expect(
      within(week as HTMLElement).getByRole("link", { name: `يحل خلال سبعة أيام · ج.س · ${t("reports.livePermits")}: ٢` }),
    ).toHaveAttribute("href", "/reports/instalments/permits?window=week&currency=SDG");
    expect(
      within(overdue as HTMLElement).getByRole("link", {
        name: `فات آخر يوم له · دولار · ${t("reports.instalmentsCount")}: ١`,
      }),
    ).toHaveAttribute("href", "/reports/instalments/permits?window=overdue&currency=USD&partial=1");
    // Nothing to open where there is no instalment.
    expect(within(later as HTMLElement).getAllByRole("link")).toHaveLength(1);
  });

  it("shows what was paid on a term before registering in it, by term, with its total", async () => {
    finance();
    renderApp("/reports");
    const report = await shown();

    const ahead = within(report).getByRole("table", { name: t("reports.advancePayments") });
    expect(within(ahead).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.term"),
      t("reports.holders"),
      t("reports.paidAhead"),
    ]);
    const [term, total] = within(ahead).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(term as HTMLElement).getByRole("rowheader")).toHaveTextContent("الفصل الثاني 2026-2027ج.س");
    expect(within(term as HTMLElement).getByRole("link", { name: "الفصل الثاني 2026-2027 · ج.س: ١" })).toHaveAttribute(
      "href",
      "/reports/instalments/advance?term=8&currency=SDG",
    );
    expect(within(term as HTMLElement).getAllByRole("cell")[1]).toHaveTextContent(/^٣٥٠٬٠٠٠ ج\.س$/);
    expect(total).toHaveTextContent(`${t("reports.total")} · ج.س١٣٥٠٬٠٠٠ ج.س`);
  });

  it("is read for the department chosen, and its numbers open with it", async () => {
    const server = finance();
    server.on("GET", `${REPORT}?department=${BA.id}`, () => json({ ...INSTALMENTS, department: BA.id }));
    const user = userEvent.setup();
    renderApp("/reports");
    await shown();

    await user.selectOptions(within(section()).getByLabelText(t("reports.department")), String(BA.id));
    await waitFor(() => expect(server.callsTo("GET", `${REPORT}?department=${BA.id}`)).toHaveLength(1));
    await waitFor(() =>
      expect(within(section()).getByLabelText(t("reports.filters"))).toHaveTextContent(
        `${t("reports.department")}: ${BA.name}`,
      ),
    );
    expect(
      within(section()).getByRole("link", { name: `يحل خلال سبعة أيام · ج.س · ${t("reports.livePermits")}: ٢` }),
    ).toHaveAttribute("href", `/reports/instalments/permits?department=${BA.id}&window=week&currency=SDG`);
    expect(within(section()).getByRole("link", { name: "الفصل الثاني 2026-2027 · ج.س: ١" })).toHaveAttribute(
      "href",
      `/reports/instalments/advance?department=${BA.id}&term=8&currency=SDG`,
    );
  });

  it("says when nothing is due and nothing was paid ahead", async () => {
    const server = finance();
    server.on("GET", REPORT, () => json({ ...INSTALMENTS, due: [], advance: [], advance_totals: [] }));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.instalments") })).findByText(t("reports.noDue")),
    ).toBeVisible();
    expect(within(section()).getByText(t("reports.noAdvance"))).toBeVisible();
    expect(within(section()).queryByRole("table")).toBeNull();
  });

  it("says why it could not be read", async () => {
    const server = finance();
    server.on("GET", REPORT, () => apiError(503, "UNAVAILABLE", "الخادم مشغول"));
    renderApp("/reports");
    expect(
      await within(await screen.findByRole("region", { name: t("reports.instalments") })).findByText("الخادم مشغول"),
    ).toBeVisible();
  });

  it("is not shown to who does not collect", async () => {
    const server = serverFor(["treasury.read"]);
    renderApp("/reports");
    await screen.findByRole("region", { name: t("reports.cashCounts") });
    expect(screen.queryByRole("region", { name: t("reports.instalments") })).toBeNull();
    expect(server.callsTo("GET", REPORT)).toHaveLength(0);
  });
});

const PERMIT = {
  id: 61,
  number: 4061,
  kind_label: "فردي",
  enrollment: 15,
  student: 7,
  system_no: "IT-00007",
  name_ar: "أحمد علي",
  department_name: IT.name,
  currency: "USD",
  total: "100.00",
  remaining: "350.00",
  expires_on: "2026-12-03",
  window: "overdue",
  window_label: "فات آخر يوم له",
};

describe("the permits behind a due number", () => {
  it("names what it was opened by and lists each permit with what remains on its charges", async () => {
    const server = finance();
    const filters = "window=overdue&currency=USD&partial=1";
    serveList(server, PERMITS, [PERMIT], filters);
    renderApp(`/reports/instalments/permits?${filters}`);

    const table = await screen.findByRole("table", { name: t("reports.duePermitsBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.duePermitsBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.dueWindow")}: فات آخر يوم له · ${t("reports.currency")}: دولار · ${t("reports.instalmentsOnly")}`,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`${t("reports.count")}: ١`);
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.permit"),
      t("reports.student"),
      t("reports.permitAmount"),
      t("reports.remainingOnCharges"),
      t("permit.expiresOn"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "4061" })).toHaveAttribute("href", "/permits/61");
    expect(within(row as HTMLElement).getByRole("rowheader")).toHaveTextContent(/^4061فردي$/);
    expect(within(row as HTMLElement).getByRole("link", { name: "أحمد علي" })).toHaveAttribute("href", "/students/7");
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      `أحمد عليIT-00007 · ${IT.name}`,
      "١٠٠ دولار",
      "٣٥٠ دولار",
      `${formatDate("2026-12-03")}فات آخر يوم له`,
    ]);
  });

  it("names the department it was opened with", async () => {
    const server = finance();
    serveList(server, PERMITS, [{ ...PERMIT, department_name: BA.name }], `department=${BA.id}`);
    renderApp(`/reports/instalments/permits?department=${BA.id}`);
    await screen.findByRole("table", { name: t("reports.duePermitsBehind") });
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(`${t("reports.department")}: ${BA.name}`);
  });

  it("says when nothing is behind it", async () => {
    const server = finance();
    serveList(server, PERMITS, [], "window=later");
    renderApp("/reports/instalments/permits?window=later");
    expect(await screen.findByText(t("reports.noDueRows"))).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

const AHEAD_ROW = {
  enrollment: 16,
  student: 9,
  system_no: "IT-00009",
  name_ar: "منى صالح",
  department_name: IT.name,
  term: SECOND,
  currency: "SDG",
  registration: "50000.00",
  tuition: "300000.00",
  paid: "350000.00",
};

describe("the students behind an advance payment", () => {
  it("names the term and currency it was opened by and lists each share paid ahead", async () => {
    const server = finance();
    serveList(server, AHEAD, [AHEAD_ROW], "term=8&currency=SDG");
    renderApp("/reports/instalments/advance?term=8&currency=SDG");

    const table = await screen.findByRole("table", { name: t("reports.advanceBehind") });
    expect(screen.getByRole("heading", { level: 1, name: t("reports.advanceBehind") })).toBeVisible();
    expect(screen.getByLabelText(t("reports.filters")).textContent).toBe(
      `${t("reports.term")}: الفصل الثاني 2026-2027 · ${t("reports.currency")}: ج.س`,
    );
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      t("reports.student"),
      t("reports.term"),
      t("reports.registrationShare"),
      t("reports.tuitionShare"),
      t("reports.paidAhead"),
    ]);
    const [row] = within(table).getAllByRole("row").slice(1) as HTMLElement[];
    expect(within(row as HTMLElement).getByRole("link", { name: "منى صالح" })).toHaveAttribute("href", "/students/9");
    expect(within(row as HTMLElement).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "الفصل الثاني 2026-2027",
      "٥٠٬٠٠٠ ج.س",
      "٣٠٠٬٠٠٠ ج.س",
      "٣٥٠٬٠٠٠ ج.س",
    ]);
  });

  it("says when nothing is behind it", async () => {
    const server = finance();
    serveList(server, AHEAD, [], "currency=USD");
    renderApp("/reports/instalments/advance?currency=USD");
    expect(await screen.findByText(t("reports.noDueRows"))).toBeVisible();
    expect(screen.queryByLabelText(t("reports.filters"))).toHaveTextContent(`${t("reports.currency")}: دولار`);
  });
});
