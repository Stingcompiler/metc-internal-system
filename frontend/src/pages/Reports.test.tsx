import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { formatDate, formatDateTime } from "../design/format";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const REGISTRAR = ["students.read", "students.write", "reports.registry"];
const ACADEMIC = ["certificates.decide"];

const REPORT = "/reports/certificates/";
const KINDS = [
  { id: 1, name: "كشف درجات", needs_passport: false, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "شهادة تخرج", needs_passport: true, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
];
const DEPARTMENTS = [
  { id: 7, name: "تقانة المعلومات" },
  { id: 8, name: "إدارة الأعمال" },
];
const EXTRACTED = "2026-12-05T10:30:00Z";
const OLDEST = "2026-11-20T08:00:00Z";

type Status = { status: string; status_label: string; waits_on: string; waits_on_label: string; count: number; oldest_since: string | null };

const STATUSES: Status[] = [
  { status: "submitted", status_label: "قيد إعداد المسجل", waits_on: "registry", waits_on_label: "التسجيل", count: 2, oldest_since: "2026-12-01T08:00:00Z" },
  { status: "finance_review", status_label: "بانتظار خلو الطرف", waits_on: "finance", waits_on_label: "المالية", count: 0, oldest_since: null },
  { status: "academic_review", status_label: "بانتظار الاعتماد العلمي", waits_on: "academic", waits_on_label: "الشؤون العلمية", count: 3, oldest_since: OLDEST },
  { status: "delivered", status_label: "سُلِّمت", waits_on: "", waits_on_label: "", count: 4, oldest_since: "2026-10-01T08:00:00Z" },
];

const DECISIONS = "/reports/certificate-decisions/";
const DELEGATIONS = "/reports/discount-delegations/";
const DELEGATOR = ["certificates.decide", "discounts.delegate"];

const IN_FORCE = {
  delegation: 5,
  registrar_name: "سارة المسجلة",
  max_percent: "50.00",
  valid_from: "2026-12-01",
  valid_to: "2026-12-31",
  reference: "قرار الشؤون العلمية 12",
  granted_by_name: "عميد الشؤون العلمية",
  state: "in_force",
  revoked_at: null,
  revoke_reason: "",
  used_count: 3,
  highest_percent: "25.00",
  used: [
    { currency: "SDG", amount: "150000.00" },
    { currency: "USD", amount: "120.50" },
  ],
};
const REVOKED = {
  ...IN_FORCE,
  delegation: 4,
  registrar_name: "خالد المسجل",
  max_percent: "12.50",
  valid_from: "2026-11-01",
  state: "revoked",
  revoked_at: "2026-11-20T09:00:00Z",
  revoke_reason: "انتهى الغرض",
  used_count: 0,
  highest_percent: null,
  used: [],
};

const UPCOMING = { ...REVOKED, delegation: 6, registrar_name: "هدى المسجلة", state: "upcoming", revoked_at: null, revoke_reason: "" };
const ENDED = { ...REVOKED, delegation: 3, registrar_name: "يوسف المسجل", state: "ended", revoked_at: null, revoke_reason: "" };

function delegations(rows: unknown[] = [UPCOMING, IN_FORCE, REVOKED, ENDED], inForceOnly = false) {
  return { extracted_at: EXTRACTED, in_force_only: inForceOnly, delegations: rows };
}

function delegationsSection() {
  return screen.getByRole("region", { name: t("reports.delegations") });
}

function decisions(overrides: Record<string, unknown> = {}) {
  return {
    extracted_at: EXTRACTED,
    kind: null,
    department: null,
    since: null,
    until: null,
    counts: [
      { kind: 2, kind_name: "شهادة تخرج", department: 8, department_name: "إدارة الأعمال", eligible: 0, incomplete: 0, ineligible: 1 },
      { kind: 1, kind_name: "كشف درجات", department: 7, department_name: "تقانة المعلومات", eligible: 3, incomplete: 2, ineligible: 0 },
    ],
    returns: [
      { request: 41, number: 12, name_ar: "منى أحمد علي", kind_name: "كشف درجات", department_name: "تقانة المعلومات", reason: "ينقص كشف الفصل الثاني", at: "2026-12-03T09:00:00Z", status: "academic_review", status_label: "بانتظار الاعتماد العلمي" },
      { request: 40, number: 11, name_ar: "عمر يوسف", kind_name: "كشف درجات", department_name: "تقانة المعلومات", reason: "الاسم بالإنجليزية لا يطابق الجواز", at: "2026-12-01T09:00:00Z", status: "returned_to_registrar", status_label: "أُعيد للاستكمال" },
    ],
    returns_total: 2,
    ...overrides,
  };
}

async function decisionsTable() {
  return screen.findByRole("table", { name: t("reports.decisions") });
}

function report(kind: number | null = null, department: number | null = null, statuses = STATUSES) {
  return { extracted_at: EXTRACTED, kind, department, statuses };
}

function reports(permissions: string[]): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/college/certificate-kinds/", () => json(KINDS));
  server.on("GET", "/college/departments/", () => json(DEPARTMENTS));
  server.on("GET", REPORT, () => json(report()));
  server.on("GET", DECISIONS, () => json(decisions()));
  server.on("GET", DELEGATIONS, () => json(delegations()));
  return server;
}

