import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { t } from "../i18n";
import { ADMISSION_DRAFT, readDraft } from "../api/drafts";
import { ADMIN, listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import {
  BA,
  BRIEF,
  CLOSED,
  COHORT,
  ENROLLMENT,
  FOREIGN,
  IT,
  NOTHING_OWED,
  PROGRAM,
  RETIRED,
  STATEMENT,
  STUDENT,
  SUDANESE,
  TARIFFS,
  TUITION,
  YEAR,
  charge,
  TERM_1,
  TERM_2,
} from "../test/students";

/** A device slow to finish forgetting a draft: what follows the removal waits for this. */
const device = vi.hoisted(() => ({ afterDrop: null as Promise<void> | null }));
vi.mock("../api/drafts", async (original) => {
  const real = await original<Record<string, unknown>>();
  const drop = real.dropDraft as (scope: string) => Promise<void>;
  return {
    ...real,
    dropDraft: async (scope: string) => {
      await drop(scope);
      await device.afterDrop;
    },
  };
});

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];
function query(filters: Record<string, string>): string {
  return new URLSearchParams(filters).toString();
}

/** A fact as the file shows it: the value that sits under this name. */
function fact(area: HTMLElement, label: string): HTMLElement {
  const value = within(area).getByText(label).nextElementSibling;
  expect(value).not.toBeNull();
  return value as HTMLElement;
}

describe("who reaches the student files", () => {
  it("offers them in the navigation to whoever may read them", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    renderApp("/students");

    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    await waitFor(() =>
      expect(within(nav).getByRole("link", { name: t("nav.students") })).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );
  });

  it.each(["/students", "/students/new", "/students/3"])(
    "sends anyone else home from %s",
    async (route) => {
      serverFor(["accounts.browse"]);
      renderApp(route);

      expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: t("nav.students") })).not.toBeInTheDocument();
    },
  );

  it("keeps admission for those who may write: a reader is neither offered nor let in", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    const { unmount } = renderApp("/students");

    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("students.new") })).not.toBeInTheDocument();
    unmount();

    renderApp("/students/new");
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });

  it("keeps the special cases for the registry: finance is neither offered them nor let in", async () => {
    // F-081: the page sends its reader to the file to act, and finance has nothing to do there.
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    const { unmount } = renderApp("/students");

    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.special") })).not.toBeInTheDocument();
    unmount();

    renderApp("/special-cases");
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });

  it("offers admission to a registrar", async () => {
    const server = serverFor(REGISTRAR);
    serveList(server, "/students/", []);
    renderApp("/students");

    expect(await screen.findByRole("link", { name: t("students.new") })).toHaveAttribute(
      "href",
      "/students/new",
    );
  });
});

