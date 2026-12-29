import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { PaperBook } from "../api/paperBooks";
import { t } from "../i18n";
import { ADMIN, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES, OPEN_SESSION } from "../test/treasury";

const COLLECTOR = ["students.read", "treasury.read", "payments.collect"];
const FINANCE = [...COLLECTOR, "treasury.keep", "payments.paper_books"];
const KEEPER = ["treasury.read", "treasury.keep"];
const BOOKS = "/payments/paper-books/";

/** Ten leaves in the hands of whoever is signed in; three used, the second never posted. */
const MINE: PaperBook = {
  id: 4,
  first_paper: "B-0001",
  last_paper: "B-0010",
  holder: { id: ADMIN.id, name: ADMIN.full_name },
  handed_by: "المدير المالي التجريبي",
  handed_at: "2026-12-01T07:00:00Z",
  first_day: "2026-12-01",
  leaves: 10,
  posted: 2,
  void: 0,
  remaining: 7,
  reached: "B-0003",
  last_used: null,
  missing: ["B-0002"],
  matched_now: false,
  finished: false,
};
const THEIRS: PaperBook = {
  ...MINE,
  id: 5,
  first_paper: "C-01",
  last_paper: "C-05",
  holder: { id: 77, name: "محصّلة أخرى" },
  leaves: 5,
  posted: 1,
  remaining: 4,
  reached: "C-01",
  last_used: "C-01",
  missing: [],
  matched_now: true,
};

function books(permissions: string[], rows: PaperBook[] | (() => PaperBook[])): FakeServer {
  const server = serverFor(permissions);
  serveList(server, BOOKS, rows);
  server.on("GET", `${BOOKS}holders/`, () =>
    json([
      { id: 77, name: "محصّلة أخرى" },
      { id: ADMIN.id, name: ADMIN.full_name },
    ]),
  );
  return server;
}

const posted = (server: FakeServer, path: string) =>
  server.calls.filter((call) => call.method === "POST" && call.path === path);

const card = (book: PaperBook) =>
  screen.findByRole("region", { name: `${book.first_paper} – ${book.last_paper}` });

