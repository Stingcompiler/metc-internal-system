import { focusManager } from "@tanstack/react-query";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import { BRIEF } from "../test/students";

const FINANCE = ["students.read"];

const ROW = {
  system_no: "IT-00004",
  name_ar: "هالة محمد",
  university_no: "",
  department: "تقانة المعلومات",
  program: "علوم الحاسوب",
  admission_year: "2026-2027",
  admin_status: "frozen",
  level_no: 1,
  semester_no: 2,
  term_half_label: "الفصل الثاني",
  term_year: "2026-2027",
  payment_status: "registered",
  owed: "250000.00",
  currency: "SDG",
};

function printed(rows: unknown[] = [ROW], students = rows.length) {
  return {
    filters: ["الحالة: مجمَّد"],
    taken_at: "2026-12-15T18:00:00Z",
    taken_by: "مسجل قسم التقانة",
    count: rows.length,
    students,
    rows,
    totals: rows.length ? [{ currency: "SDG", currency_name: "الجنيه السوداني", owed: "250000.00" }] : [],
  };
}

describe("the student list printed", () => {
  it("opens from the list with its filters, every row, the header and a total per currency", async () => {
    const server = serverFor(FINANCE);
    serveList(server, "/students/", [BRIEF]);
    serveList(server, "/students/", [BRIEF], "status=frozen");
    server.on("GET", "/fees/students/owed-total/", () => json([]));
    server.on("GET", "/fees/students/owed-total/?status=frozen", () => json([]));
    server.on("GET", "/fees/students/print/?status=frozen", () => json(printed()));
    const print = vi.fn();
    vi.stubGlobal("print", print);
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    const user = userEvent.setup();
    renderApp("/students");

    await user.click(await screen.findByRole("button", { name: t("filters.title") }));
    await user.selectOptions(
      await screen.findByRole("combobox", { name: t("students.col.standing") }),
      "frozen",
    );
    await user.click(screen.getByRole("button", { name: /^عرض الطلاب/ }));
    await waitFor(() =>
      expect(screen.getByRole("link", { name: t("students.print") })).toHaveAttribute(
        "href",
        "/students/print?status=frozen",
      ),
    );
    await user.click(screen.getByRole("link", { name: t("students.print") }));

    expect(await screen.findByRole("heading", { name: t("print.studentsTitle") })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: t("print.studentsTitle") });
    const row = within(table).getByRole("row", { name: /هالة محمد/ });
    expect(row).toHaveTextContent(t("enrollment.frozen"));
    expect(row).toHaveTextContent(t("payment.registered"));
    expect(row).toHaveTextContent("250,000");
    expect(within(table).getByRole("rowheader", { name: t("print.totalOwed") })).toBeInTheDocument();
    const said = screen.getByLabelText(t("reports.filters"));
    expect(said).toHaveTextContent("الحالة: مجمَّد");
    expect(said).toHaveTextContent("مسجل قسم التقانة");
    expect(server.callsTo("GET", "/fees/students/print/?status=frozen")).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: t("reports.print") }));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("counts the students, and says the rows apart when a student has two", async () => {
    const server = serverFor(FINANCE);
    const other = { ...ROW, department: "إدارة الأعمال", program: "إدارة الأعمال" };
    server.on("GET", "/fees/students/print/?status=frozen", () => json(printed([ROW, other], 1)));
    server.on("GET", "/fees/students/print/?status=active", () => json(printed([ROW], 1)));
    const { unmount } = renderApp("/students/print?status=frozen");

    const said = await screen.findByLabelText(t("reports.filters"));
    expect(said).toHaveTextContent(`${t("students.count")}: 1`);
    expect(said).toHaveTextContent(`${t("print.rows")}: 2`);
    unmount();

    // One row a student: the rows are not said twice.
    renderApp("/students/print?status=active");
    const one = await screen.findByLabelText(t("reports.filters"));
    expect(one).toHaveTextContent(`${t("students.count")}: 1`);
    expect(one).not.toHaveTextContent(t("print.rows"));
  });

  it("asks for the filters of the list alone, and once", async () => {
    const server = serverFor(FINANCE);
    server.on("GET", "/fees/students/print/?study_year=5&semester=3&owes=yes&order=owed", () => json(printed()));
    renderApp("/students/print?study_year=5&semester=3&owes=yes&order=owed&unknown=1");

    expect(await screen.findByRole("table")).toBeInTheDocument();
    // Back on the page after the print window: each opening is a row in the log, so no new ask.
    act(() => focusManager.setFocused(false));
    act(() => focusManager.setFocused(true));
    onTestFinished(() => focusManager.setFocused(undefined));
    await new Promise((done) => setTimeout(done, 50));
    expect(server.callsTo("GET", "/fees/students/print/?study_year=5&semester=3&owes=yes&order=owed")).toHaveLength(1);
  });

  it("says nothing matched, and why it could not be read", async () => {
    const server = serverFor(FINANCE);
    server.on("GET", "/fees/students/print/?status=withdrawn", () => json(printed([])));
    server.on("GET", "/fees/students/print/?status=graduated", () =>
      apiError(403, "NOT_ALLOWED", "لا تملك صلاحية هذا الإجراء."),
    );
    const { unmount } = renderApp("/students/print?status=withdrawn");
    expect(await screen.findByText(t("students.noMatch"))).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    unmount();

    renderApp("/students/print?status=graduated");
    expect(await screen.findByText("لا تملك صلاحية هذا الإجراء.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("reports.print") })).toBeDisabled();
  });
});
