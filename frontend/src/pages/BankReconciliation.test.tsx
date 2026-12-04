import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter, formatDate } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const FINANCE = ["treasury.read", "treasury.keep", "rates.set", "banks.open", "banks.reconcile"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const REGISTRAR = ["students.read", "students.write"];

const yesterday = dayAfter(-1);
const RECONCILIATIONS = "/treasury/banks/4/reconciliations/";
const LIST = `${RECONCILIATIONS}?limit=50&offset=0`;

const ACCOUNT = {
  id: 4,
  bank_name: "بنك الخرطوم",
  account_name: "حساب رسوم الطلاب",
  account_no: "0011223344",
  currency: "SDG",
  is_active: true,
  balance: "1000000.00",
  available: "1000000.00",
  opening_date: dayAfter(-30),
  opening_reference: "كشف الافتتاح",
  opened_by: "سلمى عثمان",
  opened_at: "2026-11-01T08:00:00Z",
  reconciled_through: dayAfter(-5),
};

function done(id: number, changes: Record<string, unknown> = {}) {
  return {
    id,
    bank_account_id: 4,
    statement_date: dayAfter(-5),
    currency: "SDG",
    bank_balance: "995000.00",
    ledger_balance: "1000000.00",
    difference: "-5000.00",
    reference: "كشف 1201",
    explanation: "عمولات الشهر",
    created_by: "مدير مالي تجريبي",
    created_at: "2026-12-01T08:00:00Z",
    ...changes,
  };
}

function serve(server: FakeServer, account: Record<string, unknown> = ACCOUNT, rows: unknown[] = [done(1)]) {
  server.on("GET", "/treasury/banks/", () => json([account]));
  server.on("GET", LIST, () => json({ count: rows.length, next: null, previous: null, results: rows }));
}

const posted = (server: FakeServer) => server.callsTo("POST", RECONCILIATIONS);
const form = () => screen.getByRole("form", { name: t("reconcile.formTitle") });

async function fill(user: ReturnType<typeof userEvent.setup>, balance: string, explanation = "") {
  await user.type(screen.getByLabelText(new RegExp(`^${t("reconcile.bankBalance")}`)), balance);
  await user.type(screen.getByLabelText(t("reconcile.reference")), "  كشف   1202 ");
  if (explanation) {
    await user.type(screen.getByLabelText(t("reconcile.explanation")), explanation);
  }
}

describe("reconciling a bank account with the bank's statement", () => {
  it("shows the last reconciled day and each reconciliation with its difference", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server, ACCOUNT, [done(2, { difference: "250.00", bank_balance: "1000250.00" }), done(1)]);
    renderApp("/treasury/banks/4/reconciliations");

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: `${t("reconcile.title")} · بنك الخرطوم · حساب رسوم الطلاب`,
      }),
    ).toBeVisible();
    const history = await screen.findByRole("list", { name: t("reconcile.history") });
    const [more, less] = within(history).getAllByRole("listitem") as [HTMLElement, HTMLElement];
    expect(within(more).getByLabelText(t("reconcile.bankMore"))).toHaveTextContent(/^\+٢٥٠ ج\.س$/);
    expect(within(less).getByLabelText(t("reconcile.bankLess"))).toHaveTextContent(/^−٥٬٠٠٠ ج\.س$/);
    expect(within(less).getByText(t("reconcile.ledgerBalance")).nextSibling).toHaveTextContent(
      /^١٬٠٠٠٬٠٠٠ ج\.س$/,
    );
    expect(within(less).getByText(t("reconcile.bankBalance")).nextSibling).toHaveTextContent(
      /^٩٩٥٬٠٠٠ ج\.س$/,
    );
    expect(screen.getByText(t("reconcile.through")).nextSibling).toHaveTextContent(
      formatDate(dayAfter(-5)),
    );
    expect(less).toHaveTextContent("كشف 1201");
    expect(less).toHaveTextContent("عمولات الشهر");
    expect(less).toHaveTextContent(`${t("reconcile.by")} مدير مالي تجريبي`);
    // Only the finance manager reconciles.
    expect(screen.queryByRole("form", { name: t("reconcile.formTitle") })).toBeNull();
  });

  it("says a matching day matches, and an account never reconciled says so", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server, { ...ACCOUNT, reconciled_through: null }, [done(1, { difference: "0.00", explanation: "" })]);
    renderApp("/treasury/banks/4/reconciliations");

    const history = await screen.findByRole("list", { name: t("reconcile.history") });
    expect(within(history).getByRole("listitem")).toHaveTextContent(t("reconcile.matches"));
    expect(screen.getByText(t("reconcile.through")).nextSibling).toHaveTextContent(t("reconcile.never"));
  });

  it("lets the finance manager reconcile a day after the last one, up to yesterday", async () => {
    const server = serverFor(FINANCE);
    serve(server);
    server.on("POST", RECONCILIATIONS, () => json(done(3, { statement_date: yesterday }), 201));
    const user = userEvent.setup();
    renderApp("/treasury/banks/4/reconciliations");

    const date = await screen.findByLabelText(t("reconcile.date"));
    expect(date).toHaveValue(yesterday);
    expect(date).toHaveAttribute("min", dayAfter(-4));
    expect(date).toHaveAttribute("max", yesterday);
    await fill(user, "1٬000٬000");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    expect(await screen.findByText(t("reconcile.done"))).toBeVisible();
    const [sent] = posted(server);
    expect(sent?.body).toEqual({
      statement_date: yesterday,
      bank_balance: "1000000.00",
      reference: "كشف   1202",
      explanation: "",
      attempt_key: expect.any(String) as string,
    });
    // What the account now says is read again, and the form starts over for the next day.
    expect(server.callsTo("GET", "/treasury/banks/").length).toBeGreaterThan(1);
    expect(screen.getByLabelText(t("reconcile.reference"))).toHaveValue("");
  });

  it("starts the first reconciliation from the day the account opened", async () => {
    const server = serverFor(FINANCE);
    serve(server, { ...ACCOUNT, reconciled_through: null }, []);
    renderApp("/treasury/banks/4/reconciliations");

    expect(await screen.findByLabelText(t("reconcile.date"))).toHaveAttribute("min", dayAfter(-30));
    expect(await screen.findByText(t("reconcile.none"))).toBeVisible();
  });

  it("has nothing to reconcile once yesterday is reconciled", async () => {
    const server = serverFor(FINANCE);
    serve(server, { ...ACCOUNT, reconciled_through: yesterday });
    renderApp("/treasury/banks/4/reconciliations");

    expect(await screen.findByText(t("reconcile.nothingYet"))).toBeVisible();
    expect(screen.queryByRole("form", { name: t("reconcile.formTitle") })).toBeNull();
  });

  it("checks what is typed before sending", async () => {
    const server = serverFor(FINANCE);
    serve(server);
    const user = userEvent.setup();
    renderApp("/treasury/banks/4/reconciliations");

    const date = await screen.findByLabelText(t("reconcile.date"));
    await user.clear(date);
    await user.type(date, dayAfter(-5));
    await user.type(screen.getByLabelText(new RegExp(`^${t("reconcile.bankBalance")}`)), "-1");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    expect(await screen.findByText(t("reconcile.dateInvalid"))).toBeVisible();
    expect(screen.getByText(t("reconcile.balanceInvalid"))).toBeVisible();
    expect(screen.getByText(t("reconcile.referenceRequired"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);
  });

  it("refuses today, which the bank has not closed, even when the rest is right", async () => {
    const server = serverFor(FINANCE);
    serve(server);
    const user = userEvent.setup();
    renderApp("/treasury/banks/4/reconciliations");

    const date = await screen.findByLabelText(t("reconcile.date"));
    await user.clear(date);
    await user.type(date, dayAfter(0));
    await fill(user, "1000000");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    expect(await screen.findByText(t("reconcile.dateInvalid"))).toBeVisible();
    expect(posted(server)).toHaveLength(0);
  });

  it("shows the ledger and the difference when the server wants it explained, then sends the explanation with the same key", async () => {
    const server = serverFor(FINANCE);
    serve(server);
    let calls = 0;
    server.on("POST", RECONCILIATIONS, () => {
      calls += 1;
      return calls === 1
        ? json(
            {
              code: "EXPLANATION_REQUIRED",
              message: "رصيد البنك يختلف عن رصيد حركات النظام.",
              field_errors: {},
              current_state: { ledger_balance: "1000000.00", difference: "-20.00" },
            },
            400,
          )
        : json(done(3, { statement_date: yesterday }), 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/banks/4/reconciliations");
    await screen.findByLabelText(t("reconcile.date"));

    await fill(user, "999980");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    const warning = await screen.findByText(new RegExp(t("reconcile.differenceFound")));
    expect(warning).toHaveTextContent("١٬٠٠٠٬٠٠٠ ج.س");
    expect(within(warning).getByLabelText(t("reconcile.bankLess"))).toHaveTextContent(/^−٢٠ ج\.س$/);
    expect(screen.getByLabelText(t("reconcile.explanation"))).toHaveAccessibleDescription(
      new RegExp(t("reconcile.explanationRequired")),
    );

    await user.type(screen.getByLabelText(t("reconcile.explanation")), " عمولة حفظ ");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    expect(await screen.findByText(t("reconcile.done"))).toBeVisible();
    const bodies = posted(server).map((call) => call.body as Record<string, string>);
    expect(bodies).toHaveLength(2);
    expect(bodies[1]?.explanation).toBe("عمولة حفظ");
    expect(bodies[1]?.attempt_key).toBe(bodies[0]?.attempt_key);
  });

  it("shows what the server says of a day it refuses", async () => {
    const server = serverFor(FINANCE);
    serve(server);
    server.on("POST", RECONCILIATIONS, () =>
      apiError(409, "RECONCILED_ALREADY", "الحساب مطابَق حتى يوم لاحق."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks/4/reconciliations");
    await screen.findByLabelText(t("reconcile.date"));

    await fill(user, "1000000");
    await user.click(within(form()).getByRole("button", { name: t("reconcile.send") }));

    expect(await within(form()).findByRole("alert")).toHaveTextContent("الحساب مطابَق حتى يوم لاحق.");
  });

  it("is reached from the account on the banks page, which names its last reconciled day", async () => {
    const server = serverFor(ACCOUNTANT);
    serve(server);
    // Another account first, never reconciled: each card says its own day.
    const other = { ...ACCOUNT, id: 1, account_name: "حساب التشغيل", reconciled_through: null };
    server.on("GET", "/treasury/banks/", () => json([other, ACCOUNT]));
    server.on("GET", "/treasury/transfers/?limit=50&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/banks");

    const account = await screen.findByRole("region", { name: "بنك الخرطوم · حساب رسوم الطلاب" });
    expect(within(account).getByText(t("reconcile.through")).nextSibling).toHaveTextContent(
      formatDate(dayAfter(-5)),
    );
    const first = screen.getByRole("region", { name: "بنك الخرطوم · حساب التشغيل" });
    expect(within(first).getByText(t("reconcile.through")).nextSibling).toHaveTextContent(
      t("reconcile.never"),
    );
    await user.click(within(account).getByRole("link", { name: t("banks.reconcile") }));

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: `${t("reconcile.title")} · بنك الخرطوم · حساب رسوم الطلاب`,
      }),
    ).toBeVisible();
    expect(await screen.findByRole("list", { name: t("reconcile.history") })).toBeVisible();
    expect(server.callsTo("GET", LIST)).toHaveLength(1);
  });

  it("is not opened to whoever does not read the cash box", async () => {
    const server = serverFor(REGISTRAR);
    serve(server);
    renderApp("/treasury/banks/4/reconciliations");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(t("reconcile.title"));
    expect(server.callsTo("GET", LIST)).toHaveLength(0);
  });
});