function tracking() {
  return screen.getByRole("region", { name: t("reports.certificates") });
}

async function table() {
  return screen.findByRole("table", { name: t("reports.certificates") });
}

function rowOf(scope: HTMLElement, label: string | RegExp) {
  return within(scope).getByRole("rowheader", { name: label }).closest("tr") as HTMLElement;
}

describe("the certificate tracking report", () => {
  it("counts each status, says whom it waits on and since when, and opens each count", async () => {
    reports(REGISTRAR);
    renderApp("/reports");

    const shown = await table();
    expect(
      within(shown)
        .getAllByRole("rowheader")
        .map((cell) => cell.textContent),
    ).toEqual([...STATUSES.map((one) => one.status_label), t("reports.total")]);

    const waiting = rowOf(shown, "بانتظار الاعتماد العلمي");
    expect(waiting).toHaveTextContent("الشؤون العلمية");
    expect(waiting).toHaveTextContent(formatDateTime(OLDEST));
    expect(within(waiting).getByRole("link", { name: "بانتظار الاعتماد العلمي: 3" })).toHaveAttribute(
      "href",
      "/certificates?status=academic_review&order=waiting",
    );
    // Nothing waits on an office once a request is delivered: no office, no age.
    const delivered = rowOf(shown, "سُلِّمت");
    expect(delivered).not.toHaveTextContent(formatDateTime("2026-10-01T08:00:00Z"));
    // A status with none in it has nothing to open.
    expect(within(rowOf(shown, "بانتظار خلو الطرف")).queryByRole("link")).toBeNull();
    expect(rowOf(shown, t("reports.total"))).toHaveTextContent("9");

    const line = within(tracking()).getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(t("reports.allKinds"));
    expect(line).toHaveTextContent(t("reports.allDepartments"));
    expect(line).toHaveTextContent(formatDateTime(EXTRACTED));
  });

  it("asks again for one kind and one department, and carries them to the list", async () => {
    const server = reports(REGISTRAR);
    server.on("GET", `${REPORT}?kind=2`, () => json(report(2)));
    server.on("GET", `${REPORT}?kind=2&department=8`, () =>
      json(report(2, 8, STATUSES.map((one) => ({ ...one, count: one.status === "submitted" ? 1 : 0 })))),
    );
    const user = userEvent.setup();
    renderApp("/reports");
    await table();

    await user.selectOptions(within(tracking()).getByLabelText(t("certificates.kind")), "شهادة تخرج");
    await user.selectOptions(within(tracking()).getByLabelText(t("reports.department")), "إدارة الأعمال");

    const link = await screen.findByRole("link", { name: "قيد إعداد المسجل: 1" });
    expect(link).toHaveAttribute("href", "/certificates?status=submitted&kind=2&department=8&order=waiting");
    expect(rowOf(await table(), t("reports.total"))).toHaveTextContent("1");
    const line = within(tracking()).getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent("شهادة تخرج");
    expect(line).toHaveTextContent("إدارة الأعمال");
    expect(server.callsTo("GET", `${REPORT}?kind=2&department=8`)).toHaveLength(1);
  });

  it("gives academic affairs the way to what awaits its decision, and no one else", async () => {
    reports(ACADEMIC);
    const { unmount } = renderApp("/reports");
    expect(await screen.findByRole("link", { name: t("reports.awaitingMyDecision") })).toHaveAttribute(
      "href",
      "/certificates?status=academic_review&order=waiting",
    );
    unmount();

    reports(REGISTRAR);
    renderApp("/reports");
    await table();
    expect(screen.queryByRole("link", { name: t("reports.awaitingMyDecision") })).toBeNull();
  });

  it("prints the page as it stands", async () => {
    reports(REGISTRAR);
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    const user = userEvent.setup();
    renderApp("/reports");
    await table();

    await user.click(screen.getByRole("button", { name: t("reports.print") }));
    expect(print).toHaveBeenCalledOnce();
    // The choices stay on screen; the printed line says what they were.
    expect(within(tracking()).getByLabelText(t("certificates.kind")).closest("[data-print='hide']")).not.toBeNull();
    print.mockRestore();
  });

  it("lists its reports at the top, each line going to its report", async () => {
    reports([...REGISTRAR, "payments.collect", "treasury.read", "reports.budget"]);
    renderApp("/reports");
    await table();

    const index = screen.getByRole("navigation", { name: t("reports.index") });
    const headings = screen
      .getAllByRole("heading", { level: 2 })
      .filter((heading) => heading.id.startsWith("report-"));
    const links = within(index).getAllByRole("link");
    // The page is many screens long (review F-070): no report is reached by scrolling alone.
    expect(headings.length).toBeGreaterThan(10);
    expect(links.map((link) => [link.getAttribute("href"), link.textContent])).toEqual(
      headings.map((heading) => [`#${heading.id}`, heading.textContent]),
    );
    expect(index.closest("[data-print='hide']")).not.toBeNull();
  });

  it("says why when the report cannot be read", async () => {
    const server = reports(REGISTRAR);
    server.on("GET", REPORT, () => apiError(403, "FORBIDDEN", "لا تملك قراءة هذا التقرير"));
    renderApp("/reports");
    expect(await screen.findByText("لا تملك قراءة هذا التقرير")).toBeInTheDocument();
  });

  it("gives finance its own reports and certificate tracking, not the registry's (F-080)", async () => {
    const server = reports(["students.read", "payments.collect", "treasury.read", "reports.budget"]);
    renderApp("/reports");
    await table();

    const index = screen.getByRole("navigation", { name: t("reports.index") });
    const titles = within(index)
      .getAllByRole("link")
      .map((link) => link.textContent);
    expect(titles).toContain(t("reports.certificates"));
    expect(titles).toContain(t("reports.arrears"));
    for (const registry of [
      "reports.students",
      "reports.moves",
      "reports.statusChanges",
      "reports.awaiting",
      "reports.permits",
      "reports.pendingDocuments",
      "reports.graduates",
      "reports.decisions",
    ] as const) {
      expect(titles).not.toContain(t(registry));
    }
    // Not asked for either: the page reads only what it shows.
    expect(server.callsTo("GET", DECISIONS)).toHaveLength(0);
  });

  it("is not in the way of those with no certificate work", async () => {
    reports(["treasury.read"]);
    renderApp("/reports");
    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    expect(within(nav).queryByRole("link", { name: t("nav.reports") })).toBeNull();
    expect(screen.queryByRole("heading", { level: 1, name: t("reports.title") })).toBeNull();
  });
});