describe("students list", () => {
  it("says where each student stands: level, registration, state and what is owed", async () => {
    const server = serverFor(FINANCE);
    const studying = {
      ...BRIEF,
      enrollments: [
        {
          ...BRIEF.enrollments[0],
          current: {
            id: 70,
            year_name: "2026-2027",
            term_half: 1,
            level_no: 2,
            semester_no: 3,
            payment_status: "registered",
          },
        },
      ],
    };
    const fresh = {
      ...BRIEF,
      id: 4,
      system_no: "IT-00002",
      name_ar: "خالد عمر",
      enrollments: [{ ...BRIEF.enrollments[0], id: 10, currency: "USD" }],
    };
    serveList(server, "/students/", [studying, fresh]);
    server.on("GET", "/fees/owed/?enrollment=9&enrollment=10", () =>
      json([
        { enrollment: 9, currency: "SDG", owed: "250000.00" },
        { enrollment: 10, currency: "USD", owed: "0.00" },
      ]),
    );
    renderApp("/students");

    const list = await screen.findByRole("list", { name: t("students.list") });
    const [first, second] = await within(list).findAllByRole("listitem");
    expect(first).toHaveTextContent(`${t("students.level")} 2 · ${t("students.semester")} 3`);
    expect(within(first!).getByText(t("payment.registered"))).toBeInTheDocument();
    expect(within(first!).getByText(t("enrollment.active"))).toBeInTheDocument();
    await waitFor(() => expect(first).toHaveTextContent(`${t("students.owed")}: 250,000 `));
    expect(second).toHaveTextContent(t("students.notRegistered"));
    expect(second).toHaveTextContent(`${t("students.owed")}: 0 `);
    expect(screen.queryByText(t("students.owedUnknown"))).not.toBeInTheDocument();
  });

  it("gathers the frozen, the withdrawn and the other special cases on a page of their own", async () => {
    const server = serverFor(REGISTRAR);
    const frozen = {
      ...BRIEF,
      id: 4,
      system_no: "IT-00002",
      name_ar: "خالد عمر",
      enrollments: [{ ...BRIEF.enrollments[0], id: 10, admin_status: "frozen" }],
    };
    serveList(server, "/students/", [BRIEF, frozen]);
    serveList(server, "/students/", [frozen], "status=frozen");
    server.on("GET", "/fees/owed/?enrollment=10", () => json([]));
    serveList(server, "/students/", [], "status=withdrawn");
    renderApp("/special-cases");

    // The frozen come first; the ordinary student is nowhere on this page.
    expect(await screen.findByRole("heading", { name: t("special.title") })).toBeInTheDocument();
    expect(await screen.findByText("خالد عمر")).toBeInTheDocument();
    expect(screen.queryByText("منى أحمد علي")).not.toBeInTheDocument();
    const cases = screen.getByRole("group", { name: t("special.which") });
    expect(within(cases).getByRole("button", { name: t("enrollment.frozen") })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(cases).queryByRole("button", { name: t("enrollment.active") })).toBeNull();

    await userEvent.click(within(cases).getByRole("button", { name: t("enrollment.withdrawn") }));

    expect(await screen.findByText(t("special.none"))).toBeInTheDocument();
    expect(screen.queryByText("خالد عمر")).not.toBeInTheDocument();
  });

  it("still lists the students when what they owe cannot be read", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    server.on("GET", "/fees/owed/?enrollment=9", () => apiError(500, "SERVER", "تعذّر"));
    renderApp("/students");

    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(await screen.findByText(t("students.owedUnknown"))).toBeInTheDocument();
  });

  it("lists each file with its number, program, cohort and what stands out about it", async () => {
    const server = serverFor(FINANCE);
    const late = {
      ...BRIEF,
      id: 4,
      system_no: "IT-00002",
      name_ar: "خالد عمر",
      enrollments: [{ ...BRIEF.enrollments[0], id: 10, docs_status: "pending", admin_status: "frozen" }],
    };
    serveList(server, "/students/", [BRIEF, late]);
    renderApp("/students");

    const list = await screen.findByRole("list", { name: t("students.list") });
    const [first, second] = await within(list).findAllByRole("listitem");
    expect(within(first!).getByRole("link")).toHaveAttribute("href", "/students/3");
    expect(first).toHaveTextContent("منى أحمد علي");
    expect(first).toHaveTextContent("IT-00001");
    expect(first).toHaveTextContent("علوم الحاسوب · 2026-2027");
    // A complete, active enrollment carries no badge.
    expect(within(first!).queryByText(t("admission.docsPending"))).not.toBeInTheDocument();
    expect(within(first!).queryByText(t("student.incomplete"))).not.toBeInTheDocument();
    expect(within(first!).queryByText(t("enrollment.frozen"))).not.toBeInTheDocument();

    expect(within(second!).getByText(t("admission.docsPending"))).toHaveAttribute(
      "data-tone",
      "warning",
    );
    expect(within(second!).getByText(t("enrollment.frozen"))).toHaveAttribute("data-tone", "neutral");
    expect(screen.getByText(`${t("students.count")}: 2`)).toBeInTheDocument();
  });

  it("is a table on a wide screen: a row an enrollment, the student once, what is owed at the end", async () => {
    const wide = vi.fn(() => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    vi.stubGlobal("matchMedia", wide);
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    const server = serverFor(FINANCE);
    const two = {
      ...BRIEF,
      id: 4,
      system_no: "IT-00002",
      name_ar: "خالد عمر",
      enrollments: [
        {
          ...BRIEF.enrollments[0]!,
          id: 10,
          current: { id: 1, year_name: "2026-2027", term_half: 1, level_no: 2, semester_no: 3, payment_status: "registered" },
        },
        { ...BRIEF.enrollments[0]!, id: 11, program_name: "هندسة البرمجيات", admin_status: "frozen" },
      ],
    };
    serveList(server, "/students/", [BRIEF, two]);
    server.on("GET", "/fees/owed/?enrollment=9&enrollment=10&enrollment=11", () =>
      json([
        { enrollment: 9, currency: "SDG", owed: "0.00" },
        { enrollment: 10, currency: "SDG", owed: "250000.00" },
        { enrollment: 11, currency: "USD", owed: "700.00" },
      ]),
    );
    renderApp("/students");

    const table = await screen.findByRole("table", { name: t("students.list") });
    expect(screen.queryByRole("list", { name: t("students.list") })).not.toBeInTheDocument();
    const rows = within(table).getAllByRole("row");
    // The header, one row for the first student, two for the second.
    expect(rows).toHaveLength(4);
    expect(within(rows[2]!).getByRole("link", { name: "خالد عمر" })).toHaveAttribute("href", "/students/4");
    expect(within(rows[2]!).getByRole("rowheader", { name: "خالد عمر" })).toHaveAttribute("rowspan", "2");
    expect(rows[2]).toHaveTextContent("2 · 3 (2026-2027)");
    expect(within(rows[2]!).getByText(t("payment.registered"))).toBeInTheDocument();
    await waitFor(() => expect(rows[2]).toHaveTextContent("250,000"));
    // The second enrollment of the same student: no number, no name, its own standing and sum.
    expect(rows[3]).not.toHaveTextContent("IT-00002");
    expect(rows[3]).toHaveTextContent("هندسة البرمجيات");
    expect(within(rows[3]!).getByText(t("enrollment.frozen"))).toBeInTheDocument();
    expect(rows[3]).toHaveTextContent(t("students.col.notYet"));
    expect(rows[3]).toHaveTextContent("700");
  });

  it("marks a file opened from a list beside its name, in the list and in the table", async () => {
    const listed = { ...BRIEF, id: 4, system_no: "IT-00002", name_ar: "خالد عمر", name_en: "", incomplete: true };
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF, listed]);
    const first = renderApp("/students");

    const list = await screen.findByRole("list", { name: t("students.list") });
    const items = await within(list).findAllByRole("listitem");
    expect(within(items[0]!).queryByText(t("student.incomplete"))).not.toBeInTheDocument();
    expect(within(items[1]!).getByText(t("student.incomplete"))).toHaveAttribute(
      "data-tone",
      "warning",
    );
    first.unmount();

    vi.stubGlobal(
      "matchMedia",
      vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    renderApp("/students");

    const table = await screen.findByRole("table", { name: t("students.list") });
    const rows = within(table).getAllByRole("row");
    expect(within(rows[1]!).queryByText(t("student.incomplete"))).not.toBeInTheDocument();
    expect(within(rows[2]!).getByText(t("student.incomplete"))).toBeInTheDocument();
    expect(within(rows[2]!).getByRole("link", { name: "خالد عمر" })).toHaveAttribute(
      "href",
      "/students/4",
    );
  });

  it("shows a financial suspension as a danger", async () => {
    const server = serverFor(FINANCE);
    const suspended = {
      ...BRIEF,
      enrollments: [{ ...BRIEF.enrollments[0], admin_status: "financially_suspended" }],
    };
    serveList(server, "/students/", [suspended]);
    renderApp("/students");

    expect(await screen.findByText(t("enrollment.financially_suspended"))).toHaveAttribute(
      "data-tone",
      "danger",
    );
  });

  it("searches on the server when asked, not on every key", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    serveList(server, "/students/", [], query({ q: "خالد" }));
    const user = userEvent.setup();
    renderApp("/students");

    await screen.findByText("منى أحمد علي");
    await user.type(screen.getByRole("searchbox", { name: t("students.search") }), "  خالد ");
    expect(server.calls.filter((call) => call.path.includes("q="))).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: t("common.search") }));

    expect(await screen.findByText(t("students.noMatch"))).toBeInTheDocument();
    expect(screen.queryByText("منى أحمد علي")).not.toBeInTheDocument();
    expect(server.callsTo("GET", listPath("/students/", query({ q: "خالد" })))).toHaveLength(1);
  });

  it("tells an empty directory from a search that found nothing", async () => {
    const server = serverFor(REGISTRAR);
    serveList(server, "/students/", []);
    renderApp("/students");

    expect(await screen.findByText(t("students.none"))).toBeInTheDocument();
    expect(screen.queryByText(t("students.noMatch"))).not.toBeInTheDocument();
  });

  it("narrows by department only for someone who sees more than one", async () => {
    const server = serverFor(FINANCE);
    server.on("GET", "/college/departments/", () => json([IT, BA]));
    serveList(server, "/students/", [BRIEF]);
    serveList(server, "/students/", [], query({ department: "2" }));
    const user = userEvent.setup();
    renderApp("/students");

    // On a phone the filters open from a button, in a sheet.
    await user.click(await screen.findByRole("button", { name: t("filters.title") }));
    await user.selectOptions(await screen.findByLabelText(t("programs.department")), BA.name);

    expect(await screen.findByText(t("students.noMatch"))).toBeInTheDocument();
    // The button says how many filters are set, and clearing them brings the list back.
    await user.click(screen.getByRole("button", { name: /^عرض الطلاب/ }));
    expect(screen.getByRole("button", { name: new RegExp(`^${t("filters.title")}`) })).toHaveTextContent(
      `${t("filters.title")}1`,
    );
    // One way to clear outside the sheet, beside the count: not a second beside the button.
    await user.click(screen.getByRole("button", { name: t("filters.clear") }));
    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
  });

  it("narrows on a tablet by program, cohort and registration, each at once, in a box under the search", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn((asked: string) => ({
        // A tablet: the box of filters, not yet the table.
        matches: asked.includes("640px"),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      })),
    );
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    const server = serverFor(FINANCE);
    server.on("GET", "/college/departments/", () => json([IT, BA]));
    server.on("GET", "/college/years/", () => json([YEAR]));
    serveList(server, "/college/programs/", [PROGRAM]);
    serveList(server, "/students/", [BRIEF]);
    serveList(server, "/students/", [BRIEF], query({ program: "7" }));
    serveList(server, "/students/", [BRIEF], query({ program: "7", year: "5" }));
    serveList(server, "/students/", [], query({ program: "7", year: "5", registration: "unregistered" }));
    const user = userEvent.setup();
    renderApp("/students");

    const box = await screen.findByRole("region", { name: t("filters.title") });
    expect(screen.queryByRole("button", { name: t("filters.title") })).not.toBeInTheDocument();
    await user.selectOptions(await within(box).findByLabelText(t("enrollment.program")), "علوم الحاسوب");
    await user.selectOptions(within(box).getByLabelText(t("students.col.year")), "2026-2027");
    const registration = within(box).getByRole("group", { name: t("students.col.registration") });
    await user.click(within(registration).getByRole("button", { name: t("filters.unregistered") }));

    expect(await screen.findByText(t("students.noMatch"))).toBeInTheDocument();
    expect(within(registration).getByRole("button", { name: t("filters.unregistered") })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    // Clearing lets every filter go at once.
    await user.click(screen.getByRole("button", { name: t("filters.clear") }));
    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(within(box).getByLabelText(t("enrollment.program"))).toHaveValue("");
  });

  it("narrows by the year and semester studied, and hands both to the print", async () => {
    const server = serverFor(FINANCE);
    server.on("GET", "/college/years/", () => json([YEAR]));
    serveList(server, "/students/", []);
    serveList(server, "/students/", [], query({ study_year: "5" }));
    serveList(server, "/students/", [BRIEF], query({ study_year: "5", semester: "3" }));
    const user = userEvent.setup();
    renderApp("/students");

    await user.click(await screen.findByRole("button", { name: t("filters.title") }));
    const studyYear = await screen.findByRole("combobox", { name: t("filters.studyYear") });
    await within(studyYear).findByRole("option", { name: "2026-2027" });
    await user.selectOptions(studyYear, "2026-2027");
    await user.selectOptions(screen.getByRole("combobox", { name: t("students.semester") }), "3");
    await user.click(screen.getByRole("button", { name: /^عرض الطلاب/ }));

    expect(await screen.findByText("منى أحمد علي")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: new RegExp(`^${t("filters.title")}`) })).toHaveTextContent(
      `${t("filters.title")}2`,
    );
    expect(screen.getByRole("link", { name: t("students.print") })).toHaveAttribute(
      "href",
      "/students/print?study_year=5&semester=3",
    );
  });

  it("reads the list where what is owed is known, ordered by it, and sums the whole list", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    server.on("GET", "/fees/students/owed-total/", () =>
      json([
        { currency: "SDG", owed: "1380000.00" },
        { currency: "USD", owed: "700.00" },
      ]),
    );
    const owing = { ...BRIEF, id: 4, system_no: "IT-00002", name_ar: "خالد عمر" };
    serveList(server, "/fees/students/", [owing], query({ owes: "yes" }));
    serveList(server, "/fees/students/", [owing], query({ owes: "yes", order: "owed" }));
    server.on("GET", `/fees/students/owed-total/?${query({ owes: "yes" })}`, () =>
      json([{ currency: "SDG", owed: "480000.00" }]),
    );
    const user = userEvent.setup();
    renderApp("/students");

    // The whole list's sum, every currency, under the rows.
    expect(await screen.findByText(`${t("filters.total")}:`)).toBeInTheDocument();
    expect(screen.getByText(/1,380,000/)).toBeInTheDocument();
    expect(screen.getByText(/700/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: t("filters.title") }));
    const owed = await screen.findByRole("group", { name: t("filters.owed") });
    await user.click(within(owed).getByRole("button", { name: t("filters.owes") }));
    const order = screen.getByRole("group", { name: t("filters.order") });
    await user.click(within(order).getByRole("button", { name: t("filters.byOwed") }));
    await user.click(screen.getByRole("button", { name: /^عرض الطلاب/ }));

    expect(await screen.findByText("خالد عمر")).toBeInTheDocument();
    expect(screen.queryByText("منى أحمد علي")).not.toBeInTheDocument();
    // The order narrows nothing, so one filter is counted; the sum follows the filter, not the order.
    expect(screen.getByRole("button", { name: new RegExp(`^${t("filters.title")}`) })).toHaveTextContent(
      `${t("filters.title")}1`,
    );
    expect(await screen.findByText(/480,000/)).toBeInTheDocument();
  });

  it("downloads the whole list as it is narrowed now, as one Excel file", async () => {
    const saved: string[] = [];
    const made = vi.fn(() => "blob:students");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() }));
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        saved.push(this.download);
      });
    onTestFinished(() => click.mockRestore());
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    serveList(server, "/students/", [BRIEF], query({ status: "frozen" }));
    server.on("GET", "/fees/students/owed-total/", () => json([]));
    server.on("GET", `/fees/students/owed-total/?${query({ status: "frozen" })}`, () => json([]));
    server.on(
      "GET",
      `/fees/students/export/?${query({ status: "frozen" })}`,
      () =>
        new Response(new Blob(["xlsx"]), {
          status: 200,
          headers: { "Content-Disposition": 'attachment; filename="metc-students-20261215-2330.xlsx"' },
        }),
    );
    const user = userEvent.setup();
    renderApp("/students");

    await user.click(await screen.findByRole("button", { name: t("filters.title") }));
    await user.selectOptions(
      await screen.findByRole("combobox", { name: t("students.col.standing") }),
      "frozen",
    );
    await user.click(screen.getByRole("button", { name: /^عرض الطلاب/ }));
    await waitFor(() =>
      expect(server.callsTo("GET", listPath("/students/", query({ status: "frozen" })))).toHaveLength(1),
    );

    await user.click(await screen.findByRole("button", { name: t("students.excel") }));

    // The file follows the filters chosen, and is saved under the name the server gave it: its
    // own day and hour, not the day the browser counts by Greenwich.
    await waitFor(() =>
      expect(server.callsTo("GET", `/fees/students/export/?${query({ status: "frozen" })}`)).toHaveLength(1),
    );
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toBe("metc-students-20261215-2330.xlsx");
  });

  it("says why the list could not be downloaded, and keeps the list", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    server.on("GET", "/fees/students/owed-total/", () => json([]));
    server.on("GET", "/fees/students/export/", () =>
      apiError(403, "NOT_ALLOWED", "لا تملك صلاحية هذا الإجراء."),
    );
    const user = userEvent.setup();
    renderApp("/students");

    await user.click(await screen.findByRole("button", { name: t("students.excel") }));

    expect(await screen.findByText("لا تملك صلاحية هذا الإجراء.")).toBeInTheDocument();
    expect(screen.getByText("منى أحمد علي")).toBeInTheDocument();
  });

  it("offers no download when the list is empty", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", []);
    renderApp("/students");

    expect(await screen.findByText(t("students.none"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("students.excel") })).not.toBeInTheDocument();
  });

  it("shows no department choice to a registrar of one department", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/college/departments/", () => json([IT]));
    serveList(server, "/students/", [BRIEF]);
    const user = userEvent.setup();
    renderApp("/students");

    await screen.findByText("منى أحمد علي");
    await user.click(screen.getByRole("button", { name: t("filters.title") }));
    expect(await screen.findByLabelText(t("enrollment.program"))).toBeInTheDocument();
    expect(screen.queryByLabelText(t("programs.department"))).not.toBeInTheDocument();
  });

  it("reaches the files beyond the first page", async () => {
    const server = serverFor(FINANCE);
    const many = Array.from({ length: 51 }, (_, index) => ({
      ...BRIEF,
      id: 100 + index,
      name_ar: `طالب ${index + 1}`,
    }));
    serveList(server, "/students/", many);
    const user = userEvent.setup();
    renderApp("/students");

    await screen.findByText("طالب 1");
    await user.click(screen.getByRole("button", { name: t("pager.next") }));

    expect(await screen.findByText("طالب 51")).toBeInTheDocument();
  });
});

