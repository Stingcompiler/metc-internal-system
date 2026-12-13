import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const CHIEF = ["college.manage", "students.read"];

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
  registration_fee: [],
  withdrawal_fee: { before: [], after: [] },
  exam_fee: [],
  certificate_fees: [],
};

function registration(n: number, currency = "USD") {
  return {
    id: 100 + n,
    enrollment_id: n,
    student: { id: n, system_no: `IT-0000${n}`, university_no: "", name_ar: `طالب ${n}` },
    department: "IT",
    currency,
    semester_no: 3,
    kind: "first",
    kind_label: "أول",
  };
}

const PREVIEW = {
  year: { id: 5, name: "2026-2027" },
  semester_no: 3,
  half: 1,
  batch: null,
  to_issue: [
    { registration: registration(1), due: "350.00", credit: "0.00", reason: "", note: "" },
    { registration: registration(2), due: "250.00", credit: "100.00", reason: "", note: "" },
  ],
  excluded: [
    {
      registration: registration(3),
      due: "0.00",
      credit: "0.00",
      reason: "NOTHING_DUE",
      note: "لا متبقٍّ على الطالب في هذا الفصل.",
    },
  ],
};

const SUMMARY = {
  id: 9,
  year: { id: 5, name: "2026-2027" },
  semester_no: 3,
  half: 1,
  expires_on: "2026-10-01",
  status: "done",
  status_label: "مكتمل",
  started_by: { id: 1, full_name: "كبير المسجلين" },
  started_at: "2026-09-20T08:00:00Z",
  finished_at: "2026-09-20T08:01:00Z",
  issued: 2,
  excluded: 1,
  waiting: 0,
};

const REPORT = {
  ...SUMMARY,
  rows: [
    {
      registration: registration(1),
      outcome: "issued",
      outcome_label: "صدر",
      reason: "",
      note: "",
      permit: { id: 41, number: 301, currency: "USD", total: "350.00" },
    },
    {
      registration: registration(2),
      outcome: "issued",
      outcome_label: "صدر",
      reason: "",
      note: "",
      permit: { id: 42, number: 302, currency: "USD", total: "250.00" },
    },
    {
      registration: registration(3),
      outcome: "excluded",
      outcome_label: "استُبعد",
      reason: "NOTHING_DUE",
      note: "لا متبقٍّ على الطالب في هذا الفصل.",
      permit: null,
    },
  ],
};

const RUNNING = {
  ...REPORT,
  status: "running",
  status_label: "جارٍ",
  finished_at: null,
  issued: 1,
  waiting: 2,
  rows: REPORT.rows.slice(0, 1),
};

const PREVIEW_PATH = "/permits/batches/preview/?year=5&semester_no=3";

function chief(batches: unknown[] = []): FakeServer {
  const server = serverFor(CHIEF);
  server.on("GET", "/college/years/", () => json([YEAR]));
  server.on("GET", "/permits/batches/?year=5", () => json(batches));
  server.on("GET", PREVIEW_PATH, () => json(PREVIEW));
  server.on("GET", "/permits/batches/9/", () => json(REPORT));
  return server;
}

const issuing = (server: FakeServer) => server.callsTo("POST", "/permits/batches/");

async function chooseSemester(user: ReturnType<typeof userEvent.setup>, n = "3") {
  await user.selectOptions(
    await screen.findByLabelText(t("batch.semester"), { selector: "select" }),
    n,
  );
}