describe("academic affairs' decisions", () => {
  it("counts each decision by kind and department, each count opening its requests", async () => {
    reports(ACADEMIC);
    renderApp("/reports");

    const shown = await decisionsTable();
    const it = rowOf(shown, "كشف درجات");
    expect(it).toHaveTextContent("تقانة المعلومات");
    expect(
      within(it).getByRole("link", { name: `كشف درجات · تقانة المعلومات · ${t("certificates.outcome.incomplete")}: 2` }),
    ).toHaveAttribute("href", "/certificates?decision=incomplete&kind=1&department=7");
    // Nothing decided that way, nothing to open.
    expect(within(it).queryByRole("link", { name: new RegExp(t("certificates.outcome.ineligible")) })).toBeNull();
    const total = rowOf(shown, t("reports.total"));
    expect(within(total).getByRole("link", { name: `${t("reports.total")} · ${t("certificates.outcome.eligible")}: 3` })).toHaveAttribute(
      "href",
      "/certificates?decision=eligible",
    );
    expect(within(total).getByRole("link", { name: `${t("reports.total")} · ${t("certificates.outcome.ineligible")}: 1` })).toBeInTheDocument();

    const returns = screen.getByRole("list", { name: t("reports.returns") });
    const [first, second] = within(returns).getAllByRole("listitem") as [HTMLElement, HTMLElement];
    expect(first).toHaveTextContent("ينقص كشف الفصل الثاني");
    expect(first).toHaveTextContent(formatDateTime("2026-12-03T09:00:00Z"));
    expect(first).toHaveTextContent("بانتظار الاعتماد العلمي");
    expect(within(first).getByRole("link")).toHaveAttribute("href", "/certificates/41");
    expect(second).toHaveTextContent("الاسم بالإنجليزية لا يطابق الجواز");
    expect(screen.queryByText(t("reports.returnsShown"), { exact: false })).toBeNull();

    const lines = screen.getAllByLabelText(t("reports.filters"));
    expect(lines[1]).toHaveTextContent(`${t("reports.days")}: ${t("reports.allDays")}`);
  });

  it("asks again for the chosen days and carries them to the list", async () => {
    const server = reports(ACADEMIC);
    server.on("GET", `${DECISIONS}?kind=1&from=2026-12-01&to=2026-12-04`, () =>
      json(decisions({ kind: 1, since: "2026-12-01", until: "2026-12-04" })),
    );
    server.on("GET", `${DECISIONS}?kind=1`, () => json(decisions({ kind: 1 })));
    server.on("GET", `${DECISIONS}?kind=1&from=2026-12-01`, () => json(decisions({ kind: 1 })));
    const user = userEvent.setup();
    renderApp("/reports");
    await decisionsTable();
    const section = screen.getByRole("region", { name: t("reports.decisions") });

    await user.selectOptions(within(section).getByLabelText(t("certificates.kind")), "كشف درجات");
    await user.type(within(section).getByLabelText(t("reports.from")), "2026-12-01");
    await user.type(within(section).getByLabelText(t("reports.to")), "2026-12-04");

    await waitFor(() =>
      expect(server.callsTo("GET", `${DECISIONS}?kind=1&from=2026-12-01&to=2026-12-04`)).toHaveLength(1),
    );
    const total = rowOf(await decisionsTable(), t("reports.total"));
    expect(
      within(total).getByRole("link", { name: `${t("reports.total")} · ${t("certificates.outcome.incomplete")}: 2` }),
    ).toHaveAttribute(
      "href",
      "/certificates?decision=incomplete&kind=1&decided_from=2026-12-01&decided_to=2026-12-04",
    );
    const line = within(section).getByLabelText(t("reports.filters"));
    expect(line).toHaveTextContent(formatDate("2026-12-01"));
    expect(line).toHaveTextContent(formatDate("2026-12-04"));
  });

  it("says how many returns there were when only the latest are listed", async () => {
    const server = reports(ACADEMIC);
    server.on("GET", DECISIONS, () => json(decisions({ returns_total: 250 })));
    renderApp("/reports");
    await decisionsTable();

    expect(
      screen.getByText(`${t("reports.returnsShown")} 2 ${t("reports.returnsOf")} 250`),
    ).toBeInTheDocument();
  });

  it("says so when nothing was decided", async () => {
    const server = reports(ACADEMIC);
    server.on("GET", DECISIONS, () => json(decisions({ counts: [], returns: [], returns_total: 0 })));
    renderApp("/reports");

    expect(await screen.findByText(t("reports.noDecisions"))).toBeInTheDocument();
    expect(screen.getByText(t("reports.noReturns"))).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: t("reports.decisions") })).toBeNull();
  });
});