describe("student file", () => {
  function file(student: unknown = STUDENT, statement: unknown = STATEMENT): FakeServer {
    const server = serverFor(FINANCE);
    server.on("GET", "/students/3/", () => json(student));
    server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
    server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
    serveList(server, "/permits/", [], "enrollment=9");
    return server;
  }

  it("shows who the student is and how to reach them", async () => {
    file();
    renderApp("/students/3");

    expect(
      await screen.findByRole("heading", { level: 1, name: "منى أحمد علي" }),
    ).toBeInTheDocument();
    expect(screen.getByText("IT-00001")).toBeInTheDocument();
    const identity = screen.getByRole("region", { name: t("student.identity") });
    expect(fact(identity, t("student.nameEn"))).toHaveTextContent("Mona Ahmed Ali");
    expect(fact(identity, t("student.birthDate"))).toHaveTextContent("15 مارس 2007");
    expect(fact(identity, "الرقم الوطني")).toHaveTextContent("A1234567");
    expect(fact(identity, t("student.certificateType"))).toHaveTextContent("شهادة سودانية");
    expect(fact(identity, t("student.certificateDate"))).toHaveTextContent("1 يوليو 2025");
    // What the file does not hold is said, not left blank.
    expect(fact(identity, t("student.universityNo"))).toHaveTextContent(t("student.notRecorded"));

    const contact = screen.getByRole("region", { name: t("student.contact") });
    expect(fact(contact, t("student.phone"))).toHaveTextContent("0912345678");
    expect(fact(contact, t("student.guardianName"))).toHaveTextContent("أحمد علي");
    expect(fact(contact, t("student.guardianPhone"))).toHaveTextContent("0912000000");
    expect(fact(contact, t("student.email"))).toHaveTextContent(t("student.notRecorded"));
    expect(fact(contact, t("student.guardianAddress"))).toHaveTextContent(t("student.notRecorded"));
    // The word about a fresh admission belongs to the moment after it, not to every visit.
    expect(screen.queryByText(t("student.admitted"))).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("common.back") })).toHaveAttribute("href", "/students");
  });

  it("shows finance who the student is and where to send a receipt, not their identity or guardian", async () => {
    const withheld = new Set(["birth_date", "nationality", "id_document_kind", "id_document_kind_label",
      "id_document_no", "phone", "guardian_name", "guardian_phone", "guardian_address",
      "guardian_occupation", "prior_certificate_type", "prior_certificate_date"]);
    const brief = Object.fromEntries(Object.entries(STUDENT).filter(([key]) => !withheld.has(key)));
    file({ ...brief, email: "mona@example.com", identity_shown: false });
    renderApp("/students/3");

    const identity = await screen.findByRole("region", { name: t("student.identity") });
    expect(fact(identity, t("student.nameEn"))).toHaveTextContent("Mona Ahmed Ali");
    expect(fact(identity, t("student.email"))).toHaveTextContent("mona@example.com");
    expect(identity).toHaveTextContent(t("student.identityWithheld"));
    expect(screen.queryByText(t("student.birthDate"))).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: t("student.contact") })).not.toBeInTheDocument();
    expect(screen.queryByText(t("student.guardianName"))).not.toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: `${t("enrollment.title")}: علوم الحاسوب` }),
    ).toBeInTheDocument();
  });

  it("shows what the admission fixed: program, cohort, path and tuition in its currency", async () => {
    file();
    renderApp("/students/3");

    const enrollment = await screen.findByRole("region", {
      name: `${t("enrollment.title")}: علوم الحاسوب`,
    });
    expect(fact(enrollment, t("programs.department"))).toHaveTextContent("تقانة المعلومات");
    expect(fact(enrollment, t("enrollment.admissionYear"))).toHaveTextContent("2026-2027");
    expect(fact(enrollment, t("enrollment.path"))).toHaveTextContent("قبول جديد");
    expect(fact(enrollment, t("enrollment.entryLevel"))).toHaveTextContent("1");
    expect(fact(enrollment, t("enrollment.tuition"))).toHaveTextContent("600,000 ج.س");
    expect(fact(enrollment, t("enrollment.docs"))).toHaveTextContent(t("enrollment.docsComplete"));
    // A new admission has no decision behind it and no discount, so neither is shown.
    expect(within(enrollment).queryByText(t("enrollment.decisionReference"))).toBeNull();
    expect(within(enrollment).queryByText(t("enrollment.discount"))).toBeNull();
    expect(within(enrollment).queryByText(t("admission.docsPending"))).toBeNull();
  });

  it("shows the decision behind a transfer, a discount, and what the documents lack", async () => {
    const transferred = {
      ...ENROLLMENT,
      admission_path: "transfer",
      admission_path_label: "تحويل",
      prior_qualification: "سنتان في كلية أخرى",
      entry_level_no: 3,
      entry_decision_reference: "قرار 12/2026",
      currency: "USD",
      tuition_annual_base: "600.00",
      entry_discount: "60.00",
      tuition_annual_net: "540.00",
      tuition_now_base: "600.00",
      tuition_now_net: "540.00",
      docs_status: "pending",
      docs_note: "أصل الشهادة",
      admin_status: "financially_suspended",
    };
    file({ ...STUDENT, university_no: "U-77", email: "mona@example.com", enrollments: [transferred] });
    renderApp("/students/3");

    const enrollment = await screen.findByRole("region", {
      name: `${t("enrollment.title")}: علوم الحاسوب`,
    });
    expect(fact(enrollment, t("enrollment.entryLevel"))).toHaveTextContent("3");
    expect(fact(enrollment, t("enrollment.priorQualification"))).toHaveTextContent(
      "سنتان في كلية أخرى",
    );
    expect(fact(enrollment, t("enrollment.decisionReference"))).toHaveTextContent("قرار 12/2026");
    expect(fact(enrollment, t("enrollment.tuition"))).toHaveTextContent("600 دولار");
    expect(fact(enrollment, t("enrollment.discount"))).toHaveTextContent("60 دولار");
    expect(fact(enrollment, t("enrollment.tuitionNet"))).toHaveTextContent("540 دولار");
    expect(fact(enrollment, t("enrollment.docs"))).toHaveTextContent(
      `${t("enrollment.docsMissing")}: أصل الشهادة`,
    );
    expect(within(enrollment).getByText(t("admission.docsPending"))).toHaveAttribute(
      "data-tone",
      "warning",
    );
    expect(within(enrollment).getByText(t("enrollment.financially_suspended"))).toHaveAttribute(
      "data-tone",
      "danger",
    );
    const identity = screen.getByRole("region", { name: t("student.identity") });
    expect(fact(identity, t("student.universityNo"))).toHaveTextContent("U-77");
    expect(
      fact(screen.getByRole("region", { name: t("student.contact") }), t("student.email")),
    ).toHaveTextContent("mona@example.com");
  });

  it("shows what each term owes, what was paid and what is left", async () => {
    file();
    renderApp("/students/3");

    const first = await screen.findByRole("region", { name: "الفصل الأول 2026-2027" });
    expect(first).toHaveTextContent(`${t("statement.semester")} 3 · ${t("enrollment.level")} 2`);
    expect(within(first).getByText(t("payment.registered"))).toHaveAttribute("data-tone", "info");
    const [fee, tuition] = within(first).getAllByRole("listitem");
    expect(fee).toHaveTextContent("رسوم التسجيل");
    expect(fact(fee!, t("statement.net"))).toHaveTextContent("50,000 ج.س");
    expect(fact(fee!, t("statement.paid"))).toHaveTextContent("50,000 ج.س");
    expect(fact(fee!, t("statement.remaining"))).toHaveTextContent("0 ج.س");
    expect(tuition).toHaveTextContent("الرسوم الدراسية");
    expect(fact(tuition!, t("statement.net"))).toHaveTextContent("300,000 ج.س");
    expect(fact(tuition!, t("statement.paid"))).toHaveTextContent("100,000 ج.س");
    expect(fact(tuition!, t("statement.remaining"))).toHaveTextContent("200,000 ج.س");
    // No discount on these charges, so none is mentioned.
    expect(within(first).queryByText(new RegExp(t("statement.discount")))).toBeNull();
    const termTotal = within(first).getByText(t("statement.termTotal")).parentElement!;
    expect(fact(termTotal, t("statement.net"))).toHaveTextContent("350,000 ج.س");
    expect(fact(termTotal, t("statement.paid"))).toHaveTextContent("150,000 ج.س");
    expect(fact(termTotal, t("statement.remaining"))).toHaveTextContent("200,000 ج.س");

    // The second term was charged with the first and has no registration of its own yet.
    const second = screen.getByRole("region", { name: "الفصل الثاني 2026-2027" });
    expect(within(second).getByText(t("statement.noRegistration"))).toBeInTheDocument();
    expect(within(second).queryByText(t("payment.unregistered"))).toBeNull();

    const total = screen.getByText(t("statement.total")).parentElement!;
    expect(fact(total, t("statement.net"))).toHaveTextContent("700,000 ج.س");
    expect(fact(total, t("statement.paid"))).toHaveTextContent("150,000 ج.س");
    expect(fact(total, t("statement.remaining"))).toHaveTextContent("550,000 ج.س");
  });

  it.each([
    ["unregistered", "neutral"],
    ["fully_registered", "success"],
  ] as const)("words the term's payment state %s from the status guide", async (state, tone) => {
    const [term] = STATEMENT.terms;
    file(STUDENT, {
      ...STATEMENT,
      terms: [{ ...term, registration: { ...term!.registration, payment_status: state } }],
    });
    renderApp("/students/3");

    const first = await screen.findByRole("region", { name: "الفصل الأول 2026-2027" });
    expect(within(first).getByText(t(`payment.${state}`))).toHaveAttribute("data-tone", tone);
  });

  it("shows a charge's original amount and discount when it has one", async () => {
    const [term] = STATEMENT.terms;
    const discounted = {
      ...charge(32, TUITION, "270000.00", "0.00", "270000.00"),
      original: "300000.00",
      discount: "30000.00",
    };
    file(STUDENT, { ...STATEMENT, terms: [{ ...term, charges: [discounted] }] });
    renderApp("/students/3");

    const first = await screen.findByRole("region", { name: "الفصل الأول 2026-2027" });
    const [line] = within(first).getAllByRole("listitem");
    expect(line).toHaveTextContent(`${t("statement.original")}: 300,000 ج.س`);
    expect(line).toHaveTextContent(`${t("statement.discount")}: 30,000 ج.س`);
    expect(fact(line!, t("statement.net"))).toHaveTextContent("270,000 ج.س");
  });

  it("says a student not yet registered owes nothing", async () => {
    file(STUDENT, NOTHING_OWED);
    renderApp("/students/3");

    expect(await screen.findByText(t("statement.empty"))).toBeInTheDocument();
    expect(screen.queryByText(t("statement.total"))).not.toBeInTheDocument();
  });

  it("shows the statement's own failure without hiding the file", async () => {
    const server = file();
    server.on("GET", "/fees/enrollments/9/statement/", () =>
      apiError(500, "ERROR", "تعذّر حساب الكشف."),
    );
    renderApp("/students/3");

    const card = await screen.findByRole("region", { name: new RegExp(`^${t("enrollment.title")}:`) });
    expect(await within(card).findByText("تعذّر حساب الكشف.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
  });

  it("says a file outside the reader's departments is not there, and leads back", async () => {
    serverFor(FINANCE);
    renderApp("/students/3");

    expect(await screen.findByText(t("student.notFound"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("common.back") })).toHaveAttribute("href", "/students");
  });

  it("gives the server's own words for any other failure", async () => {
    const server = serverFor(FINANCE);
    server.on("GET", "/students/3/", () => apiError(500, "ERROR", "الخادم مشغول."));
    renderApp("/students/3");

    expect(await screen.findByText("الخادم مشغول.")).toBeInTheDocument();
    expect(screen.queryByText(t("student.notFound"))).not.toBeInTheDocument();
  });
});

