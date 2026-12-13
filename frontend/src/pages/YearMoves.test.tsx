import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const CHIEF = ["accounts.browse", "grants.request", "grants.decide", "college.manage"];

const YEAR = {
  id: 5,
  start_year: 2026,
  name: "2026-2027",
  status: "open",
  status_label: "مفتوح",
  opened_at: "2026-08-01T08:00:00Z",
  studied: true,
  not_studied_reason: "",
  close_reference: "",
  closed_at: null,
  terms: [],
  registration_fee: [
    { currency: "SDG", amount: "100000.00" },
    { currency: "USD", amount: "100.00" },
  ],
  withdrawal_fee: { before: [], after: [] },
  exam_fee: [],
  certificate_fees: [],
};
const CLOSED = {
  ...YEAR,
  status: "closed",
  status_label: "مغلق",
  close_reference: "محضر المجلس 7",
  closed_at: "2027-08-01T08:00:00Z",
};

function row(n: number, extra: Record<string, unknown> = {}) {
  return {
    enrollment_id: n,
    student: { id: n, system_no: `IT-0000${n}`, name_ar: `طالب ${n}` },
    department: "IT",
    program: "علوم الحاسوب",
    from_semester: 1,
    to_semester: 2,
    excluded: "",
    reason: "",
    registration: null,
    ...extra,
  };
}

const PREVIEW = {
  year_id: 5,
  year_name: "2026-2027",
  moves: [row(1), row(2)],
  excluded: [row(3, { excluded: "ENROLLMENT_NOT_ACTIVE", reason: "الطالب مجمَّد." })],
  already: 4,
};

const CLOSE = {
  year: { id: 5, name: "2026-2027", status: "open", status_label: "مفتوح" },
  open_permits: [],
  pending_review: [
    {
      id: 9,
      enrollment_id: 1,
      student: { id: 1, system_no: "IT-00001", university_no: "", name_ar: "طالب 1" },
      department: "IT",
      half: 1,
      semester_no: 3,
    },
  ],
  paid_ahead: [],
  to_suspend: [],
};

/** Registered in both terms and paid nothing of the year: the close suspends them. */
const TO_SUSPEND = {
  enrollment_id: 7,
  student: { id: 3, system_no: "IT-00003", university_no: "", name_ar: "طالب 3" },
  department: "IT",
  currency: "SDG",
  year_net: "700000.00",
};

const OPEN_PERMIT = {
  id: 21,
  number: 104,
  student: { id: 2, system_no: "IT-00002", university_no: "", name_ar: "طالب 2" },
  department: "IT",
  currency: "SDG",
  total: "350000.00",
  expires_on: "2026-09-30",
  state: "expired",
};

function college(years: unknown[] = [YEAR]): FakeServer {
  const server = serverFor(CHIEF);
  server.on("GET", "/college/years/", () => json(years));
  return server;
}

describe("the year's page", () => {
  it("offers the promotion and the close while the year is open", async () => {
    college();
    renderApp("/college/years/5");

    const actions = await screen.findByRole("region", { name: t("year.actions") });
    expect(within(actions).getByRole("link", { name: t("promotion.title") })).toHaveAttribute(
      "href",
      "/college/years/5/promotion",
    );
    expect(within(actions).getByRole("link", { name: t("close.title") })).toHaveAttribute(
      "href",
      "/college/years/5/close",
    );
  });

  it("shows a closed year's reference and offers neither", async () => {
    college([CLOSED]);
    renderApp("/college/years/5");

    expect(await screen.findByText(/محضر المجلس 7/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: t("year.actions") })).not.toBeInTheDocument();
  });

  it.each(["/college/years/5/promotion", "/college/years/5/close"])(
    "sends anyone but the chief registrar home from %s",
    async (route) => {
      serverFor(["students.write"]);
      renderApp(route);

      expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    },
  );
});