describe("the list a report opens", () => {
  const REQUEST = {
    id: 4,
    number: 17,
    system_no: "2024-0001",
    name_ar: "منى أحمد علي",
    kind_name: "كشف درجات",
    status: "academic_review",
    status_label: "بانتظار الاعتماد العلمي",
    waits_on: "academic",
    waits_on_label: "الشؤون العلمية",
    waiting_since: OLDEST,
    created_at: "2026-11-01T08:00:00Z",
  };

  it("keeps the report's filters, the longest waiting first, and lets them go", async () => {
    const server = reports(ACADEMIC);
    serveList(server, "/certificates/requests/", [REQUEST], "status=academic_review&kind=1&order=waiting");
    serveList(server, "/certificates/requests/", [REQUEST]);
    const user = userEvent.setup();
    renderApp("/certificates?status=academic_review&kind=1&order=waiting");

    const list = await screen.findByRole("list", { name: t("certificates.list") });
    expect(list).toHaveTextContent(`${t("certificates.since")} ${formatDateTime(OLDEST)}`);
    expect(screen.getByText(t("certificates.fromReportWaiting"), { exact: false })).toBeInTheDocument();
    expect(screen.getByLabelText(t("certificates.shown"))).toHaveValue("academic_review");

    await user.click(screen.getByRole("link", { name: t("certificates.showAll") }));
    await waitFor(() =>
      expect(server.callsTo("GET", listPath("/certificates/requests/"))).toHaveLength(1),
    );
    expect(screen.queryByText(t("certificates.fromReportWaiting"), { exact: false })).toBeNull();
    expect(screen.getByLabelText(t("certificates.shown"))).toHaveValue("all");
  });

  it("names the decision and its days when opened from the decisions report", async () => {
    const server = reports(ACADEMIC);
    serveList(
      server,
      "/certificates/requests/",
      [REQUEST],
      "kind=1&department=7&decision=incomplete&decided_from=2026-12-01",
    );
    renderApp("/certificates?decision=incomplete&kind=1&department=7&decided_from=2026-12-01");

    await screen.findByRole("list", { name: t("certificates.list") });
    expect(
      screen.getByText(
        `${t("certificates.fromDecision")} «${t("certificates.outcome.incomplete")}» (${formatDate("2026-12-01")} – …).`,
        { exact: false },
      ),
    ).toBeInTheDocument();
  });

  it("keeps the other filters when the status is changed by hand", async () => {
    const server = reports(ACADEMIC);
    serveList(server, "/certificates/requests/", [REQUEST], "status=academic_review&kind=1&order=waiting");
    serveList(server, "/certificates/requests/", [], "status=eligible&kind=1&order=waiting");
    const user = userEvent.setup();
    renderApp("/certificates?status=academic_review&kind=1&order=waiting");
    await screen.findByRole("list", { name: t("certificates.list") });

    await user.selectOptions(screen.getByLabelText(t("certificates.shown")), "eligible");
    expect(await screen.findByText(t("certificates.none"))).toBeInTheDocument();
    expect(
      server.callsTo("GET", listPath("/certificates/requests/", "status=eligible&kind=1&order=waiting")),
    ).toHaveLength(1);
  });
});