describe("admitting a student", () => {
  function desk(departments: unknown[] = [IT], years: unknown[] = [YEAR, CLOSED]): FakeServer {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/college/departments/", () => json(departments));
    server.on("GET", "/college/years/", () => json(years));
    server.on("GET", "/students/certificate-types/", () => json([SUDANESE, FOREIGN]));
    serveList(server, "/college/programs/", [PROGRAM, RETIRED], query({ department: "1" }));
    serveList(server, "/college/programs/", [], query({ department: "2" }));
    server.on("GET", "/college/programs/7/tariffs/", () => json(TARIFFS));
    return server;
  }

  const SENT = {
    program_id: 7,
    admission_year_id: 5,
    prior_certificate_type_id: 1,
    prior_certificate_date: "2025-07-01",
    admission_path: "regular",
    prior_qualification: "",
    entry_level_no: 1,
    entry_decision_reference: "",
    name_ar: "منى أحمد علي",
    name_en: "Mona Ahmed Ali",
    birth_date: "2007-03-15",
    nationality: "سودانية",
    id_document_kind: "national_id",
    id_document_no: "A1234567",
    university_no: "",
    tuition_annual: "600000.00",
    phone: "0912345678",
    email: "",
    guardian_name: "أحمد علي",
    guardian_phone: "0912000000",
    guardian_address: "",
    guardian_occupation: "",
    docs_complete: true,
    docs_note: "",
  };

  /** Everything a new admission must say, typed as a registrar would. */
  async function fill(user: UserEvent, certificate = SUDANESE.id) {
    const program = await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
    await user.selectOptions(screen.getByLabelText(t("enrollment.program")), program);
    await screen.findByRole("option", { name: /شهادة سودانية/ });
    await user.selectOptions(screen.getByLabelText(t("student.certificateType")), String(certificate));
    await user.type(screen.getByLabelText(t("student.certificateDate")), "2025-07-01");
    await user.type(screen.getByLabelText(t("student.nameAr")), "منى أحمد علي");
    await user.type(screen.getByLabelText(t("student.nameEn")), "Mona Ahmed Ali");
    await user.type(screen.getByLabelText(t("student.birthDate")), "2007-03-15");
    await user.type(screen.getByLabelText(t("student.nationality")), "سودانية");
    await user.selectOptions(screen.getByLabelText(t("student.idKind")), "national_id");
    await user.type(screen.getByLabelText(t("student.idNo")), "A1234567");
    await user.type(screen.getByLabelText(t("student.phone")), "0912345678");
    await user.type(screen.getByLabelText(t("student.guardianName")), "أحمد علي");
    await user.type(screen.getByLabelText(t("student.guardianPhone")), "0912000000");
  }

  const submit = (user: UserEvent) =>
    user.click(screen.getByRole("button", { name: t("admit.submit") }));

  it("admits the student and opens the new file", async () => {
    const server = desk();
    server.on("POST", "/students/", () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await submit(user);

    expect(await screen.findByText(t("student.admitted"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "منى أحمد علي" })).toBeInTheDocument();
    const posts = server.callsTo("POST", "/students/");
    expect(posts).toHaveLength(1);
    expect(posts[0]?.body).toEqual(SENT);
  });

  const WITH_TERMS = { ...YEAR, terms: [TERM_1, TERM_2] };
  const term = () => screen.getByLabelText(t("register.term"));
  const semester = () => screen.getByLabelText(t("register.semester"));

  it("registers the student at once in the term chosen on the form, and says both", async () => {
    const server = desk([IT], [WITH_TERMS, CLOSED]);
    server.on("POST", "/students/", () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    // No term is chosen for the registrar, and no semester is asked before one is.
    expect(term()).toHaveValue("");
    expect(screen.queryByLabelText(t("register.semester"))).not.toBeInTheDocument();
    await user.selectOptions(term(), "الفصل الأول 2026-2027");
    // A new admission starts at the first semester; only the first term's semesters are offered.
    expect(semester()).toHaveValue("1");
    expect(within(semester()).getAllByRole("option")).toHaveLength(5);
    await submit(user);

    expect(await screen.findByText(t("student.admitted"))).toBeInTheDocument();
    expect(screen.getByText(t("register.done"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual({
      ...SENT,
      term_id: 11,
      semester_no: 1,
    });
  });

  it("registers no one when the terms are offered and none is chosen", async () => {
    const server = desk([IT], [WITH_TERMS, CLOSED]);
    server.on("POST", "/students/", () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    expect(within(term()).getAllByRole("option")).toHaveLength(3);
    await submit(user);

    expect(await screen.findByText(t("student.admitted"))).toBeInTheDocument();
    expect(screen.queryByText(t("register.done"))).not.toBeInTheDocument();
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual(SENT);
  });

  it("starts a transfer at its level's semester in that term, and sends the one the registrar chooses", async () => {
    const server = desk([IT], [WITH_TERMS, CLOSED]);
    server.on("POST", "/students/", () => apiError(409, "X", "رُفض."));
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await user.selectOptions(screen.getByLabelText(t("enrollment.path")), "transfer");
    await user.selectOptions(screen.getByLabelText(t("enrollment.entryLevel")), "2");
    await user.type(screen.getByLabelText(t("enrollment.priorQualification")), "سنة في كلية أخرى");
    await user.type(screen.getByLabelText(t("enrollment.decisionReference")), "قرار 12/2026");
    await user.selectOptions(term(), "الفصل الثاني 2026-2027");
    // The second level in the second term of the year is the fourth semester.
    expect(semester()).toHaveValue("4");
    await user.selectOptions(semester(), "2");
    await submit(user);

    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    expect(server.callsTo("POST", "/students/")[0]?.body).toMatchObject({
      entry_level_no: 2,
      term_id: 12,
      semester_no: 2,
    });

    // Another term is another half of the year: the semester starts again from the level's own.
    await user.selectOptions(term(), "الفصل الأول 2026-2027");
    expect(semester()).toHaveValue("3");
    // Back to registering later: no semester is asked, and none is sent.
    await user.selectOptions(term(), "");
    expect(screen.queryByLabelText(t("register.semester"))).not.toBeInTheDocument();
    await submit(user);
    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(2));
    expect(server.callsTo("POST", "/students/")[1]?.body).not.toHaveProperty("term_id");
    expect(server.callsTo("POST", "/students/")[1]?.body).not.toHaveProperty("semester_no");
  });

  it("keeps the term chosen with the draft, and brings it back", async () => {
    desk([IT], [WITH_TERMS, CLOSED]);
    const user = userEvent.setup();
    const first = renderApp("/students/new");
    await fill(user);
    await user.selectOptions(term(), "الفصل الأول 2026-2027");
    await user.selectOptions(semester(), "3");
    await screen.findByRole("note", { name: t("draft.kept") });
    await waitFor(async () =>
      expect((await readDraft<{ term?: string }>(ADMISSION_DRAFT, ADMIN.id))?.values.term).toBe("11"),
    );
    first.unmount();

    renderApp("/students/new");
    await screen.findByText(new RegExp(t("draft.restored")));
    await screen.findByRole("option", { name: "الفصل الأول 2026-2027" });
    await waitFor(() => expect(term()).toHaveValue("11"));
    expect(semester()).toHaveValue("3");
  });

  /** The draft as the device keeps it, once the form has been saved after typing stopped. */
  async function keptOnDevice() {
    await screen.findByRole("note", { name: t("draft.kept") });
    const draft = await readDraft<{ typed: Record<string, string> }>(ADMISSION_DRAFT, ADMIN.id);
    expect(draft).not.toBeNull();
    return draft;
  }

  /** The page closed and opened again on the same device. */
  function reopen(view: { unmount: () => void }) {
    view.unmount();
    return renderApp("/students/new");
  }

  it("keeps what was typed on the device, and brings it back after a reload but the id number", async () => {
    const server = desk();
    server.on("POST", "/students/", () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      return json(STUDENT, 201);
    });
    const user = userEvent.setup();
    const view = renderApp("/students/new");
    await fill(user);
    const kept = await keptOnDevice();
    // The identity document's number never leaves the form.
    expect(kept?.values.typed).not.toHaveProperty("id_document_no");
    expect(JSON.stringify(kept)).not.toContain("A1234567");

    reopen(view);

    const banner = await screen.findByText(new RegExp(t("draft.restored")));
    expect(banner).toHaveTextContent(kept?.number ?? "?");
    expect(banner).toHaveTextContent(t("draft.retypeId"));
    expect(screen.getByLabelText(t("student.nameAr"))).toHaveValue("منى أحمد علي");
    expect(screen.getByLabelText(t("student.guardianPhone"))).toHaveValue("0912000000");
    await waitFor(() => expect(screen.getByLabelText(t("enrollment.program"))).toHaveValue("7"));
    await waitFor(() =>
      expect(screen.getByLabelText(t("student.certificateType"))).toHaveValue(String(SUDANESE.id)),
    );
    expect(screen.getByLabelText(t("student.idNo"))).toHaveValue("");

    await user.type(screen.getByLabelText(t("student.idNo")), "A1234567");
    await submit(user);

    expect(await screen.findByText(t("student.admitted"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual(SENT);
    // Admitted, the draft has done its work.
    await waitFor(async () => expect(await readDraft(ADMISSION_DRAFT, ADMIN.id)).toBeNull());
  });

  it("keeps nothing more once the student is admitted, however long the page stays open", async () => {
    const server = desk();
    server.on("POST", "/students/", () => {
      server.on("GET", "/students/3/", () => json(STUDENT));
      server.on("GET", "/fees/enrollments/9/statement/", () => json(NOTHING_OWED));
      server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
      return json(STUDENT, 201);
    });
    // The form stays on screen after the answer, longer than the moment a draft waits.
    let release = () => {};
    device.afterDrop = new Promise<void>((resolve) => {
      release = resolve;
    });
    onTestFinished(() => {
      device.afterDrop = null;
    });
    const user = userEvent.setup();
    renderApp("/students/new");

    // Sent at once: what was typed last is still waiting to be kept when the answer comes.
    await fill(user);
    await submit(user);
    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 700));
    release();

    expect(await screen.findByText(t("student.admitted"))).toBeInTheDocument();
    expect(await readDraft(ADMISSION_DRAFT, ADMIN.id)).toBeNull();
  });

  it("starts a blank form when asked, and forgets the draft", async () => {
    desk();
    const user = userEvent.setup();
    const view = renderApp("/students/new");
    await fill(user);
    await keptOnDevice();
    reopen(view);
    await screen.findByText(new RegExp(t("draft.restored")));

    await user.click(screen.getByRole("button", { name: t("draft.startOver") }));

    await waitFor(() => expect(screen.getByLabelText(t("student.nameAr"))).toHaveValue(""));
    expect(screen.queryByText(new RegExp(t("draft.restored")))).toBeNull();
    expect(screen.queryByRole("note", { name: t("draft.kept") })).toBeNull();
    expect(await readDraft(ADMISSION_DRAFT, ADMIN.id)).toBeNull();
  });

  it("keeps the draft when the admission is refused, to be corrected and sent", async () => {
    const server = desk();
    server.on("POST", "/students/", () => apiError(400, "VALIDATION_ERROR", "رُفض."));
    const user = userEvent.setup();
    renderApp("/students/new");
    await fill(user);
    await keptOnDevice();

    await submit(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("رُفض.");
    expect((await readDraft<{ typed: Record<string, string> }>(ADMISSION_DRAFT, ADMIN.id))?.values.typed.name_ar).toBe(
      "منى أحمد علي",
    );
  });

  it("says so where the device keeps nothing, and the browser asks before the page is left", async () => {
    desk();
    // A private window or a full disk: the browser refuses to store anything.
    const refuse = vi.spyOn(IDBObjectStore.prototype, "put").mockImplementation(() => {
      throw new DOMException("No room", "QuotaExceededError");
    });
    onTestFinished(() => refuse.mockRestore());
    const user = userEvent.setup();
    renderApp("/students/new");
    await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });

    await user.type(screen.getByLabelText(t("student.nameAr")), "منى");

    expect(await screen.findByText(t("draft.notKept"))).toBeInTheDocument();
    // The page begins to guard the leaving in an effect, a moment after the notice is drawn.
    await waitFor(() => {
      const leaving = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(leaving);
      expect(leaving.defaultPrevented).toBe(true);
    });
  });

  it("sends once however many times the button is pressed while the answer is awaited", async () => {
    const server = desk();
    let answer: (response: Response) => void = () => undefined;
    server.on("POST", "/students/", () => new Promise<Response>((resolve) => (answer = resolve)));
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await submit(user);
    await waitFor(() => expect(screen.getByRole("button", { name: t("admit.submit") })).toBeDisabled());
    await submit(user);

    expect(server.callsTo("POST", "/students/")).toHaveLength(1);
    answer(apiError(409, "X", "رُفض."));
    expect(await screen.findByRole("alert")).toHaveTextContent("رُفض.");
    expect(screen.getByRole("button", { name: t("admit.submit") })).toBeEnabled();
  });

  it("offers one department's active programs, and the one open year without asking", async () => {
    desk();
    renderApp("/students/new");

    await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
    expect(screen.queryByRole("option", { name: /برنامج موقوف/ })).not.toBeInTheDocument();
    // Each kind of certificate says which currency it fixes.
    expect(await screen.findByRole("option", { name: "شهادة سودانية (ج.س)" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "شهادة غير سودانية (دولار)" })).toBeInTheDocument();
    // A registrar of one department is not asked which department.
    expect(screen.queryByLabelText(t("programs.department"))).not.toBeInTheDocument();
    const year = screen.getByLabelText(t("enrollment.admissionYear"));
    await waitFor(() => expect(year).toHaveValue("5"));
    // A closed year takes no new students and is not offered.
    expect(within(year).queryByRole("option", { name: "2025-2026" })).not.toBeInTheDocument();
  });

  it("asks no department before the departments arrive, so no field shows only to vanish", async () => {
    const server = desk();
    let answer: (response: Response) => void = () => {};
    server.on("GET", "/college/departments/", () => new Promise<Response>((resolve) => (answer = resolve)));
    renderApp("/students/new");

    // The form is up, the departments are on their way: no department field to take away later.
    await screen.findByLabelText(t("enrollment.program"));
    expect(screen.queryByLabelText(t("programs.department"))).not.toBeInTheDocument();

    answer(json([IT]));
    await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
    expect(screen.queryByLabelText(t("programs.department"))).not.toBeInTheDocument();
  });

  it("asks someone with several departments to choose one, then offers its programs", async () => {
    const server = desk([IT, BA]);
    const user = userEvent.setup();
    renderApp("/students/new");

    const department = await screen.findByLabelText(t("programs.department"));
    await screen.findByRole("option", { name: IT.name });
    expect(screen.getByRole("option", { name: t("admit.chooseDepartmentFirst") })).toBeInTheDocument();
    // Programs are asked for by department alone: the shell reads each department's ahead,
    // and the form asks for none while no department is chosen.
    await waitFor(() =>
      expect(server.calls.filter((call) => call.path.startsWith("/college/programs/?"))).not.toHaveLength(0),
    );
    expect(
      server.calls.filter(
        (call) => call.path.startsWith("/college/programs/?") && !/department=\d/.test(call.path),
      ),
    ).toHaveLength(0);
    await submit(user);
    expect(department).toHaveAttribute("aria-invalid", "true");

    await user.selectOptions(department, IT.name);
    const program = await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
    await user.selectOptions(screen.getByLabelText(t("enrollment.program")), program);
    await submit(user);
    expect(department).not.toHaveAttribute("aria-invalid");
    expect(screen.getByLabelText(t("enrollment.program"))).not.toHaveAttribute("aria-invalid");

    // Another department has other programs: the choice made under the first one is dropped.
    await user.selectOptions(department, BA.name);
    await waitFor(() =>
      expect(screen.queryByRole("option", { name: "علوم الحاسوب (بكالوريوس)" })).toBeNull(),
    );
    await submit(user);
    expect(screen.getByLabelText(t("enrollment.program"))).toHaveAttribute("aria-invalid", "true");
  });

  it("asks for a year when more than one is open", async () => {
    const server = desk([IT], [YEAR, { ...YEAR, id: 6, start_year: 2027, name: "2027-2028" }]);
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    expect(screen.getByLabelText(t("enrollment.admissionYear"))).toHaveValue("");
    await submit(user);

    expect(screen.getByLabelText(t("enrollment.admissionYear"))).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(server.callsTo("POST", "/students/")).toHaveLength(0);
  });

  it("warns when no year is open", async () => {
    desk([IT], [CLOSED]);
    renderApp("/students/new");

    expect(await screen.findByText(t("admit.noOpenYear"))).toBeInTheDocument();
  });

  it("starts the tuition from the program's tariff in the certificate's currency, and follows it", async () => {
    desk();
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    const tuition = await screen.findByRole("textbox", { name: `${t("admit.tuition")} ${t("currency.SDG")}` });
    expect(tuition).toHaveValue("600000.00");
    expect(tuition).toHaveAccessibleDescription(t("admit.tuitionFromTariff"));

    await user.selectOptions(screen.getByLabelText(t("student.certificateType")), String(FOREIGN.id));
    expect(screen.getByRole("textbox", { name: `${t("admit.tuition")} ${t("currency.USD")}` })).toHaveValue("600.50");
  });

  it("sends the tuition the registrar types instead of the tariff, and keeps it when the choices change", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    const tuition = await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) });
    await user.clear(tuition);
    await user.type(tuition, "٤٥٠٬٠٠٠٫٥");
    await user.selectOptions(screen.getByLabelText(t("student.certificateType")), String(FOREIGN.id));
    await user.selectOptions(screen.getByLabelText(t("student.certificateType")), "1");
    await user.click(screen.getByRole("button", { name: t("admit.submit") }));

    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual({ ...SENT, tuition_annual: "450000.50" });
  });

  it("sends the admission when the tariff has not answered yet, for the server to take it", async () => {
    // Sent before the tariff arrived, an empty tuition was refused as missing while the
    // field filled in beside the error (found by the end-to-end run).
    const server = desk();
    server.on("GET", "/college/programs/7/tariffs/", () => new Promise<Response>(() => undefined));
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await submit(user);

    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    const sent = server.callsTo("POST", "/students/")[0]?.body as Record<string, unknown>;
    expect(sent).not.toHaveProperty("tuition_annual");
    expect(sent).toEqual(Object.fromEntries(Object.entries(SENT).filter(([key]) => key !== "tuition_annual")));
    expect(screen.queryByText(t("field.required"))).toBeNull();
  });

  it("asks for the tuition when the program has no tariff for this cohort and currency", async () => {
    const server = desk();
    server.on("GET", "/college/programs/7/tariffs/", () =>
      json([{ ...TARIFFS[0], cohort_year: { ...COHORT, id: 4 } }, TARIFFS[1]]),
    );
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    const tuition = await screen.findByRole("textbox", { name: new RegExp(t("admit.tuition")) });
    expect(tuition).toHaveValue("");
    expect(tuition).toHaveAccessibleDescription(t("admit.tuitionNoTariff"));
    await user.click(screen.getByRole("button", { name: t("admit.submit") }));
    expect(tuition).toHaveAccessibleDescription(`${t("field.required")} ${t("admit.tuitionNoTariff")}`);

    await user.type(tuition, "0");
    await user.click(screen.getByRole("button", { name: t("admit.submit") }));
    expect(screen.getByText(t("admit.tuitionPositive"))).toBeVisible();
    expect(server.callsTo("POST", "/students/")).toEqual([]);
  });

  it("names every missing field and sends nothing", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/new");

    await screen.findByRole("option", { name: "علوم الحاسوب (بكالوريوس)" });
    await submit(user);

    expect(screen.getAllByText(t("field.required"))).toHaveLength(12);
    expect(screen.getByText(t("form.fix"))).toBeInTheDocument();
    expect(screen.getByLabelText(t("student.nameAr"))).toHaveAttribute("aria-invalid", "true");
    // What the file may lack is not asked for.
    for (const optional of ["student.universityNo", "student.email", "student.guardianAddress"] as const) {
      expect(screen.getByLabelText(t(optional))).not.toHaveAttribute("aria-invalid");
    }
    expect(server.callsTo("POST", "/students/")).toHaveLength(0);
  });

  it("takes spaces for nothing typed", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await user.clear(screen.getByLabelText(t("student.guardianName")));
    await user.type(screen.getByLabelText(t("student.guardianName")), "   ");
    await submit(user);

    expect(screen.getByLabelText(t("student.guardianName"))).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/students/")).toHaveLength(0);
  });

  it("asks a transfer for its decision and sends the level it enters at", async () => {
    const server = desk();
    server.on("POST", "/students/", () => apiError(409, "X", "رُفض."));
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    expect(screen.queryByLabelText(t("enrollment.entryLevel"))).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(t("enrollment.path")), "transfer");
    await submit(user);
    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(server.callsTo("POST", "/students/")).toHaveLength(0);

    await user.selectOptions(screen.getByLabelText(t("enrollment.entryLevel")), "3");
    await user.type(screen.getByLabelText(t("enrollment.priorQualification")), "سنتان في كلية أخرى");
    await user.type(screen.getByLabelText(t("enrollment.decisionReference")), "قرار 12/2026");
    await submit(user);

    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual({
      ...SENT,
      admission_path: "transfer",
      entry_level_no: 3,
      prior_qualification: "سنتان في كلية أخرى",
      entry_decision_reference: "قرار 12/2026",
    });

    // Back to a new admission: what was typed for the transfer is not sent with it.
    await user.selectOptions(screen.getByLabelText(t("enrollment.path")), "regular");
    await submit(user);
    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(2));
    expect(server.callsTo("POST", "/students/")[1]?.body).toEqual(SENT);
  });

  it("records what the documents lack, and insists on it", async () => {
    const server = desk();
    server.on("POST", "/students/", () => apiError(409, "X", "رُفض."));
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    expect(screen.queryByLabelText(t("admit.docsNote"))).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: t("enrollment.docsComplete") }));
    await submit(user);
    expect(screen.getByLabelText(t("admit.docsNote"))).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/students/")).toHaveLength(0);

    await user.type(screen.getByLabelText(t("admit.docsNote")), "أصل الشهادة");
    await submit(user);
    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(1));
    expect(server.callsTo("POST", "/students/")[0]?.body).toEqual({
      ...SENT,
      docs_complete: false,
      docs_note: "أصل الشهادة",
    });

    // Complete after all: the note typed before is not sent.
    await user.click(screen.getByRole("checkbox", { name: t("enrollment.docsComplete") }));
    await submit(user);
    await waitFor(() => expect(server.callsTo("POST", "/students/")).toHaveLength(2));
    expect(server.callsTo("POST", "/students/")[1]?.body).toEqual(SENT);
  });

  it("leads to the file that already holds this identity document", async () => {
    const server = desk();
    server.on("POST", "/students/", () =>
      json(
        {
          code: "STUDENT_EXISTS",
          message: "رقم إثبات الهوية مسجَّل للطالب منى أحمد علي (IT-00001).",
          field_errors: {},
          current_state: { student_id: 3, system_no: "IT-00001" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await submit(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("مسجَّل للطالب منى أحمد علي");
    expect(screen.getByRole("link", { name: t("admit.openExisting") })).toHaveAttribute(
      "href",
      "/students/3",
    );
  });

  it("offers no way into a file the registrar may not open", async () => {
    const server = desk();
    server.on("POST", "/students/", () =>
      apiError(409, "STUDENT_EXISTS", "رقم إثبات الهوية مسجَّل لطالب في قسم آخر."),
    );
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await submit(user);

    expect(await screen.findByRole("alert")).toHaveTextContent("في قسم آخر");
    expect(screen.queryByRole("link", { name: t("admit.openExisting") })).not.toBeInTheDocument();
  });

  it("puts the server's word about a field under that field", async () => {
    const server = desk();
    server.on("POST", "/students/", () =>
      apiError(400, "INVALID_INPUT", "راجع الحقول.", { email: ["بريد غير صحيح."] }),
    );
    const user = userEvent.setup();
    renderApp("/students/new");

    await fill(user);
    await user.type(screen.getByLabelText(t("student.email")), "mona@");
    await submit(user);

    expect(await screen.findByText("بريد غير صحيح.")).toBeInTheDocument();
    expect(screen.getByLabelText(t("student.email"))).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