describe("moving the year on", () => {
  it("lists who moves and who stays with the reason, before anything changes", async () => {
    const server = college();
    server.on("GET", "/college/years/5/promotion/", () => json(PREVIEW));
    renderApp("/college/years/5/promotion");

    const moves = await screen.findByRole("list", { name: `${t("promotion.moves")}: 2` });
    expect(within(moves).getAllByRole("listitem")).toHaveLength(2);
    expect(within(moves).getByText(/طالب 1/)).toBeInTheDocument();
    const stays = screen.getByRole("list", { name: `${t("promotion.excluded")}: 1` });
    expect(within(stays).getByText("الطالب مجمَّد.")).toBeInTheDocument();
    expect(screen.getByText(`${t("promotion.already")}:`, { exact: false })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/promotion/")).toHaveLength(0);
  });

  it("moves them once confirmed and shows who moved", async () => {
    const user = userEvent.setup();
    const server = college();
    server.on("GET", "/college/years/5/promotion/", () => json(PREVIEW));
    server.on("POST", "/college/years/5/promotion/", () =>
      json({ ...PREVIEW, moves: [row(1), row(2)], already: 4 }),
    );
    renderApp("/college/years/5/promotion");

    await user.click(await screen.findByRole("button", { name: t("promotion.submit") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("promotion.submit") }));

    expect(await screen.findByText(t("promotion.done"))).toBeInTheDocument();
    expect(screen.getByRole("list", { name: `${t("promotion.moved")}: 2` })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/promotion/")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: t("promotion.submit") })).not.toBeInTheDocument();
  });

  it("says so when no one is left to move, and offers nothing to send", async () => {
    const server = college();
    server.on("GET", "/college/years/5/promotion/", () =>
      json({ ...PREVIEW, moves: [], excluded: [] }),
    );
    renderApp("/college/years/5/promotion");

    expect(await screen.findByText(t("promotion.nothing"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("promotion.submit") })).not.toBeInTheDocument();
  });

  it("keeps the server's refusal in the dialog", async () => {
    const user = userEvent.setup();
    const server = college();
    server.on("GET", "/college/years/5/promotion/", () => json(PREVIEW));
    server.on("POST", "/college/years/5/promotion/", () =>
      apiError(409, "YEAR_CLOSED", "العام مغلق."),
    );
    renderApp("/college/years/5/promotion");

    await user.click(await screen.findByRole("button", { name: t("promotion.submit") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("promotion.submit") }));

    expect(await within(dialog).findByText("العام مغلق.")).toBeInTheDocument();
  });
});

describe("closing the year", () => {
  it("shows what stops the close, and no form while permits are open", async () => {
    const server = college();
    server.on("GET", "/college/years/5/close/", () =>
      json({ ...CLOSE, open_permits: [OPEN_PERMIT] }),
    );
    renderApp("/college/years/5/close");

    const permits = await screen.findByRole("list", { name: `${t("close.openPermits")}: 1` });
    expect(within(permits).getByRole("link", { name: /104/ })).toHaveAttribute(
      "href",
      "/permits/21",
    );
    expect(within(permits).getByText(t("permit.expired"))).toBeInTheDocument();
    expect(screen.getByText(t("close.blocked"))).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: t("close.reference") })).not.toBeInTheDocument();
  });

  it("asks for the reference before it asks to confirm", async () => {
    const user = userEvent.setup();
    const server = college();
    server.on("GET", "/college/years/5/close/", () => json(CLOSE));
    renderApp("/college/years/5/close");

    await user.click(await screen.findByRole("button", { name: t("close.submit") }));

    expect(screen.getByRole("textbox", { name: t("close.reference") })).toHaveAccessibleDescription(
      new RegExp(t("field.required")),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes on the reference once confirmed, and says so on the year's page", async () => {
    const user = userEvent.setup();
    let closed = false;
    const server = serverFor(CHIEF);
    server.on("GET", "/college/years/", () => json([closed ? CLOSED : YEAR]));
    server.on("GET", "/college/years/5/close/", () => json(CLOSE));
    server.on("POST", "/college/years/5/close/", () => {
      closed = true;
      return json(CLOSE);
    });
    renderApp("/college/years/5/close");

    expect(
      await screen.findByRole("list", { name: `${t("close.pendingReview")}: 1` }),
    ).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: t("close.reference") }), "محضر المجلس 7");
    await user.click(screen.getByRole("button", { name: t("close.submit") }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).not.toHaveTextContent(t("close.confirmSuspend"));
    await user.click(within(dialog).getByRole("button", { name: t("close.submit") }));

    expect(await screen.findByText(t("year.closedDone"))).toBeInTheDocument();
    expect(screen.queryByText(t("year.closedSuspended"))).not.toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/close/")[0]?.body).toEqual({
      reference: "محضر المجلس 7",
    });
    await waitFor(() => expect(screen.getByText(t("year.closed"))).toBeInTheDocument());
  });

  it("names who the close suspends, warns before, and says so after", async () => {
    const user = userEvent.setup();
    let closed = false;
    const server = serverFor(CHIEF);
    server.on("GET", "/college/years/", () => json([closed ? CLOSED : YEAR]));
    server.on("GET", "/college/years/5/close/", () => json({ ...CLOSE, to_suspend: [TO_SUSPEND] }));
    server.on("POST", "/college/years/5/close/", () => {
      closed = true;
      return json({ ...CLOSE, to_suspend: [TO_SUSPEND] });
    });
    renderApp("/college/years/5/close");

    const listed = await screen.findByRole("list", { name: `${t("close.toSuspend")}: 1` });
    expect(within(listed).getByRole("link", { name: "طالب 3" })).toHaveAttribute(
      "href",
      "/students/3",
    );
    expect(listed).toHaveTextContent("IT-00003");
    expect(listed).toHaveTextContent("700,000 ج.س");
    expect(screen.getByText(t("close.toSuspendNote"))).toBeInTheDocument();
    // They do not stop the close.
    await user.type(screen.getByRole("textbox", { name: t("close.reference") }), "محضر المجلس 7");
    await user.click(screen.getByRole("button", { name: t("close.submit") }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(t("close.confirmSuspend"));
    await user.click(within(dialog).getByRole("button", { name: t("close.submit") }));

    expect(await screen.findByText(t("year.closedSuspended"))).toBeInTheDocument();
    expect(screen.getByText(t("year.closedDone"))).toBeInTheDocument();
  });

  it("shows a refusal in the dialog and what stops the close now", async () => {
    const user = userEvent.setup();
    let permits: unknown[] = [];
    const server = college();
    server.on("GET", "/college/years/5/close/", () => json({ ...CLOSE, open_permits: permits }));
    server.on("POST", "/college/years/5/close/", () => {
      permits = [OPEN_PERMIT];
      return apiError(409, "OPEN_PERMITS", "لا يُقفل العام وفيه أذونات صادرة لم تُحصَّل (1).");
    });
    renderApp("/college/years/5/close");

    await user.type(
      await screen.findByRole("textbox", { name: t("close.reference") }),
      "محضر المجلس 7",
    );
    await user.click(screen.getByRole("button", { name: t("close.submit") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("close.submit") }));

    expect(await within(dialog).findByText(/أذونات صادرة لم تُحصَّل/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: t("common.cancel") }));
    expect(await screen.findByText(t("close.blocked"))).toBeInTheDocument();
  });
});
