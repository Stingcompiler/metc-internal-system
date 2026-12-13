import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const CHIEF = ["college.manage", "students.read"];
const PATH = "/college/years/6/promotion-between/";
const PAGE = "/college/years/6/promotion-between";

const YEAR = {
  id: 6,
  start_year: 2027,
  name: "2027-2028",
  status: "open",
  status_label: "مفتوح",
  opened_at: "2027-08-01T08:00:00Z",
  studied: true,
  not_studied_reason: "",
  close_reference: "",
  closed_at: null,
  terms: [],
  registration_fee: [],
  withdrawal_fee: { before: [], after: [] },
  exam_fee: [],
  certificate_fees: [],
};

function row(n: number, from: number, extra: Record<string, unknown> = {}) {
  return {
    enrollment_id: n,
    student: { id: n, system_no: `IT-0000${n}`, name_ar: `طالب ${n}` },
    department: "IT",
    program: "علوم الحاسوب",
    from_semester: from,
    to_semester: from + 1,
    repeat_semester: from - 1,
    excluded: "",
    reason: "",
    registration: null,
    ...extra,
  };
}

function registered(semester: number, decision: [string, string]) {
  return {
    id: 100 + semester,
    level_no: Math.ceil(semester / 2),
    semester_no: semester,
    kind: "regular",
    kind_label: "عادي",
    academic_decision: decision[0],
    academic_decision_label: decision[1],
    payment_status: "not_registered",
    payment_status_label: "لم يسجّل",
    created_at: "2027-09-01T08:00:00Z",
  };
}

const LAST = row(4, 8, { excluded: "LAST_SEMESTER", reason: "بلغ آخر فصل في البرنامج (8)." });
const FROZEN = row(5, 2, { excluded: "FROZEN", reason: "مجمَّد في الفصل الثاني." });

const PREVIEW = {
  year_id: 6,
  year_name: "2027-2028",
  source_year_name: "2026-2027",
  mode: "",
  moves: [row(1, 2), row(2, 4)],
  repeats: [],
  suspended: [],
  excluded: [LAST, FROZEN],
  already: 3,
};

function college(): FakeServer {
  const server = serverFor(CHIEF);
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", PATH, () => json(PREVIEW));
  return server;
}

async function choose(mode: "between.direct" | "between.review") {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("radio", { name: new RegExp(t(mode)) }));
  return user;
}

async function confirm(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: t("between.submit") }));
  const dialog = await screen.findByRole("dialog");
  return dialog;
}

