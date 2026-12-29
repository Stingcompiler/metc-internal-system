import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { COHORT, ENROLLMENT, EXAMINEE, STATEMENT, STUDENT } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read", "payments.collect"];
const SPEND = "/permits/credit/";

/** Credit of 200,000 covers the first term's 200,000 left, not the second's 350,000. */
const CREDITED = { ...STATEMENT, credit: "200000.00", credit_available: "200000.00" };

/** What the server answers once the first term is paid from the credit. */
const SPENT = {
  ...STATEMENT,
  credit: "0.00",
  credit_available: "0.00",
  terms: STATEMENT.terms.map((entry, index) =>
    index === 0 ? { ...entry, paid: entry.net, remaining: "0.00" } : entry,
  ),
};

function desk({
  permissions = REGISTRAR,
  student = STUDENT as unknown,
  statement = CREDITED as unknown,
} = {}): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(statement));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

async function term(name: RegExp) {
  return screen.findByRole("region", { name });
}

describe("paying a term from the student's credit", () => {
  it("offers it on the term the credit covers, and only there", async () => {
    desk();
    renderApp("/students/3");

    const first = await term(/الفصل الأول/);
    expect(
      within(first).getByRole("button", { name: t("spendCredit.action") }),
    ).toBeVisible();
    const second = await term(/الفصل الثاني/);
    expect(within(second).queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
  });

  it("asks before spending, sends the term with its key, and shows the statement after", async () => {
    const server = desk();
    let answered = 0;
    server.on("POST", SPEND, () => {
      if (answered++ === 0) {
        return apiError(503, "UNAVAILABLE", "الخادم مشغول");
      }
      // The statement refetch never answers: the answer itself must show the spent credit.
      server.on("GET", "/fees/enrollments/9/statement/", () => new Promise<Response>(() => {}));
      return json(SPENT, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/3");

    await user.click(
      within(await term(/الفصل الأول/)).getByRole("button", { name: t("spendCredit.action") }),
    );
    const dialog = await screen.findByRole("dialog", { name: t("spendCredit.title") });
    expect(dialog).toHaveTextContent("200,000 ج.س");
    expect(server.callsTo("POST", SPEND)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: t("spendCredit.confirm") }));
    expect(await within(dialog).findByText("الخادم مشغول")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: t("spendCredit.confirm") }));

    expect(await screen.findByText(t("spendCredit.done"))).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    const [first, second] = server
      .callsTo("POST", SPEND)
      .map((call) => call.body as Record<string, unknown>);
    expect(first).toMatchObject({ enrollment_id: 9, term_id: STATEMENT.terms[0]?.term.id });
    expect(second?.attempt_key).toBe(first?.attempt_key);
    // The credit is spent: the statement no longer shows any.
    expect(screen.queryByText(t("statement.credit"))).toBeNull();
  });

  it("keeps the dialog open with the server's refusal", async () => {
    const server = desk();
    server.on("POST", SPEND, () =>
      apiError(409, "PERMIT_OPEN", "للطالب إذن قائم رقم 7. يُلغى بسببه أو يُحصَّل قبل هذا الطلب."),
    );
    const user = userEvent.setup();
    renderApp("/students/3");

    await user.click(
      within(await term(/الفصل الأول/)).getByRole("button", { name: t("spendCredit.action") }),
    );
    const dialog = await screen.findByRole("dialog", { name: t("spendCredit.title") });
    await user.click(within(dialog).getByRole("button", { name: t("spendCredit.confirm") }));

    expect(await within(dialog).findByText(/للطالب إذن قائم رقم 7/)).toBeVisible();
    expect(screen.queryByText(t("spendCredit.done"))).toBeNull();
  });

  it("offers nothing to who only reads the file, nor while papers are missing", async () => {
    desk({ permissions: FINANCE });
    const { unmount } = renderApp("/students/3");
    await term(/الفصل الأول/);
    expect(screen.queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
    unmount();

    desk({
      student: { ...STUDENT, enrollments: [{ ...ENROLLMENT, docs_status: "pending" }] },
    });
    renderApp("/students/3");
    await term(/الفصل الأول/);
    expect(screen.queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
  });

  it("offers nothing on credit held for review, and says how much is held", async () => {
    // A paper receipt brought 200,000 that finance has not decided: counted, not spent.
    desk({ statement: { ...CREDITED, credit_held: "200000.00", credit_available: "0.00" } });
    renderApp("/students/3");

    await term(/الفصل الأول/);
    expect(screen.queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
    const held = screen.getAllByText(new RegExp(t("statement.creditHeldHint")))[0];
    expect(held).toHaveTextContent(`${t("statement.creditHeld")}: 200,000 ج.س`);
  });

  it("offers nothing when there is no credit", async () => {
    desk({ statement: STATEMENT });
    renderApp("/students/3");

    await term(/الفصل الأول/);
    expect(screen.queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
  });

  it("offers it on a term with no registration only to who sits that year's exams", async () => {
    // Credit of 350,000 covers the second term, which has charges and no registration.
    const covering = { ...STATEMENT, credit: "350000.00", credit_available: "350000.00" };
    desk({ statement: covering });
    const { unmount } = renderApp("/students/3");
    const second = await term(/الفصل الثاني/);
    expect(within(second).queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
    unmount();

    const examinee = { ...ENROLLMENT, examinee_years: [{ ...EXAMINEE, year: COHORT }] };
    desk({ statement: covering, student: { ...STUDENT, enrollments: [examinee] } });
    renderApp("/students/3");
    expect(
      within(await term(/الفصل الثاني/)).getByRole("button", { name: t("spendCredit.action") }),
    ).toBeVisible();
  });

  it("offers nothing on a term already paid, however much credit there is", async () => {
    // The first term is paid; the second, registered too, still owes 350,000.
    const registration = STATEMENT.terms[0]?.registration ?? null;
    const terms = SPENT.terms.map((entry, index) =>
      index === 1 ? { ...entry, registration } : entry,
    );
    desk({ statement: { ...SPENT, credit: "350000.00", credit_available: "350000.00", terms } });
    renderApp("/students/3");

    const first = await term(/الفصل الأول/);
    expect(within(first).queryByRole("button", { name: t("spendCredit.action") })).toBeNull();
    const second = await term(/الفصل الثاني/);
    expect(
      within(second).getByRole("button", { name: t("spendCredit.action") }),
    ).toBeVisible();
  });
});
