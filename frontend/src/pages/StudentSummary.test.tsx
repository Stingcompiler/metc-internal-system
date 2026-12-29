import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { json } from "../test/server";
import { ENROLLMENT, NOTHING_OWED, STATEMENT, STUDENT } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];

function desk(permissions = REGISTRAR, statement: unknown = STATEMENT, student: unknown = STUDENT) {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

/** The summary once its statement is in. */
async function summary() {
  const region = await screen.findByRole("region", { name: t("summary.title") });
  await within(region).findByText(t("statement.remaining"));
  return region;
}

/** The figure under one label of the summary. */
function figure(region: HTMLElement, label: string) {
  return within(region).getByText(label).nextElementSibling!;
}

describe("where the student stands, first on the file", () => {
  it("comes before who the student is", async () => {
    desk();
    renderApp("/students/3");

    const region = await summary();
    const identity = screen.getByRole("region", { name: t("student.identity") });
    expect(region.compareDocumentPosition(identity) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says what is left, paid and owed across the enrollment, in its currency", async () => {
    desk();
    renderApp("/students/3");

    const region = await summary();
    expect(figure(region, t("statement.remaining"))).toHaveTextContent("550,000 ج.س");
    expect(figure(region, t("statement.paid"))).toHaveTextContent("150,000 ج.س");
    expect(figure(region, t("statement.net"))).toHaveTextContent("700,000 ج.س");
    // Credit is said only while some is held.
    expect(within(region).queryByText(t("statement.credit"))).toBeNull();
  });

  it("says credit still held", async () => {
    desk(REGISTRAR, { ...STATEMENT, credit: "40000.00", credit_available: "40000.00" });
    renderApp("/students/3");

    const region = await summary();
    expect(figure(region, t("statement.credit"))).toHaveTextContent("40,000 ج.س");
  });

  it("says the semester, level and term of the latest studied, with its payment state", async () => {
    desk();
    renderApp("/students/3");

    const region = await summary();
    const group = within(region).getByRole("group", { name: ENROLLMENT.program.name });
    expect(group).toHaveTextContent(
      `${t("statement.semester")} 3 · ${t("enrollment.level")} 2 · الفصل الأول 2026-2027`,
    );
    expect(within(group).getByText(t("payment.registered"))).toBeInTheDocument();
  });

  it("passes over a term a correction cancelled", async () => {
    const [first, second] = STATEMENT.terms;
    const cancelled = {
      ...second!,
      registration: {
        ...first!.registration,
        id: 22,
        semester_no: 4,
        academic_decision: "cancelled",
        payment_status: "unregistered",
      },
    };
    desk(REGISTRAR, { ...STATEMENT, terms: [first, cancelled] });
    renderApp("/students/3");

    const region = await summary();
    expect(region).toHaveTextContent(`${t("statement.semester")} 3 ·`);
    expect(region).not.toHaveTextContent(`${t("statement.semester")} 4`);
  });

  it("says a student never registered has studied no semester", async () => {
    desk(REGISTRAR, NOTHING_OWED);
    renderApp("/students/3");

    const region = await summary();
    expect(within(region).getByText(t("summary.notStudied"))).toBeInTheDocument();
    // Nothing owed: no permit to issue.
    expect(within(region).queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
  });

  it("offers the registrar the next step: a permit for what is left, and a registration", async () => {
    desk();
    renderApp("/students/3");

    const region = await summary();
    const permit = within(region).getByRole("link", { name: t("enrollment.issuePermit") });
    expect(permit).toHaveAttribute("href", "/students/3/enrollments/9/permit");
    expect(permit.className).toMatch(/bg-primary/);
    expect(within(region).getByRole("link", { name: t("enrollment.register") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/register",
    );
  });

  it("offers no permit while admission papers are missing", async () => {
    desk(REGISTRAR, STATEMENT, {
      ...STUDENT,
      enrollments: [{ ...ENROLLMENT, docs_status: "pending" }],
    });
    renderApp("/students/3");

    const region = await summary();
    expect(within(region).getByText(t("admission.docsPending"))).toBeInTheDocument();
    expect(within(region).queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
    expect(within(region).getByRole("link", { name: t("enrollment.register") })).toBeInTheDocument();
  });

  it("offers a frozen student neither a permit nor a registration", async () => {
    desk(REGISTRAR, STATEMENT, {
      ...STUDENT,
      enrollments: [{ ...ENROLLMENT, admin_status: "frozen" }],
    });
    renderApp("/students/3");

    const region = await summary();
    expect(within(region).queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
    expect(within(region).queryByRole("link", { name: t("enrollment.register") })).toBeNull();
  });

  it("offers a reader no step, only the way down to the statement", async () => {
    desk(FINANCE);
    renderApp("/students/3");

    const region = await summary();
    expect(within(region).queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
    expect(within(region).queryByRole("link", { name: t("enrollment.register") })).toBeNull();
    const down = within(region).getByRole("link", { name: t("summary.toStatement") });
    const target = document.getElementById(down.getAttribute("href")!.slice(1));
    expect(target).toHaveTextContent(t("statement.title"));
  });
});
