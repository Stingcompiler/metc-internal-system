/**
 * A list of students prepared without a connection (developer's decision of 2026-12-11:
 * reading and preparing work offline, and nothing reaches the server but by the employee).
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { keepDraft, readDraft, ROSTER_DRAFT } from "../api/drafts";
import type { RosterValues } from "../api/drafts";
import { ask, markOutOfReach } from "../api/reach";
import { t } from "../i18n";
import { ADMIN, renderAppAsBuilt, serveList, serverFor } from "../test/app";
import { apiError, json, noAnswer } from "../test/server";
import type { FakeServer } from "../test/server";
import { CLOSED, FOREIGN, IT, PROGRAM, SUDANESE, TARIFFS, YEAR } from "../test/students";

const FILE_NAME = "قائمة علوم الحاسوب.xlsx";
const ROWS = "اسم الطالب,الرقم الجامعي";
const UPLOADED = {
  id: 5,
  file_name: FILE_NAME,
  status: "ready",
  status_label: "جاهزة للترحيل",
  kind: "new",
  kind_label: "طلاب جدد",
  program_name: "علوم الحاسوب",
  department_code: "IT",
  admission_year_name: "2026-2027",
  study_start_year_name: null,
  term_label: "الفصل الأول",
  certificate_name: "شهادة سودانية",
  currency: "SDG",
  tuition_annual: "450000.00",
  uploaded_by: "مسجل تقانة المعلومات",
  uploaded_at: "2026-12-10T08:00:00Z",
  posted_by: null,
  posted_at: null,
  summary: { rows: 3, with_problems: 0, on_file: 0, opened: 0, refused: 0, left: 3 },
  flagged: [],
};
const prepared = (unanswered = false): RosterValues => ({
  kind: "new",
  department: "",
  programId: "7",
  year: "",
  start: "",
  certificateId: "1",
  tuition: "450,000",
  tuitionTyped: true,
  file: { name: FILE_NAME, type: "", bytes: new TextEncoder().encode(ROWS).buffer as ArrayBuffer },
  unanswered,
});

function desk(): FakeServer {
  const server = serverFor(["students.read", "students.write"]);
  server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
  server.on("GET", "/rosters/", () => json([]));
  server.on("GET", "/college/departments/", () => json([IT]));
  server.on("GET", "/college/years/", () => json([YEAR, CLOSED]));
  server.on("GET", "/students/certificate-types/", () => json([SUDANESE, FOREIGN]));
  serveList(server, "/college/programs/", [PROGRAM], "department=1");
  server.on("GET", "/college/programs/7/tariffs/", () => json(TARIFFS));
  serveList(server, "/students/", []);
  return server;
}

/** The line goes: no request is answered, and the app has noticed. */
async function cut(server: FakeServer) {
  server.on("GET", "/health/", noAnswer);
  server.on("POST", "/rosters/", noAnswer);
  await act(async () => {
    markOutOfReach();
    await Promise.resolve();
  });
}

async function fill(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(
    await screen.findByLabelText(t("enrollment.program")),
    await screen.findByRole("option", { name: /علوم الحاسوب/ }),
  );
  await user.selectOptions(screen.getByLabelText(t("student.certificateType")), "1");
  const tuition = await screen.findByLabelText(t("rosters.tuition"));
  await user.clear(tuition);
  await user.type(tuition, "450,000");
  await user.upload(screen.getByLabelText(t("rosters.file")), new File([ROWS], FILE_NAME));
}

const kept = () => readDraft<RosterValues>(ROSTER_DRAFT, ADMIN.id);
const words = (bytes: ArrayBuffer) => new TextDecoder().decode(bytes);

describe("a list of students while the server is out of reach", () => {
  it("is kept on the device with its file and its choices, and nothing is uploaded", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await fill(user);

    await cut(server);
    expect(await screen.findByText(t("rosters.offline"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("rosters.send") })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("rosters.keepDraft") }));

    const said = await screen.findByText(new RegExp(t("rosters.draftKept")));
    expect(said).toHaveTextContent(t("rosters.draftSendLater"));
    expect(said).toHaveTextContent(FILE_NAME);
    expect(screen.queryByText(t("rosters.draftMaybeArrived"))).not.toBeInTheDocument();
    expect(server.callsTo("POST", "/rosters/")).toEqual([]);
    const draft = (await kept())?.values;
    expect(draft).toMatchObject({ programId: "7", certificateId: "1", tuition: "450,000", kind: "new" });
    expect(draft?.file.name).toBe(FILE_NAME);
    expect(words(draft!.file.bytes)).toBe(ROWS);
    expect(draft?.unanswered).toBe(false);
  });

  it("says the list was not kept when its file can no longer be read", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await fill(user);
    // The file was on a stick taken out since it was chosen.
    const gone = new File([ROWS], FILE_NAME);
    Object.defineProperty(gone, "arrayBuffer", {
      value: () => Promise.reject(new DOMException("gone", "NotReadableError")),
    });
    await user.upload(screen.getByLabelText(t("rosters.file")), gone);

    await cut(server);
    await user.click(screen.getByRole("button", { name: t("rosters.keepDraft") }));

    expect(await screen.findByText(t("rosters.draftNotKept"))).toBeInTheDocument();
    expect(await kept()).toBeNull();
  });

  it("says the draft is behind once a choice changes after it was kept", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await fill(user);
    await cut(server);
    await user.click(await screen.findByRole("button", { name: t("rosters.keepDraft") }));
    await screen.findByText(new RegExp(t("rosters.draftKept")));

    await user.type(screen.getByLabelText(t("rosters.tuition")), "0");

    expect(screen.queryByText(new RegExp(t("rosters.draftKept")))).not.toBeInTheDocument();
    expect(screen.getByText(t("rosters.offline"))).toBeInTheDocument();
  });

  it("keeps the list when the answer to the upload never comes, and says it may have arrived", async () => {
    const server = desk();
    server.on("POST", "/rosters/", noAnswer);
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await fill(user);
    server.on("GET", "/health/", noAnswer);

    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(await screen.findByText(new RegExp(t("rosters.draftKept")))).toBeInTheDocument();
    expect(screen.getByText(t("rosters.draftMaybeArrived"))).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect((await kept())?.values.unanswered).toBe(true);
  });
});

