import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { page, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CLOSED_TODAY, CURRENCIES, LAST_CLOSED, MOVEMENT, OPEN_SESSION } from "../test/treasury";

const KEEPER = ["treasury.read", "treasury.keep"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

function latest(server: FakeServer, status: "open" | "closed", session: unknown) {
  server.on("GET", `/treasury/sessions/?status=${status}&limit=1&offset=0`, () =>
    json(page(session ? [session] : [])),
  );
}

/** The box as it stands: nothing open yet today, yesterday's closed. */
function box(permissions = KEEPER, open: unknown = null) {
  const server = serverFor(permissions);
  latest(server, "open", open);
  latest(server, "closed", LAST_CLOSED);
  server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
  serveList(server, "/treasury/sessions/", open ? [open, LAST_CLOSED] : [LAST_CLOSED]);
  return server;
}

function session(server: FakeServer, found: unknown, movements: unknown[] = []) {
  server.on("GET", "/treasury/sessions/8/", () => json(found));
  serveList(server, "/treasury/movements/", movements, "session=8");
}

function posted(server: FakeServer, path: string) {
  return server.calls.filter((call) => call.method === "POST" && call.path === path);
}

const counted = (currency: string) => screen.getByRole("textbox", { name: new RegExp(currency) });

/** Left open past its 24 hours: closed by no one at the end of them, with no closing count. */
const CLOSED_ON_ITS_OWN = {
  ...OPEN_SESSION,
  status: "closed",
  status_label: "مقفلة",
  closed_by: null,
  closed_at: OPEN_SESSION.closes_at,
  closed_automatically: true,
};

describe("the cash box today", () => {
  it("offers the keeper to open it when it is closed, and lists the days before", async () => {
    box();
    renderApp("/treasury");

    const today = await screen.findByRole("region", { name: t("cash.box") });
    expect(await within(today).findByText(t("cash.closedNow"))).toBeInTheDocument();
    expect(within(today).getByText(t("cash.closed"))).toBeInTheDocument();
    expect(within(today).getByRole("link", { name: t("cash.openBox") })).toHaveAttribute(
      "href",
      "/treasury/open",
    );
    const days = screen.getByRole("list", { name: t("cash.sessions") });
    expect(await within(days).findByRole("link")).toHaveAttribute("href", "/treasury/sessions/7");
  });

  it("shows an accountant what it holds, and opens nothing for one", async () => {
    box(ACCOUNTANT, OPEN_SESSION);
    renderApp("/treasury");

    const today = await screen.findByRole("region", { name: t("cash.box") });
    expect(await within(today).findByText(t("cash.open"))).toBeInTheDocument();
    expect(today).toHaveTextContent("351,500 ج.س");
    expect(today).toHaveTextContent("20 دولار");
    expect(within(today).getByRole("link", { name: t("cash.openSession") })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );
    expect(screen.queryByRole("link", { name: t("cash.openBox") })).toBeNull();
  });

  it("tells when the open box was opened and when it closes on its own", async () => {
    box(KEEPER, OPEN_SESSION);
    renderApp("/treasury");

    const now = await screen.findByRole("region", { name: t("cash.box") });
    await within(now).findByText(t("cash.open"));
    expect(now).toHaveTextContent(`${t("cash.openSince")} ${formatDateTime(OPEN_SESSION.opened_at)}`);
    expect(now).toHaveTextContent(`${t("cash.closesAt")} ${formatDateTime(OPEN_SESSION.closes_at)}`);
  });

  it("lists a day's sessions by when each opened, and marks the one that closed on its own", async () => {
    const server = serverFor(KEEPER);
    latest(server, "open", null);
    const evening = { ...CLOSED_TODAY, id: 9, opened_at: "2026-12-02T15:00:00Z" };
    serveList(server, "/treasury/sessions/", [evening, CLOSED_ON_ITS_OWN]);
    renderApp("/treasury");

    const rows = await within(await screen.findByRole("list", { name: t("cash.sessions") })).findAllByRole(
      "link",
    );
    expect(rows.map((row) => row.getAttribute("href"))).toEqual(["/treasury/sessions/9", "/treasury/sessions/8"]);
    expect(rows[0]).toHaveTextContent(formatDateTime("2026-12-02T15:00:00Z"));
    expect(rows[0]).not.toHaveTextContent(t("cash.closedAuto"));
    expect(rows[1]).toHaveTextContent(formatDateTime(OPEN_SESSION.opened_at));
    expect(rows[1]).toHaveTextContent(t("cash.closedAuto"));
  });

  it("does not offer opening to an accountant while it is closed", async () => {
    box(ACCOUNTANT);
    renderApp("/treasury");

    expect(await screen.findByText(t("cash.closedNow"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("cash.openBox") })).toBeNull();
  });

  it("is in the navigation of whoever reads the box, and of no one else", async () => {
    box(ACCOUNTANT);
    const user = userEvent.setup();
    renderApp("/");
    await user.click(await screen.findByRole("link", { name: t("nav.treasury") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("cash.title") })).toBeVisible();
  });

  it("is not offered to a registrar", async () => {
    serverFor(["students.read", "students.write"]);
    renderApp("/");
    await screen.findByRole("link", { name: t("nav.students") });
    expect(screen.queryByRole("link", { name: t("nav.treasury") })).toBeNull();
  });
});

describe("opening the box", () => {
  it("expects what it last closed with, and asks why when the count differs", async () => {
    const server = box();
    server.on("POST", "/treasury/sessions/", () => json(OPEN_SESSION, 201));
    session(server, OPEN_SESSION);
    const user = userEvent.setup();
    renderApp("/treasury/open");

    const pounds = await screen.findByRole("group", { name: "ج.س" });
    expect(pounds).toHaveTextContent(`${t("cash.expected")}: 1,500 ج.س`);
    const dollars = screen.getByRole("group", { name: "دولار" });
    expect(dollars).toHaveTextContent(`${t("cash.expected")}: 0 دولار`);

    await user.type(counted("ج.س"), "١٥٠٠");
    expect(pounds).toHaveTextContent(`${t("cash.difference")}: 0 ج.س`);
    expect(within(pounds).queryByRole("textbox", { name: t("cash.explanation") })).toBeNull();
    await user.type(counted("دولار"), "20");
    expect(dollars).toHaveTextContent(`${t("cash.difference")}: 20 دولار`);

    await user.click(screen.getByRole("button", { name: t("cash.openBox") }));
    expect(await within(dollars).findByText(t("cash.explainRequired"))).toBeInTheDocument();
    expect(posted(server, "/treasury/sessions/")).toHaveLength(0);

    await user.type(
      within(dollars).getByRole("textbox", { name: t("cash.explanation") }),
      "ورقة وُجدت في الدرج",
    );
    await user.click(screen.getByRole("button", { name: t("cash.openBox") }));

    expect(await screen.findByText(t("cash.openedDone"))).toBeInTheDocument();
    expect(posted(server, "/treasury/sessions/")[0]?.body).toEqual({
      counts: [
        { currency: "SDG", counted: "1500.00", explanation: "" },
        { currency: "USD", counted: "20.00", explanation: "ورقة وُجدت في الدرج" },
      ],
    });
  });

  it("expects what the ledger said of a box that closed on its own with no count", async () => {
    const server = serverFor(KEEPER);
    latest(server, "closed", CLOSED_ON_ITS_OWN);
    server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
    renderApp("/treasury/open");

    const pounds = await screen.findByRole("group", { name: "ج.س" });
    expect(pounds).toHaveTextContent(`${t("cash.expected")}: 351,500 ج.س`);
    expect(screen.getByRole("group", { name: "دولار" })).toHaveTextContent(`${t("cash.expected")}: 20 دولار`);
    // Its papers enter it only until this opening, so the keeper is told before counting.
    expect(screen.getByText(t("cash.papersFirst"))).toBeVisible();
  });

  it("says nothing of papers when the last session was counted and closed", async () => {
    box();
    renderApp("/treasury/open");

    await screen.findByRole("group", { name: "ج.س" });
    expect(screen.queryByText(t("cash.papersFirst"))).toBeNull();
  });

  it("expects nothing in a box never closed before", async () => {
    const server = serverFor(KEEPER);
    latest(server, "closed", null);
    server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
    renderApp("/treasury/open");

    const pounds = await screen.findByRole("group", { name: "ج.س" });
    expect(pounds).toHaveTextContent(`${t("cash.expected")}: 0 ج.س`);
  });

  it("asks for every count and sends nothing without them", async () => {
    const server = box();
    const user = userEvent.setup();
    renderApp("/treasury/open");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "مئة");
    await user.click(screen.getByRole("button", { name: t("cash.openBox") }));

    expect(await screen.findByText(t("money.invalid"))).toBeInTheDocument();
    expect(screen.getByText(t("field.required"))).toBeInTheDocument();
    expect(posted(server, "/treasury/sessions/")).toHaveLength(0);
  });

  it("leads to the box already open instead of opening a second", async () => {
    const server = box();
    server.on("POST", "/treasury/sessions/", () =>
      json(
        {
          code: "SESSION_ALREADY_OPEN",
          message: "خزينة اليوم مفتوحة من قبل.",
          field_errors: {},
          current_state: { session_id: 8, business_date: "2026-12-02" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/treasury/open");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "1500");
    await user.type(counted("دولار"), "0");
    await user.click(screen.getByRole("button", { name: t("cash.openBox") }));

    expect(await screen.findByText(/خزينة اليوم مفتوحة من قبل/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("cash.openSession") })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );
  });

  it("asks for the explanation the server found missing, under its currency", async () => {
    const server = box();
    server.on("POST", "/treasury/sessions/", () =>
      json(
        {
          code: "DIFFERENCE_UNEXPLAINED",
          message: "المعدود بعملة USD 0.00 والمتوقع 5.00. اكتب تفسير الفرق.",
          field_errors: {},
          current_state: { currency: "USD", expected: "5.00", counted: "0.00" },
        },
        400,
      ),
    );
    const user = userEvent.setup();
    renderApp("/treasury/open");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "1500");
    await user.type(counted("دولار"), "0");
    await user.click(screen.getByRole("button", { name: t("cash.openBox") }));

    const dollars = screen.getByRole("group", { name: "دولار" });
    expect(await within(dollars).findByText(/اكتب تفسير الفرق/)).toBeInTheDocument();
    expect(within(dollars).getByRole("textbox", { name: t("cash.explanation") })).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("a session of the box", () => {
  it("shows each currency from its opening to now, and what moved", async () => {
    const server = serverFor(KEEPER);
    session(server, OPEN_SESSION, [MOVEMENT]);
    renderApp("/treasury/sessions/8");

    const pounds = await screen.findByRole("region", { name: "ج.س" });
    const fact = (label: string) => within(pounds).getByText(label).nextSibling;
    expect(fact(t("cash.openingCounted"))).toHaveTextContent(/^1,500 ج\.س$/);
    expect(fact(t("cash.in"))).toHaveTextContent(/^350,000 ج\.س$/);
    expect(fact(t("cash.out"))).toHaveTextContent(/^0 ج\.س$/);
    expect(fact(t("cash.expectedNow"))).toHaveTextContent(/^351,500 ج\.س$/);
    const dollars = screen.getByRole("region", { name: "دولار" });
    expect(dollars).toHaveTextContent(`${t("cash.difference")}: 20 دولار · ورقة وُجدت في الدرج`);
    const ledger = screen.getByRole("list", { name: t("cash.ledger") });
    expect(await within(ledger).findByRole("listitem")).toHaveTextContent(
      "داخل · موظف الحسابات التجريبي",
    );
    expect(screen.getByRole("link", { name: t("cash.closeBox") })).toHaveAttribute(
      "href",
      "/treasury/sessions/8/close",
    );
  });

  it("tells what moved by kind of document, with how many, to match against the receipts and deposits", async () => {
    const server = serverFor(KEEPER);
    const [pounds, dollars] = OPEN_SESSION.figures;
    const flow = (document_type: string, direction: string, documents: number, total: string) => ({
      document_type,
      direction,
      documents,
      total,
    });
    session(server, {
      ...OPEN_SESSION,
      figures: [
        {
          ...pounds,
          cash_in: "369000.00",
          cash_out: "307000.00",
          expected: "63500.00",
          flows: [
            flow("disbursements.bankwithdrawal", "in", 1, "10000.00"),
            flow("payments.emergencyreceipt", "in", 2, "7000.00"),
            flow("payments.receipt", "in", 3, "352000.00"),
            flow("payments.receipt", "out", 2, "2000.00"),
            flow("expenses.expensevoucher", "out", 1, "5000.00"),
            flow("treasury.transfer", "out", 1, "300000.00"),
          ],
        },
        dollars,
      ],
    });
    renderApp("/treasury/sessions/8");

    const region = await screen.findByRole("region", { name: "ج.س" });
    const rows = within(within(region).getByRole("list", { name: t("cash.flows") })).getAllByRole(
      "listitem",
    );
    expect(rows.map((row) => row.textContent)).toEqual([
      `${t("cash.flowOther")} · ${t("cash.in")}${t("cash.documents")} 110,000 ج.س`,
      `${t("cash.flowPaper")}${t("cash.documents")} 27,000 ج.س`,
      `${t("cash.flowReceipts")}${t("cash.documents")} 3352,000 ج.س`,
      `${t("cash.flowChange")}${t("cash.documents")} 22,000 ج.س`,
      `${t("cash.flowExpenses")}${t("cash.documents")} 15,000 ج.س`,
      `${t("cash.flowDeposits")}${t("cash.documents")} 1300,000 ج.س`,
    ]);
    // Nothing moved in dollars, so there is nothing to tell.
    const none = screen.getByRole("region", { name: "دولار" });
    expect(within(none).queryByRole("list", { name: t("cash.flows") })).toBeNull();
  });

  it("says it closed on its own after 24 hours, by no one and with no closing count", async () => {
    const server = serverFor(KEEPER);
    session(server, CLOSED_ON_ITS_OWN);
    renderApp("/treasury/sessions/8");

    expect(await screen.findByText(t("cash.closedAutoNote"))).toBeVisible();
    const facts = screen.getByRole("region", { name: t("cash.details") });
    expect(within(facts).getByText(t("cash.closedAuto")).nextSibling).toHaveTextContent(
      formatDateTime(OPEN_SESSION.closes_at),
    );
    expect(within(facts).queryByText(t("cash.closedBy"))).toBeNull();
    expect(within(facts).queryByText(t("cash.closesAt"))).toBeNull();
    expect(screen.queryByRole("link", { name: t("cash.closeBox") })).toBeNull();
  });

  it("tells an open session when it closes on its own", async () => {
    const server = serverFor(KEEPER);
    session(server, OPEN_SESSION);
    renderApp("/treasury/sessions/8");

    const facts = await screen.findByRole("region", { name: t("cash.details") });
    expect(within(facts).getByText(t("cash.closesAt")).nextSibling).toHaveTextContent(
      formatDateTime(OPEN_SESSION.closes_at),
    );
    expect(screen.queryByText(t("cash.closedAutoNote"))).toBeNull();
  });

  it("is read by an accountant, who does not close it", async () => {
    const server = serverFor(ACCOUNTANT);
    session(server, OPEN_SESSION);
    renderApp("/treasury/sessions/8");

    expect(await screen.findByText(t("cash.noMovements"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("cash.closeBox") })).toBeNull();
  });

  it("answers a session that is not there as not found", async () => {
    const server = serverFor(KEEPER);
    server.on("GET", "/treasury/sessions/99/", () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/treasury/sessions/99");

    expect(await screen.findByText(t("cash.notFound"))).toBeInTheDocument();
  });
});

describe("closing the box", () => {
  it("expects what the ledger says, and shows the session closed", async () => {
    const server = serverFor(KEEPER);
    let closed = false;
    server.on("GET", "/treasury/sessions/8/", () => json(closed ? CLOSED_TODAY : OPEN_SESSION));
    serveList(server, "/treasury/movements/", [MOVEMENT], "session=8");
    server.on("POST", "/treasury/sessions/8/close/", () => {
      closed = true;
      return json(CLOSED_TODAY);
    });
    const user = userEvent.setup();
    renderApp("/treasury/sessions/8/close");

    const pounds = await screen.findByRole("group", { name: "ج.س" });
    expect(pounds).toHaveTextContent(`${t("cash.expected")}: 351,500 ج.س`);
    await user.type(counted("ج.س"), "351500");
    await user.type(counted("دولار"), "20");
    await user.click(screen.getByRole("button", { name: t("cash.closeBox") }));

    expect(await screen.findByText(t("cash.closedDone"))).toBeInTheDocument();
    expect(screen.getByText(t("cash.closed"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("cash.closeBox") })).toBeNull();
    expect(posted(server, "/treasury/sessions/8/close/")[0]?.body).toEqual({
      counts: [
        { currency: "SDG", counted: "351500.00", explanation: "" },
        { currency: "USD", counted: "20.00", explanation: "" },
      ],
    });
  });

  it("shows the refusal when the session ran past its 24 hours before the count was sent", async () => {
    const server = serverFor(KEEPER);
    session(server, OPEN_SESSION);
    const word = "مرّت 24 ساعة على فتح هذه الجلسة فأُقفلت تلقائياً.";
    server.on("POST", "/treasury/sessions/8/close/", () => apiError(409, "SESSION_RAN_OUT", word));
    const user = userEvent.setup();
    renderApp("/treasury/sessions/8/close");

    await screen.findByRole("group", { name: "ج.س" });
    expect(screen.getByText(new RegExp(`^${t("cash.closeIntro")}`))).toHaveTextContent(
      formatDateTime(OPEN_SESSION.opened_at),
    );
    await user.type(counted("ج.س"), "351500");
    await user.type(counted("دولار"), "20");
    await user.click(screen.getByRole("button", { name: t("cash.closeBox") }));

    expect(await screen.findByText(word)).toBeVisible();
    expect(screen.queryByText(t("cash.closedDone"))).toBeNull();
  });

  it("offers no count for a session closed already", async () => {
    const server = serverFor(KEEPER);
    server.on("GET", "/treasury/sessions/8/", () => json(CLOSED_TODAY));
    renderApp("/treasury/sessions/8/close");

    expect(await screen.findByText(t("cash.alreadyClosed"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("cash.closeBox") })).toBeNull();
  });

  it("keeps the page from an accountant", async () => {
    const server = serverFor(ACCOUNTANT);
    session(server, OPEN_SESSION);
    renderApp("/treasury/sessions/8/close");

    // Sent home: closing the box is the keeper's.
    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("cash.closeBox") })).toBeNull();
    expect(posted(server, "/treasury/sessions/8/close/")).toHaveLength(0);
  });
});

