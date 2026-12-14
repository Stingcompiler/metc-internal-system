import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { listPath, page, renderApp, serveList, serverFor } from "../test/app";
import { CANCELLED, PERMIT, REPLACED, REPLACEMENT } from "../test/permits";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { ENROLLMENT, STATEMENT, STUDENT } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

function fact(area: HTMLElement, label: string): HTMLElement {
  const value = within(area).getByText(label).nextElementSibling;
  if (!(value instanceof HTMLElement)) throw new Error(`no value for ${label}`);
  return value;
}

/** The registrar has the student's file open, with its statement and its permits. */
function desk(permissions = REGISTRAR, student: unknown = STUDENT, permits: unknown[] = []) {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(student));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(STATEMENT));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  server.on("GET", listPath("/permits/", "enrollment=9"), () => json(page(permits)));
  return server;
}

function issuing(server: FakeServer) {
  return server.calls.filter((call) => call.method === "POST" && call.path === "/permits/");
}

describe("permits in the student file", () => {
  it("lists the enrollment's permits and offers the registrar a new one", async () => {
    desk(REGISTRAR, STUDENT, [PERMIT]);
    renderApp("/students/3");

    const list = await screen.findByRole("list", { name: t("enrollment.permits") });
    const row = within(list).getByRole("link");
    expect(row).toHaveAttribute("href", "/permits/21");
    expect(row).toHaveTextContent("350,000 ج.س");
    expect(row).toHaveTextContent(t("permit.issued"));
    // The enrollment's own permits section offers it, whether or not the summary does.
    const card = screen.getByRole("region", { name: new RegExp(`^${t("enrollment.title")}:`) });
    expect(within(card).getByRole("link", { name: t("enrollment.issuePermit") })).toHaveAttribute(
      "href",
      "/students/3/enrollments/9/permit",
    );
  });

  it("says when none was issued, and offers finance no new one", async () => {
    desk(ACCOUNTANT);
    renderApp("/students/3");

    expect(await screen.findByText(t("enrollment.noPermits"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
  });

  it("offers no permit while the admission papers are missing", async () => {
    const pending = { ...ENROLLMENT, docs_status: "pending", docs_note: "أصل الشهادة" };
    desk(REGISTRAR, { ...STUDENT, enrollments: [pending] });
    renderApp("/students/3");

    expect(await screen.findByText(t("enrollment.noPermits"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("enrollment.issuePermit") })).toBeNull();
  });
});

describe("issuing a permit", () => {
  it("issues for all that remains of the one term owed, and opens the permit", async () => {
    const server = desk();
    server.on("POST", "/permits/", () => json(PERMIT, 201));
    server.on("GET", "/permits/21/", () => json(PERMIT));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/permit");

    // The only registered term with something left is chosen already.
    const term = await screen.findByRole("combobox", { name: t("issue.term") });
    expect(term).toHaveValue("11");
    const left = screen.getByText(
      (_, element) =>
        element?.tagName === "P" &&
        (element.textContent ?? "").startsWith(`${t("issue.remaining")}:`),
    );
    expect(left).toHaveTextContent("200,000 ج.س");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    expect(
      await screen.findByRole("heading", { level: 1, name: `${t("permit.title")} 4` }),
    ).toBeInTheDocument();
    expect(screen.getByText(t("permit.issuedDone"))).toBeInTheDocument();
    const [sent] = issuing(server);
    expect(sent?.body).toMatchObject({
      enrollment_id: 9,
      term_id: 11,
      amount: null,
      advance: false,
    });
    expect((sent?.body as { expires_on: string }).expires_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("offers the second term with the first, and sends one permit for the two", async () => {
    const server = desk();
    server.on("POST", "/permits/", () => json(PERMIT, 201));
    server.on("GET", "/permits/21/", () => json(PERMIT));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/permit");

    const both = await screen.findByRole("checkbox", { name: t("issue.advance") });
    expect(both).not.toBeChecked();
    await user.click(both);
    const ahead = screen.getByText(
      (_, element) =>
        element?.tagName === "P" &&
        (element.textContent ?? "").startsWith(`${t("issue.remainingAhead")}:`),
    );
    expect(ahead).toHaveTextContent("350,000 ج.س");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    await screen.findByText(t("permit.issuedDone"));
    const [sent] = issuing(server);
    expect(sent?.body).toMatchObject({ term_id: 11, advance: true });
  });

  it("offers no second term when nothing is left in it", async () => {
    const server = desk();
    const [first, second] = STATEMENT.terms;
    server.on("GET", "/fees/enrollments/9/statement/", () =>
      json({ ...STATEMENT, terms: [first, { ...second, remaining: "0.00" }] }),
    );
    renderApp("/students/3/enrollments/9/permit");

    expect(await screen.findByRole("combobox", { name: t("issue.term") })).toHaveValue("11");
    expect(screen.queryByRole("checkbox", { name: t("issue.advance") })).toBeNull();
  });

  it("offers no second term from the second term itself", async () => {
    const server = desk();
    const [first, second] = STATEMENT.terms;
    server.on("GET", "/fees/enrollments/9/statement/", () =>
      json({
        ...STATEMENT,
        terms: [
          { ...first, remaining: "0.00" },
          { ...second, registration: first!.registration },
        ],
      }),
    );
    renderApp("/students/3/enrollments/9/permit");

    expect(await screen.findByRole("combobox", { name: t("issue.term") })).toHaveValue(
      String(second!.term.id),
    );
    expect(screen.queryByRole("checkbox", { name: t("issue.advance") })).toBeNull();
  });

  it("sends a smaller amount as text, and the same attempt key when sent again", async () => {
    const server = desk();
    let answered = 0;
    server.on("POST", "/permits/", () =>
      answered++ === 0 ? apiError(0 + 503, "UNAVAILABLE", "الخادم مشغول") : json(PERMIT, 201),
    );
    server.on("GET", "/permits/21/", () => json(PERMIT));
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/permit");

    await user.type(await screen.findByRole("textbox", { name: /مبلغ الإذن/ }), "١٢٠٬٠٠٠");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));
    expect(await screen.findByText("الخادم مشغول")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    await screen.findByText(t("permit.issuedDone"));
    const [first, second] = issuing(server).map((call) => call.body as Record<string, unknown>);
    expect(first?.amount).toBe("120000.00");
    expect(first?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
    expect(second?.attempt_key).toBe(first?.attempt_key);
  });

  it("refuses an amount that is not one before sending anything", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/permit");

    await user.type(await screen.findByRole("textbox", { name: /مبلغ الإذن/ }), "مئة");
    await user.click(screen.getByRole("button", { name: t("issue.submit") }));

    expect(await screen.findByText(t("money.invalid"))).toBeInTheDocument();
    expect(issuing(server)).toHaveLength(0);
  });

  it("names the permit already open and leads to it", async () => {
    const server = desk();
    server.on("POST", "/permits/", () =>
      json(
        {
          code: "PERMIT_OPEN",
          message: "للطالب إذن قائم رقم 4. يُلغى بسببه قبل إصدار غيره.",
          field_errors: {},
          current_state: { permit_id: 21, number: 4, state: "issued" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/students/3/enrollments/9/permit");

    await user.click(await screen.findByRole("button", { name: t("issue.submit") }));

    expect(await screen.findByText(/للطالب إذن قائم رقم 4/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("issue.openHeld") })).toHaveAttribute(
      "href",
      "/permits/21",
    );
  });

  it("says so when nothing is owed for a registered term", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/students/3/", () => json(STUDENT));
    const [first] = STATEMENT.terms;
    server.on("GET", "/fees/enrollments/9/statement/", () =>
      json({ ...STATEMENT, terms: [{ ...first, remaining: "0.00" }] }),
    );
    renderApp("/students/3/enrollments/9/permit");

    expect(await screen.findByText(t("issue.noTerm"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("issue.submit") })).toBeNull();
  });
});

describe("a permit", () => {
  it("shows whose it is, what it is for and where it stands", async () => {
    const server = serverFor(ACCOUNTANT);
    server.on("GET", "/permits/21/", () => json(PERMIT));
    renderApp("/permits/21");

    const facts = await screen.findByRole("region", { name: t("permit.details") });
    expect(fact(facts, t("permit.student"))).toHaveTextContent("منى أحمد علي");
    expect(fact(facts, t("permit.total"))).toHaveTextContent("350,000 ج.س");
    expect(fact(facts, t("permit.expiresOn"))).toHaveTextContent("9 ديسمبر 2026");
    const lines = screen.getByRole("region", { name: t("permit.lines") });
    expect(within(lines).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      expect.stringContaining("رسوم التسجيل"),
      expect.stringContaining("الرسوم الدراسية"),
    ]);
    expect(screen.getByText(t("permit.issued"))).toBeInTheDocument();
    // Finance reads a permit; cancelling or replacing it is the registry's.
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("permit.replace") })).toBeNull();
  });

  it("is replaced by the registrar with a reason, an instalment and a new last day", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/21/", () => json(PERMIT));
    server.on("GET", "/permits/22/", () => json(REPLACEMENT));
    let answered = 0;
    server.on("POST", "/permits/21/replace/", () =>
      answered++ === 0 ? apiError(503, "UNAVAILABLE", "الخادم مشغول") : json(REPLACEMENT, 201),
    );
    const user = userEvent.setup();
    renderApp("/permits/21");

    await user.click(await screen.findByRole("button", { name: t("permit.replace") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("permit.replace") }));
    expect(await within(dialog).findByText(t("field.required"))).toBeInTheDocument();
    expect(server.calls.filter((call) => call.path === "/permits/21/replace/")).toHaveLength(0);

    await user.type(
      within(dialog).getByRole("textbox", { name: t("permit.replaceReason") }),
      "السداد على قسطين",
    );
    await user.type(within(dialog).getByRole("textbox", { name: /مبلغ الإذن/ }), "٢٠٠٬٠٠٠");
    await user.click(within(dialog).getByRole("button", { name: t("permit.replace") }));
    expect(await within(dialog).findByText("الخادم مشغول")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: t("permit.replace") }));

    expect(
      await screen.findByRole("heading", { level: 1, name: `${t("permit.title")} 5` }),
    ).toBeInTheDocument();
    expect(screen.getByText(t("permit.replacedDone"))).toBeInTheDocument();
    const [first, second] = server.calls
      .filter((call) => call.path === "/permits/21/replace/")
      .map((call) => call.body as Record<string, unknown>);
    expect(first).toMatchObject({ reason: "السداد على قسطين", amount: "200000.00" });
    expect(first?.expires_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(first?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
    expect(second?.attempt_key).toBe(first?.attempt_key);
  });

  it("replaces the permit of a freeze, which is cancelled only with its request", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/21/", () => json({ ...PERMIT, kind: "freeze" }));
    renderApp("/permits/21");

    expect(await screen.findByRole("button", { name: t("permit.replace") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
  });

  it.each(["freeze", "withdrawal", "settlement", "certificate"])(
    "offers no smaller amount when replacing a %s permit, which is for all it asks",
    async (kind) => {
      const user = userEvent.setup();
      const server = serverFor(REGISTRAR);
      server.on("GET", "/permits/21/", () => json({ ...PERMIT, kind }));
      renderApp("/permits/21");

      await user.click(await screen.findByRole("button", { name: t("permit.replace") }));
      const dialog = await screen.findByRole("dialog");

      expect(within(dialog).getByText(t("permit.replaceInFull"))).toBeInTheDocument();
      expect(within(dialog).queryByRole("textbox", { name: new RegExp(t("issue.amount")) })).toBeNull();
      expect(
        within(dialog).getByRole("textbox", { name: t("permit.replaceReason") }),
      ).toBeInTheDocument();
    },
  );

  it("is cancelled by the registrar with a reason, and stays to be read", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/21/", () => json(PERMIT));
    server.on("POST", "/permits/21/cancel/", () => json(CANCELLED));
    const user = userEvent.setup();
    renderApp("/permits/21");

    await user.click(await screen.findByRole("button", { name: t("permit.cancel") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("permit.cancel") }));
    expect(await within(dialog).findByText(t("field.required"))).toBeInTheDocument();
    await user.type(within(dialog).getByRole("textbox"), "مبلغ خاطئ");
    await user.click(within(dialog).getByRole("button", { name: t("permit.cancel") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText(t("permit.cancelled"))).toBeInTheDocument();
    const facts = screen.getByRole("region", { name: t("permit.details") });
    expect(fact(facts, t("permit.cancelReason"))).toHaveTextContent("مبلغ خاطئ");
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
    const sent = server.calls.find((call) => call.path === "/permits/21/cancel/");
    expect(sent?.body).toEqual({ reason: "مبلغ خاطئ" });
  });

  it("shows a replaced permit with why, and leads to its replacement", async () => {
    const server = serverFor(ACCOUNTANT);
    server.on("GET", "/permits/21/", () => json(REPLACED));
    renderApp("/permits/21");

    expect(await screen.findByText(t("permit.replaced"))).toBeInTheDocument();
    expect(screen.getByText(t("permit.replacedHint"), { exact: false })).toBeInTheDocument();
    const facts = screen.getByRole("region", { name: t("permit.details") });
    expect(fact(facts, t("permit.replaceReason"))).toHaveTextContent("السداد على قسطين");
    expect(fact(facts, t("permit.replacedBy"))).toHaveTextContent("مسجل تقانة المعلومات");
    expect(screen.getByRole("link", { name: `${t("permit.replacement")} 5` })).toHaveAttribute(
      "href",
      "/permits/22",
    );
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
  });

  it("names the permit a replacement stands in for", async () => {
    const server = serverFor(ACCOUNTANT);
    server.on("GET", "/permits/22/", () => json(REPLACEMENT));
    renderApp("/permits/22");

    const facts = await screen.findByRole("region", { name: t("permit.details") });
    const replaces = fact(facts, t("permit.replaces"));
    expect(replaces).toHaveTextContent("4");
    expect(within(replaces).getByRole("link")).toHaveAttribute("href", "/permits/21");
  });

  it("says a permit past its last day is not collected", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/21/", () => json({ ...PERMIT, state: "expired" }));
    renderApp("/permits/21");

    expect(await screen.findByText(t("permit.expiredHint"))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("permit.cancel") })).toBeInTheDocument();
  });

  it("offers no cancellation once the permit is collected", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/21/", () => json({ ...PERMIT, state: "collected" }));
    renderApp("/permits/21");

    expect(await screen.findByText(t("permit.collected"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("permit.cancel") })).toBeNull();
    expect(screen.queryByRole("button", { name: t("permit.replace") })).toBeNull();
  });

  it("answers a permit out of reach as not found", async () => {
    const server = serverFor(REGISTRAR);
    server.on("GET", "/permits/99/", () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/permits/99");

    expect(await screen.findByText(t("permit.notFound"))).toBeInTheDocument();
  });
});

describe("the permits list", () => {
  it("narrows to the permits that were replaced", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, "/permits/", [PERMIT, REPLACED]);
    serveList(server, "/permits/", [REPLACED], "state=replaced");
    const user = userEvent.setup();
    renderApp("/permits");

    const list = await screen.findByRole("list", { name: t("permits.list") });
    expect(await within(list).findAllByRole("link")).toHaveLength(2);
    await user.selectOptions(
      screen.getByRole("combobox", { name: t("permits.state") }),
      t("permit.replaced"),
    );

    await waitFor(() =>
      expect(within(list).getByRole("link")).toHaveTextContent(t("permit.replaced")),
    );
  });

  it("lists permits and narrows them by what is typed and by state", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, "/permits/", [PERMIT, CANCELLED]);
    serveList(server, "/permits/", [PERMIT], "q=4");
    serveList(server, "/permits/", [CANCELLED], "q=4&state=cancelled");
    const user = userEvent.setup();
    renderApp("/permits");

    const list = await screen.findByRole("list", { name: t("permits.list") });
    expect(await within(list).findAllByRole("link")).toHaveLength(2);

    await user.type(screen.getByRole("searchbox", { name: t("permits.search") }), "4");
    await user.click(screen.getByRole("button", { name: t("common.search") }));
    await waitFor(() => expect(within(list).getAllByRole("link")).toHaveLength(1));
    await user.selectOptions(
      screen.getByRole("combobox", { name: t("permits.state") }),
      t("permit.cancelled"),
    );

    await waitFor(() =>
      expect(within(list).getByRole("link")).toHaveTextContent(t("permit.cancelled")),
    );
  });

  it("is reached from the navigation by whoever reads student files", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, "/permits/", []);
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("link", { name: t("nav.permits") }));

    expect(await screen.findByText(t("permits.none"))).toBeInTheDocument();
  });
});