describe("a draft of a list once the server answers", () => {
  it("is sent by the employee's button, never by itself, with the file it held, and is then held no more", async () => {
    const server = desk();
    await keepDraft(ROSTER_DRAFT, ADMIN.id, prepared());
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await screen.findByLabelText(t("rosters.file"));
    await cut(server);
    expect(await screen.findByText(new RegExp(t("rosters.draftRestored")))).toHaveTextContent(
      t("rosters.draftSendLater"),
    );

    // The line is back: the form says the draft can be sent, and sends nothing.
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    server.on("POST", "/rosters/", () => json(UPLOADED, 201));
    await act(async () => {
      await ask();
    });
    expect(await screen.findByText(new RegExp(t("rosters.draftRestored")))).toHaveTextContent(
      t("rosters.draftSendNow"),
    );
    expect(screen.getByText(new RegExp(t("rosters.draftFile")))).toHaveTextContent(FILE_NAME);
    await waitFor(() => expect(screen.getByLabelText(t("enrollment.program"))).toHaveValue("7"));
    expect(server.callsTo("POST", "/rosters/")).toEqual([]);

    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(await screen.findByText(t("rosters.uploadedReady"))).toBeInTheDocument();
    const [sent, ...more] = server.callsTo("POST", "/rosters/");
    expect(more).toEqual([]);
    const form = sent!.body as FormData;
    const file = form.get("file") as File;
    expect(file.name).toBe(FILE_NAME);
    expect(words(await file.arrayBuffer())).toBe(ROWS);
    expect(form.get("program_id")).toBe("7");
    expect(form.get("admission_year_id")).toBe(String(YEAR.id));
    expect(form.get("prior_certificate_type_id")).toBe("1");
    expect(form.get("tuition_annual")).toBe("450000.00");
    expect(await kept()).toBeNull();
  });

  it("stays on the device when the server refuses the list whole", async () => {
    const server = desk();
    server.on("POST", "/rosters/", () =>
      apiError(409, "REGISTRATION_FEE_NOT_SET", "لم تُحدَّد رسوم التسجيل للعام 2026-2027."),
    );
    await keepDraft(ROSTER_DRAFT, ADMIN.id, prepared());
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");
    await waitFor(() => expect(screen.getByLabelText(t("enrollment.program"))).toHaveValue("7"));

    await user.click(screen.getByRole("button", { name: t("rosters.send") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("لم تُحدَّد رسوم التسجيل");
    expect((await kept())?.values.file.name).toBe(FILE_NAME);
  });

  it("warns before a second sending of a list whose first answer was lost", async () => {
    desk();
    await keepDraft(ROSTER_DRAFT, ADMIN.id, prepared(true));
    renderAppAsBuilt("/rosters");

    expect(await screen.findByText(t("rosters.draftMaybeArrived"))).toBeInTheDocument();
  });

  it("is removed by the employee, and the form is then empty", async () => {
    desk();
    await keepDraft(ROSTER_DRAFT, ADMIN.id, prepared());
    const user = userEvent.setup();
    renderAppAsBuilt("/rosters");

    await user.click(await screen.findByRole("button", { name: t("draft.discard") }));

    await waitFor(() =>
      expect(screen.queryByText(new RegExp(t("rosters.draftRestored")))).not.toBeInTheDocument(),
    );
    expect(await screen.findByLabelText(t("enrollment.program"))).toHaveValue("");
    expect(screen.queryByText(new RegExp(t("rosters.draftFile")))).not.toBeInTheDocument();
    expect(await kept()).toBeNull();
  });

  it("is listed with the students among the drafts not sent, leading back to the lists", async () => {
    desk();
    await keepDraft(ROSTER_DRAFT, ADMIN.id, prepared());
    const user = userEvent.setup();
    renderAppAsBuilt("/students");

    const list = await screen.findByRole("region", { name: t("drafts.title") });
    expect(list).toHaveTextContent(`${t("drafts.roster")}: ${FILE_NAME}`);
    await user.click(within(list).getByRole("link", { name: t("drafts.open") }));

    expect(await screen.findByText(new RegExp(t("rosters.draftRestored")))).toBeInTheDocument();
  });
});