describe("moving last year's students into the year", () => {
  it("is offered from the open year's page", async () => {
    college();
    renderApp("/college/years/6");

    const actions = await screen.findByRole("region", { name: t("year.actions") });
    expect(within(actions).getByRole("link", { name: t("between.title") })).toHaveAttribute(
      "href",
      PAGE,
    );
  });

  it("sends anyone but the chief registrar home", async () => {
    const server = serverFor(["students.write"]);
    renderApp(PAGE);

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(server.callsTo("GET", PATH)).toHaveLength(0);
  });

  it("lists who can move to which semester and who stays and why, sending nothing", async () => {
    const server = college();
    renderApp(PAGE);

    const moves = await screen.findByRole("list", { name: `${t("between.moves")}: 2` });
    expect(within(moves).getAllByRole("listitem")[1]).toHaveTextContent(
      `طالب 2 · IT-00002 · IT · علوم الحاسوب${t("promotion.semester")} 4${t("between.goOn")} 5`,
    );
    const stays = screen.getByRole("list", { name: `${t("between.excluded")}: 2` });
    expect(within(stays).getByText("مجمَّد في الفصل الثاني.")).toBeInTheDocument();
    expect(screen.getByText(`${t("between.already")}:`, { exact: false })).toHaveTextContent("3");
    expect(screen.getByText("2026-2027")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(server.callsTo("POST", PATH)).toHaveLength(0);
  });

  it("asks for the way before the confirmation", async () => {
    const user = userEvent.setup();
    const server = college();
    renderApp(PAGE);

    await user.click(await screen.findByRole("button", { name: t("between.submit") }));

    expect(screen.getByText(t("between.modeRequired"))).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(server.callsTo("POST", PATH)).toHaveLength(0);
  });

  it("moves everyone directly once confirmed, awaiting the review", async () => {
    const server = college();
    const pending: [string, string] = ["pending_review", "بانتظار المراجعة"];
    server.on("POST", PATH, () =>
      json({
        ...PREVIEW,
        mode: "direct",
        moves: [
          row(1, 2, { registration: registered(3, pending) }),
          row(2, 4, { registration: registered(5, pending) }),
        ],
      }),
    );
    renderApp(PAGE);

    const user = await choose("between.direct");
    const dialog = await confirm(user);
    expect(dialog).toHaveTextContent(t("between.confirmDirect"));
    expect(within(dialog).getByText(t("between.summaryMoving")).nextSibling).toHaveTextContent(
      "2",
    );
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    expect(await screen.findByText(t("between.done"))).toBeInTheDocument();
    expect(server.callsTo("POST", PATH).map((call) => call.body)).toEqual([
      { mode: "direct", reference: "", repeat: [], suspended: [] },
    ]);
    const moved = screen.getByRole("list", { name: `${t("between.moved")}: 2` });
    const second = within(moved).getAllByRole("listitem")[1]!;
    expect(second).toHaveTextContent(`${t("between.registered")} 5`);
    // The decision is a state from the guide: worded there, and coloured there.
    expect(within(second).getByText(t("registration.pending_review"))).toHaveAttribute(
      "data-tone",
      "warning",
    );
    expect(screen.getByText(`${t("between.already")}:`, { exact: false })).toHaveTextContent("3");
    expect(screen.queryByRole("button", { name: t("between.submit") })).not.toBeInTheDocument();
  });

  it("asks for the list's reference before reviewing first", async () => {
    const server = college();
    renderApp(PAGE);

    const user = await choose("between.review");
    await user.click(screen.getByRole("button", { name: t("between.submit") }));

    expect(screen.getByRole("textbox", { name: t("between.reference") })).toHaveAccessibleDescription(
      new RegExp(t("between.referenceRequired")),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(server.callsTo("POST", PATH)).toHaveLength(0);
  });

  it("names the repeaters and the suspended from the list, and moves the rest approved", async () => {
    const server = college();
    server.on("POST", PATH, () =>
      json({
        ...PREVIEW,
        mode: "review_first",
        moves: [row(1, 2, { registration: registered(3, ["approved", "معتمد"]) })],
        repeats: [row(2, 4, { registration: registered(3, ["repeat", "معيد"]) })],
        suspended: [LAST],
        excluded: [FROZEN],
      }),
    );
    renderApp(PAGE);

    const user = await choose("between.review");
    await user.type(screen.getByRole("textbox", { name: t("between.reference") }), "كشف 2027/3");
    const second = screen.getByRole("combobox", { name: `${t("between.choice")}: طالب 2` });
    expect(within(second).getByRole("option", { name: `${t("between.goOn")} 5` })).toBeInTheDocument();
    expect(
      within(second).getByRole("option", { name: `${t("between.repeat")} 3` }),
    ).toBeInTheDocument();
    await user.selectOptions(second, "repeat");
    const last = screen.getByRole("combobox", { name: `${t("between.choice")}: طالب 4` });
    expect(within(last).getByRole("option", { name: t("between.stay") })).toBeInTheDocument();
    await user.selectOptions(last, "suspend");
    expect(
      screen.queryByRole("combobox", { name: `${t("between.choice")}: طالب 5` }),
    ).not.toBeInTheDocument();

    const dialog = await confirm(user);
    expect(dialog).toHaveTextContent(t("between.confirmReview"));
    for (const [label, count] of [
      ["between.summaryMoving", "1"],
      ["between.summaryRepeating", "1"],
      ["between.summarySuspended", "1"],
    ] as const) {
      expect(within(dialog).getByText(t(label)).nextSibling).toHaveTextContent(count);
    }
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    expect(await screen.findByText(t("between.done"))).toBeInTheDocument();
    expect(server.callsTo("POST", PATH).map((call) => call.body)).toEqual([
      { mode: "review_first", reference: "كشف 2027/3", repeat: [2], suspended: [4] },
    ]);
    const repeated = screen.getByRole("list", { name: `${t("between.repeated")}: 1` });
    expect(repeated).toHaveTextContent(`${t("between.registered")} 3`);
    expect(within(repeated).getByText(t("registration.repeat"))).toHaveAttribute(
      "data-tone",
      "info",
    );
    expect(
      within(screen.getByRole("list", { name: `${t("between.suspended")}: 1` })).getByText(
        /طالب 4/,
      ),
    ).toBeInTheDocument();
  });

  it("leaves a student at the program's end for review unless the list names them", async () => {
    const server = college();
    server.on("POST", PATH, () => json({ ...PREVIEW, mode: "review_first" }));
    renderApp(PAGE);

    const user = await choose("between.review");
    await user.type(screen.getByRole("textbox", { name: t("between.reference") }), " كشف 3 ");
    const dialog = await confirm(user);
    expect(within(dialog).getByText(t("between.summaryMoving")).nextSibling).toHaveTextContent(
      "2",
    );
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    await screen.findByText(t("between.done"));
    expect(server.callsTo("POST", PATH).map((call) => call.body)).toEqual([
      { mode: "review_first", reference: "كشف 3", repeat: [], suspended: [] },
    ]);
  });

  it("sends no list when the way goes back to direct", async () => {
    const server = college();
    server.on("POST", PATH, () => json({ ...PREVIEW, mode: "direct" }));
    renderApp(PAGE);

    const user = await choose("between.review");
    await user.type(screen.getByRole("textbox", { name: t("between.reference") }), "كشف 3");
    await user.selectOptions(
      screen.getByRole("combobox", { name: `${t("between.choice")}: طالب 1` }),
      "suspend",
    );
    await user.click(screen.getByRole("radio", { name: new RegExp(t("between.direct")) }));
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    const dialog = await confirm(user);
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    await screen.findByText(t("between.done"));
    expect(server.callsTo("POST", PATH).map((call) => call.body)).toEqual([
      { mode: "direct", reference: "", repeat: [], suspended: [] },
    ]);
  });

  it("puts the server's word on the reference under the field", async () => {
    const server = college();
    server.on("POST", PATH, () =>
      apiError(400, "VALIDATION", "تحقق من الحقول.", { reference: ["المرجع طويل."] }),
    );
    renderApp(PAGE);

    const user = await choose("between.review");
    await user.type(screen.getByRole("textbox", { name: t("between.reference") }), "كشف");
    const dialog = await confirm(user);
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    expect(
      await screen.findByRole("textbox", { name: t("between.reference") }),
    ).toHaveAccessibleDescription(/المرجع طويل\./);
    expect(within(dialog).queryByText("تحقق من الحقول.")).not.toBeInTheDocument();
  });

  it("keeps the server's refusal in the dialog", async () => {
    const server = college();
    server.on("POST", PATH, () => apiError(409, "YEAR_CLOSED", "العام مغلق."));
    renderApp(PAGE);

    const user = await choose("between.direct");
    const dialog = await confirm(user);
    await user.click(within(dialog).getByRole("button", { name: t("between.submit") }));

    expect(await within(dialog).findByText("العام مغلق.")).toBeInTheDocument();
  });

  it("says why there is nothing to move when no year comes before", async () => {
    const server = serverFor(CHIEF);
    server.on("GET", "/college/years/", () => json([YEAR]));
    server.on("GET", PATH, () =>
      apiError(409, "PREVIOUS_YEAR_NOT_FOUND", "لا عام قبل 2027-2028 يُرحَّل منه الطلاب."),
    );
    renderApp(PAGE);

    expect(
      await screen.findByText("لا عام قبل 2027-2028 يُرحَّل منه الطلاب."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("between.submit") })).not.toBeInTheDocument();
  });

  it("offers nothing to send when no one is left to move, and still says who stays", async () => {
    const server = college();
    server.on("GET", PATH, () => json({ ...PREVIEW, moves: [], excluded: [FROZEN] }));
    renderApp(PAGE);

    expect(await screen.findByText(t("between.nothing"))).toBeInTheDocument();
    expect(screen.getByRole("list", { name: `${t("between.excluded")}: 1` })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("between.submit") })).not.toBeInTheDocument();
  });

  it("still offers the review when the only students left reached the program's end", async () => {
    const server = college();
    server.on("GET", PATH, () => json({ ...PREVIEW, moves: [], excluded: [LAST] }));
    renderApp(PAGE);

    expect(await screen.findByRole("button", { name: t("between.submit") })).toBeInTheDocument();
    expect(screen.queryByText(t("between.nothing"))).not.toBeInTheDocument();
  });
});