describe("discount delegations", () => {
  it("shows each delegation with its ceiling, days and use, each count opening its discounts", async () => {
    reports(DELEGATOR);
    renderApp("/reports");

    const shown = await screen.findByRole("table", { name: t("reports.delegations") });
    const current = rowOf(shown, "سارة المسجلة");
    expect(current).toHaveTextContent("50%");
    expect(current).toHaveTextContent(`${formatDate("2026-12-01")} – ${formatDate("2026-12-31")}`);
    expect(current).toHaveTextContent("قرار الشؤون العلمية 12");
    expect(current).toHaveTextContent(`${t("reports.grantedBy")}: عميد الشؤون العلمية`);
    expect(current).toHaveTextContent(t("delegation.in_force"));
    expect(current).toHaveTextContent("150,000");
    expect(current).toHaveTextContent("120.50");
    expect(current).toHaveTextContent("25%");
    expect(
      within(current).getByRole("link", { name: `سارة المسجلة · ${t("reports.discountCount")}: 3` }),
    ).toHaveAttribute("href", "/reports/delegations/5");

    const withdrawn = rowOf(shown, "خالد المسجل");
    expect(withdrawn).toHaveTextContent("12.5%");
    expect(withdrawn).toHaveTextContent(t("delegation.revoked"));
    expect(withdrawn).toHaveTextContent(`${t("reports.revoked")} ${formatDate("2026-11-20T09:00:00Z")}: انتهى الغرض`);
    // Nothing reduced under it, nothing to open.
    expect(within(withdrawn).queryByRole("link")).toBeNull();
    expect(rowOf(shown, "هدى المسجلة")).toHaveTextContent(t("delegation.upcoming"));
    expect(rowOf(shown, "يوسف المسجل")).toHaveTextContent(t("delegation.ended"));
    expect(rowOf(shown, "يوسف المسجل")).not.toHaveTextContent(t("reports.revoked"));

    expect(within(delegationsSection()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      t("reports.allDelegations"),
    );
  });

  it("lets the keyboard reach a table wider than the screen, even with nothing in it to open", async () => {
    reports(DELEGATOR);
    renderApp("/reports");

    const shown = await screen.findByRole("table", { name: t("reports.delegations") });
    // A box that scrolls is a stop for the keyboard, named for its table.
    const box = shown.parentElement as HTMLElement;
    expect(box).toHaveClass("overflow-x-auto");
    expect(box).toHaveAttribute("tabindex", "0");
    expect(box).toHaveAccessibleName(t("reports.delegations"));
  });

  it("asks again for those in force today only", async () => {
    const server = reports(DELEGATOR);
    server.on("GET", `${DELEGATIONS}?in_force=true`, () => json(delegations([IN_FORCE], true)));
    const user = userEvent.setup();
    renderApp("/reports");
    await screen.findByRole("table", { name: t("reports.delegations") });

    await user.click(within(delegationsSection()).getByLabelText(t("reports.inForceOnly")));

    await waitFor(() => expect(server.callsTo("GET", `${DELEGATIONS}?in_force=true`)).toHaveLength(1));
    await waitFor(() =>
      expect(within(delegationsSection()).queryByRole("rowheader", { name: "خالد المسجل" })).toBeNull(),
    );
    expect(within(delegationsSection()).getByLabelText(t("reports.filters"))).toHaveTextContent(
      t("reports.inForceOnly"),
    );
    // The choice is not printed; the line says what it was.
    expect(
      within(delegationsSection()).getByLabelText(t("reports.inForceOnly")).closest("[data-print='hide']"),
    ).not.toBeNull();
  });

  it("is shown to whoever delegates and to registrars, and to no one else", async () => {
    const academicOnly = reports(ACADEMIC);
    const first = renderApp("/reports");
    await decisionsTable();
    expect(screen.queryByRole("region", { name: t("reports.delegations") })).toBeNull();
    expect(academicOnly.callsTo("GET", DELEGATIONS)).toHaveLength(0);
    first.unmount();

    const finance = reports(["students.read"]);
    const second = renderApp("/reports");
    await table();
    expect(screen.queryByRole("region", { name: t("reports.delegations") })).toBeNull();
    expect(finance.callsTo("GET", DELEGATIONS)).toHaveLength(0);
    second.unmount();

    reports(REGISTRAR);
    renderApp("/reports");
    expect(await screen.findByRole("table", { name: t("reports.delegations") })).toBeInTheDocument();
  });

  it("says so when there is no delegation", async () => {
    const server = reports(REGISTRAR);
    server.on("GET", DELEGATIONS, () => json(delegations([])));
    renderApp("/reports");

    expect(await screen.findByText(t("reports.noDelegations"))).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: t("reports.delegations") })).toBeNull();
  });
});