describe("the paper books", () => {
  it("shows each book with its holder, what is missing, and where it stands with the open box", async () => {
    books(COLLECTOR, [THEIRS, MINE]);
    renderApp("/treasury/paper-books");

    const mine = await card(MINE);
    expect(within(mine).getByText(t("paperBook.unmatched"))).toBeInTheDocument();
    expect(within(mine).getByText(t("paperBook.standsUnmatched"))).toBeInTheDocument();
    expect(within(mine).getByText("B-0002")).toBeInTheDocument();
    expect(within(mine).getByText(ADMIN.full_name)).toBeInTheDocument();
    // The holder keeps it: matches it and records a spoiled leaf.
    expect(within(mine).getByRole("button", { name: t("paperBook.match") })).toBeInTheDocument();
    expect(within(mine).getByRole("button", { name: t("paperBook.void") })).toBeInTheDocument();

    // Another collector's book is read, not kept; and a collector hands none out.
    const theirs = await card(THEIRS);
    expect(within(theirs).getByText(t("paperBook.matched"))).toBeInTheDocument();
    expect(within(theirs).queryByRole("button", { name: t("paperBook.match") })).toBeNull();
    expect(screen.queryByRole("heading", { name: t("paperBook.handOut") })).toBeNull();
  });

  it("says so when no book was handed out, and a finished book asks nothing", async () => {
    const server = books(COLLECTOR, []);
    const { unmount } = renderApp("/treasury/paper-books");
    expect(await screen.findByText(t("paperBook.none"))).toBeInTheDocument();
    unmount();

    serveList(server, BOOKS, [{ ...MINE, finished: true, matched_now: false, missing: [] }]);
    renderApp("/treasury/paper-books");
    const done = await card(MINE);
    expect(within(done).getByText(t("paperBook.finished"))).toBeInTheDocument();
    expect(within(done).queryByRole("button", { name: t("paperBook.match") })).toBeNull();
  });

  it("matches a book by its last leaf used, and shows why the server refused", async () => {
    let now = MINE;
    const server = books(COLLECTOR, () => [now]);
    const word = "أوراق من الدفتر لم تُرحَّل ولم تُسجَّل ملغاة: B-0002.";
    let refuse = true;
    server.on("POST", `${BOOKS}4/match/`, () => {
      if (refuse) return apiError(409, "PAPERS_MISSING", word);
      now = { ...MINE, missing: [], matched_now: true, last_used: "B-0003" };
      return json(now);
    });
    const user = userEvent.setup();
    renderApp("/treasury/paper-books");

    await user.click(within(await card(MINE)).getByRole("button", { name: t("paperBook.match") }));
    const dialog = await screen.findByRole("dialog");
    // The last leaf posted or voided is offered; the clerk reads it against the book.
    expect(within(dialog).getByLabelText(t("paperBook.lastUsed"))).toHaveValue("B-0003");
    await user.click(within(dialog).getByRole("button", { name: t("paperBook.match") }));
    expect(await within(dialog).findByText(word)).toBeInTheDocument();

    refuse = false;
    await user.click(within(dialog).getByRole("button", { name: t("paperBook.match") }));
    expect(await within(await card(MINE)).findByText(t("paperBook.matched"))).toBeInTheDocument();
    const sent = posted(server, `${BOOKS}4/match/`);
    expect(sent).toHaveLength(2);
    expect(sent[0]?.body).toMatchObject({ last_used: "B-0003" });
    // The same act sent again carries the same key.
    expect((sent[1]?.body as { attempt_key: string }).attempt_key).toBe(
      (sent[0]?.body as { attempt_key: string }).attempt_key,
    );
  });

  it("records a spoiled leaf only with its number and its reason", async () => {
    const server = books(COLLECTOR, [MINE]);
    server.on("POST", `${BOOKS}voids/`, () => json({ ...MINE, void: 1, missing: [] }));
    const user = userEvent.setup();
    renderApp("/treasury/paper-books");

    await user.click(within(await card(MINE)).getByRole("button", { name: t("paperBook.void") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("paperBook.void") }));
    expect(within(dialog).getAllByText(t("field.required"))).toHaveLength(2);
    expect(posted(server, `${BOOKS}voids/`)).toHaveLength(0);

    await user.type(within(dialog).getByLabelText(t("paperBook.voidPaper")), "B-0002");
    await user.type(within(dialog).getByLabelText(t("paperBook.voidReason")), "تمزقت الورقة");
    await user.click(within(dialog).getByRole("button", { name: t("paperBook.void") }));

    await screen.findByRole("region", { name: "B-0001 – B-0010" });
    expect(posted(server, `${BOOKS}voids/`)[0]?.body).toMatchObject({
      paper_number: "B-0002",
      reason: "تمزقت الورقة",
    });
  });

  it("lets the finance manager hand a book to a collector, and keep any book", async () => {
    const server = books(FINANCE, [THEIRS]);
    server.on("POST", BOOKS, () => json(MINE, 201));
    const user = userEvent.setup();
    renderApp("/treasury/paper-books");

    // Not the holder, but the finance manager answers for every book.
    expect(
      within(await card(THEIRS)).getByRole("button", { name: t("paperBook.match") }),
    ).toBeInTheDocument();

    const form = await screen.findByRole("region", { name: t("paperBook.handOut") });
    await user.click(within(form).getByRole("button", { name: t("paperBook.handOutSubmit") }));
    expect(within(form).getAllByText(t("field.required"))).toHaveLength(3);
    expect(posted(server, BOOKS)).toHaveLength(0);

    await user.selectOptions(
      await within(form).findByRole("combobox", { name: t("paperBook.holder") }),
      await within(form).findByRole("option", { name: "محصّلة أخرى" }),
    );
    await user.type(within(form).getByLabelText(t("paperBook.first")), "B-0001");
    await user.type(within(form).getByLabelText(t("paperBook.last")), "B-0010");
    await user.click(within(form).getByRole("button", { name: t("paperBook.handOutSubmit") }));

    expect(await within(form).findByText(t("paperBook.handedOut"))).toBeInTheDocument();
    expect(posted(server, BOOKS)[0]?.body).toMatchObject({
      holder_id: 77,
      first_paper: "B-0001",
      last_paper: "B-0010",
    });
  });
});

describe("closing the box while a paper book waits", () => {
  it("names the books that are not matched, and whose they are, before the count", async () => {
    const server = books(KEEPER, [THEIRS, MINE]);
    server.on("GET", "/treasury/sessions/8/", () => json(OPEN_SESSION));
    server.on("GET", "/treasury/currencies/", () => json(CURRENCIES));
    renderApp("/treasury/sessions/8/close");

    const notice = await screen.findByText(new RegExp(t("cash.closeWaitsOnBooks")));
    // The book already matched for this box is not named.
    expect(notice).toHaveTextContent(`B-0001 – B-0010 (${ADMIN.full_name})`);
    expect(notice).not.toHaveTextContent("C-01");
    expect(within(notice).getByRole("link", { name: t("paperBook.title") })).toHaveAttribute(
      "href",
      "/treasury/paper-books",
    );
  });
});