describe("the semester's permit batch", () => {
  it("is offered from the open year's page", async () => {
    chief();
    renderApp("/college/years/5");

    const actions = await screen.findByRole("region", { name: t("year.actions") });
    expect(within(actions).getByRole("link", { name: t("batch.title") })).toHaveAttribute(
      "href",
      "/college/years/5/permit-batches",
    );
  });

  it("lists the year's batches with their state and counts, and previews nothing unasked", async () => {
    const server = chief([SUMMARY, { ...SUMMARY, id: 8, semester_no: 1, status: "running" }]);
    renderApp("/college/years/5/permit-batches");

    const started = await screen.findByRole("list", { name: t("batch.started") });
    const rows = within(started).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByRole("link")).toHaveAttribute(
      "href",
      "/college/years/5/permit-batches/9",
    );
    expect(rows[0]).toHaveTextContent(t("batch.done"));
    expect(rows[0]).toHaveTextContent(`${t("batch.issuedRows")}: 2`);
    expect(rows[0]).toHaveTextContent(`${t("batch.excludedCount")}: 1`);
    expect(rows[1]).toHaveTextContent(t("batch.running"));
    expect(server.callsTo("GET", PREVIEW_PATH)).toHaveLength(0);
  });

  it("says when the year has no batch yet", async () => {
    chief();
    renderApp("/college/years/5/permit-batches");

    expect(await screen.findByText(t("batch.none"))).toBeInTheDocument();
  });

  it("previews who is issued what and who is left out and why, sending nothing", async () => {
    const server = chief();
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches");
    await chooseSemester(user);

    const toIssue = await screen.findByRole("list", { name: new RegExp(`^${t("batch.toIssue")}`) });
    const [first, second] = within(toIssue).getAllByRole("listitem");
    expect(first).toHaveTextContent("طالب 1");
    expect(first).toHaveTextContent(`${t("batch.amount")}: 350 دولار`);
    expect(first).not.toHaveTextContent(t("batch.credit"));
    expect(second).toHaveTextContent(`${t("batch.amount")}: 250 دولار`);
    expect(second).toHaveTextContent(`${t("batch.credit")}: 100 دولار`);
    const left = screen.getByRole("list", { name: new RegExp(`^${t("batch.excluded")}`) });
    expect(left).toHaveTextContent("طالب 3");
    expect(left).toHaveTextContent("لا متبقٍّ على الطالب في هذا الفصل.");
    expect(screen.getByRole("heading", { name: new RegExp(`^${t("batch.toIssue")}`) })).toHaveTextContent(
      "2",
    );
    expect(issuing(server)).toHaveLength(0);
  });

  it("previews only a semester a program has", async () => {
    const server = chief();
    renderApp("/college/years/5/permit-batches?semester=11");

    expect(await screen.findByText(t("batch.none"))).toBeInTheDocument();
    expect(screen.getByLabelText(t("batch.semester"), { selector: "select" })).toHaveValue("");
    expect(server.calls.filter((call) => call.path.startsWith("/permits/batches/preview/"))).toHaveLength(0);
  });

  it("issues on confirmation with one key and the day chosen, then shows the report", async () => {
    const server = chief();
    server.on("POST", "/permits/batches/", () => json(REPORT, 201));
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches?semester=3");

    const expires = await screen.findByLabelText(t("batch.expiresOn"));
    expect(expires).toHaveValue(dayAfter(7));
    await user.clear(expires);
    await user.type(expires, dayAfter(10));
    await user.click(screen.getByRole("button", { name: t("batch.submit") }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(t("batch.confirm"));
    expect(issuing(server)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: t("batch.submit") }));

    expect(await screen.findByText(t("batch.issuedDone"))).toBeInTheDocument();
    const [sent] = issuing(server);
    expect(sent?.body).toEqual({
      year_id: 5,
      semester_no: 3,
      expires_on: dayAfter(10),
      attempt_key: expect.stringMatching(/^[A-Za-z0-9_-]{16,80}$/) as unknown,
    });
    const issued = screen.getByRole("list", { name: new RegExp(`^${t("batch.issuedRows")}`) });
    const permits = within(issued).getAllByRole("link");
    expect(permits.map((link) => link.getAttribute("href"))).toEqual(["/permits/41", "/permits/42"]);
    expect(issued).toHaveTextContent("350 دولار");
    const left = screen.getByRole("list", { name: new RegExp(`^${t("batch.excluded")}`) });
    expect(left).toHaveTextContent("لا متبقٍّ على الطالب في هذا الفصل.");
    expect(screen.getByRole("region", { name: t("batch.details") })).toHaveTextContent(t("batch.done"));
  });

  it("asks for the last day before confirming", async () => {
    const server = chief();
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches?semester=3");

    await user.clear(await screen.findByLabelText(t("batch.expiresOn")));
    await user.click(screen.getByRole("button", { name: t("batch.submit") }));

    expect(await screen.findByText(t("field.required"))).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(issuing(server)).toHaveLength(0);
  });

  it("checks a lost answer with the same command instead of starting a second batch", async () => {
    const server = chief();
    let tries = 0;
    server.on("POST", "/permits/batches/", () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(REPORT, 201),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches?semester=3");

    await user.click(await screen.findByRole("button", { name: t("batch.submit") }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: t("batch.submit") }));

    expect(await screen.findByText(t("attempt.lost"))).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: t("batch.submit") })).toBeNull();
    expect(screen.getByLabelText(t("batch.expiresOn"))).toHaveAttribute("readonly");
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("batch.issuedDone"))).toBeInTheDocument();
    const [first, second] = issuing(server);
    expect(second?.body).toEqual(first?.body);
  });

  it("sends again with the same key after a refusal, with the day corrected", async () => {
    const server = chief();
    let tries = 0;
    server.on("POST", "/permits/batches/", () =>
      tries++ === 0
        ? apiError(400, "INVALID_INPUT", "تحقق من الحقول.", {
            expires_on: ["آخر يوم للتحصيل لا يسبق اليوم."],
          })
        : json(REPORT, 201),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches?semester=3");

    await user.click(await screen.findByRole("button", { name: t("batch.submit") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("batch.submit") }));
    expect(await within(dialog).findByText("تحقق من الحقول.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: t("common.cancel") }));
    expect(screen.getByText("آخر يوم للتحصيل لا يسبق اليوم.")).toBeInTheDocument();
    const expires = screen.getByLabelText(t("batch.expiresOn"));
    await user.clear(expires);
    await user.type(expires, dayAfter(3));
    await user.click(screen.getByRole("button", { name: t("batch.submit") }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: t("batch.submit") }),
    );

    expect(await screen.findByText(t("batch.issuedDone"))).toBeInTheDocument();
    const [first, second] = issuing(server).map((call) => call.body as Record<string, unknown>);
    expect(second?.attempt_key).toBe(first?.attempt_key);
    expect(second?.expires_on).toBe(dayAfter(3));
  });

  it("leads to the batch another start began meanwhile", async () => {
    const server = chief();
    server.on("POST", "/permits/batches/", () =>
      json(
        {
          code: "BATCH_EXISTS",
          message: "صدرت أذونات الفصل 3 من العام 2026-2027 جماعياً من قبل.",
          field_errors: {},
          current_state: { batch_id: 9, status: "done" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches?semester=3");

    await user.click(await screen.findByRole("button", { name: t("batch.submit") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("batch.submit") }));
    expect(await within(dialog).findByText(/جماعياً من قبل/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: t("common.cancel") }));

    await user.click(await screen.findByRole("link", { name: t("batch.openReport") }));
    expect(await screen.findByRole("heading", { level: 1, name: new RegExp(t("batch.report")) })).toBeInTheDocument();
    expect(issuing(server)).toHaveLength(1);
  });

  it("offers no second batch for a semester already started", async () => {
    const server = chief();
    server.on("GET", PREVIEW_PATH, () => json({ ...PREVIEW, batch: SUMMARY }));
    renderApp("/college/years/5/permit-batches?semester=3");

    expect(await screen.findByText(new RegExp(t("batch.exists")))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("batch.openReport") })).toHaveAttribute(
      "href",
      "/college/years/5/permit-batches/9",
    );
    expect(screen.queryByRole("button", { name: t("batch.submit") })).toBeNull();
    expect(screen.queryByRole("list", { name: new RegExp(`^${t("batch.toIssue")}`) })).toBeNull();
    expect(issuing(server)).toHaveLength(0);
  });

  it("starts no batch when nobody would be issued a permit", async () => {
    const server = chief();
    server.on("GET", PREVIEW_PATH, () => json({ ...PREVIEW, to_issue: [] }));
    renderApp("/college/years/5/permit-batches?semester=3");

    expect(await screen.findByText(t("batch.nothing"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("batch.submit") })).toBeNull();
    expect(issuing(server)).toHaveLength(0);
  });
});

describe("a batch's report", () => {
  it("resumes a batch that was cut off and shows it completed", async () => {
    const server = chief();
    // The server holds the batch done once it is resumed, as a later reading shows.
    let done = false;
    server.on("GET", "/permits/batches/9/", () => json(done ? REPORT : RUNNING));
    server.on("POST", "/permits/batches/9/resume/", () => {
      done = true;
      return json(REPORT);
    });
    const user = userEvent.setup();
    renderApp("/college/years/5/permit-batches/9");

    const details = await screen.findByRole("region", { name: t("batch.details") });
    expect(details).toHaveTextContent(t("batch.running"));
    expect(details).toHaveTextContent(`${t("batch.waiting")}2`);
    expect(screen.getByText(t("batch.cutOff"))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("batch.resume") }));

    expect(await screen.findByText(t("batch.resumed"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/permits/batches/9/resume/")).toHaveLength(1);
    expect(details).toHaveTextContent(t("batch.done"));
    expect(screen.queryByRole("button", { name: t("batch.resume") })).toBeNull();
    const issued = screen.getByRole("list", { name: new RegExp(`^${t("batch.issuedRows")}`) });
    expect(within(issued).getAllByRole("listitem")).toHaveLength(2);
  });

  it("offers no resume for a batch that is done", async () => {
    chief();
    renderApp("/college/years/5/permit-batches/9");

    expect(await screen.findByRole("region", { name: t("batch.details") })).toHaveTextContent(
      t("batch.done"),
    );
    expect(screen.queryByRole("button", { name: t("batch.resume") })).toBeNull();
    expect(screen.queryByText(t("batch.issuedDone"))).toBeNull();
  });
});