describe("the discounts under one delegation", () => {
  const DISCOUNTS = "/reports/discount-delegations/5/discounts/";
  const ROWS = [
    {
      discount: 31,
      student: 77,
      system_no: "IT-2026-0012",
      student_name: "منى أحمد علي",
      term: "2026/2027 · الفصل الأول",
      percent: "25.00",
      amount: "150000.00",
      currency: "SDG",
      reason: "ظروف أسرية موثقة",
      decided_by_name: "سارة المسجلة",
      decided_at: "2026-12-03T09:00:00Z",
    },
  ];

  function discounts(permissions: string[]): FakeServer {
    const server = reports(permissions);
    server.on("GET", DISCOUNTS, () => json(ROWS));
    return server;
  }

  it("lists each discount with its student, term, percent, amount and reason", async () => {
    discounts(REGISTRAR);
    renderApp("/reports/delegations/5");

    const shown = await screen.findByRole("table", { name: t("reports.delegationDiscounts") });
    const row = rowOf(shown, /منى أحمد علي/);
    expect(row).toHaveTextContent("IT-2026-0012");
    expect(row).toHaveTextContent("2026/2027 · الفصل الأول");
    expect(row).toHaveTextContent("25%");
    expect(row).toHaveTextContent("150,000");
    expect(row).toHaveTextContent("ظروف أسرية موثقة");
    expect(row).toHaveTextContent(formatDateTime("2026-12-03T09:00:00Z"));
    expect(within(row).getByRole("link", { name: "منى أحمد علي" })).toHaveAttribute("href", "/students/77");

    expect(
      await screen.findByRole("heading", { level: 1, name: `${t("reports.delegationDiscounts")} · سارة المسجلة` }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(t("reports.filters"))).toHaveTextContent("قرار الشؤون العلمية 12");
    expect(screen.getByRole("link", { name: t("reports.backToReports") })).toHaveAttribute("href", "/reports");
  });

  it("names the student without a link for those who do not read student files", async () => {
    discounts(DELEGATOR);
    renderApp("/reports/delegations/5");

    const row = rowOf(await screen.findByRole("table", { name: t("reports.delegationDiscounts") }), /منى أحمد علي/);
    expect(within(row).queryByRole("link")).toBeNull();
  });

  it("says when nothing was reduced, and why when the delegation cannot be read", async () => {
    const server = discounts(REGISTRAR);
    server.on("GET", DISCOUNTS, () => json([]));
    const first = renderApp("/reports/delegations/5");
    expect(await screen.findByText(t("reports.noDiscounts"))).toBeInTheDocument();
    first.unmount();

    const other = discounts(REGISTRAR);
    other.on("GET", DISCOUNTS, () => apiError(404, "NOT_FOUND", "التفويض غير موجود"));
    renderApp("/reports/delegations/5");
    expect(await screen.findByText("التفويض غير موجود")).toBeInTheDocument();
  });
});
