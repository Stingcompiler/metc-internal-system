import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const REGISTRAR = ["students.read", "students.write"];
const ROUTE = "/rosters/semester-corrections";
const COMMAND = "/rosters/semester-corrections/";

function line(row_no: number, university_no: string, semester: string, state: string, more = {}) {
  return {
    row_no,
    university_no,
    semester,
    state,
    student_id: 40 + row_no,
    name_ar: `طالب تجريبي ${row_no}`,
    program: "تقانة المعلومات",
    standing: 8,
    cancels: 0,
    restores: 0,
    problem: null,
    ...more,
  };
}

const SEEN = {
  done: false,
  rows: 3,
  to_correct: 2,
  same: 0,
  blank: 1,
  problems: 0,
  terms_cancelled: 8,
  terms_restored: 0,
  lines: [
    line(2, "U-2022-0001", "6", "correct", { cancels: 3 }),
    line(3, "U-2022-0002", "4", "correct", { cancels: 5 }),
    line(4, "U-2022-0003", "", "blank"),
  ],
};
const WRONG = {
  ...SEEN,
  to_correct: 1,
  problems: 1,
  blank: 1,
  lines: [
    SEEN.lines[0],
    line(3, "U-1999-0001", "3", "problem", {
      student_id: null,
      name_ar: "",
      standing: null,
      problem: { code: "STUDENT_NOT_FOUND", message: "لا طالب بالرقم الجامعي U-1999-0001 ضمن أقسامك." },
    }),
    SEEN.lines[2],
  ],
};

function desk(): FakeServer {
  const server = serverFor(REGISTRAR);
  serveList(server, "/rosters/", []);
  return server;
}

async function fill(user: ReturnType<typeof userEvent.setup>) {
  const file = new File(["x"], "الفصول.xlsx");
  await user.upload(await screen.findByLabelText(t("semesterFile.file")), file);
  await user.type(screen.getByLabelText(t("pastTerms.reason")), "توقفوا عامين");
  await user.type(screen.getByLabelText(t("pastTerms.reference")), "كشف 12");
}

describe("correcting current semesters from a file", () => {
  it("is reached from the lists page", async () => {
    const server = desk();
    server.on("GET", "/college/years/", () => json([]));
    server.on("GET", "/college/programs/", () => json([]));
    server.on("GET", "/students/certificate-types/", () => json([]));
    renderApp("/rosters");
    expect(await screen.findByRole("link", { name: t("semesterFile.open") })).toHaveAttribute(
      "href",
      ROUTE,
    );
  });

  it("reads the file first, shows each line, and corrects only when confirmed", async () => {
    const server = desk();
    server.on("POST", COMMAND, (request) =>
      json((request.body as FormData).get("confirm") === "true" ? { ...SEEN, done: true } : SEEN),
    );
    const user = userEvent.setup();
    renderApp(ROUTE);
    await fill(user);

    await user.click(screen.getByRole("button", { name: t("semesterFile.read") }));

    const table = await screen.findByRole("table", { name: t("semesterFile.lines") });
    const first = within(table).getAllByRole("row")[1]!;
    expect(first).toHaveTextContent("U-2022-0001");
    expect(first).toHaveTextContent(t("semesterLine.correct"));
    expect(within(first).getByRole("link", { name: "طالب تجريبي 2" })).toHaveAttribute(
      "href",
      "/students/42",
    );
    const sentFirst = server.callsTo("POST", COMMAND)[0]?.body as FormData;
    expect(sentFirst.get("confirm")).toBeNull();
    expect(sentFirst.get("reason")).toBe("توقفوا عامين");
    expect((sentFirst.get("file") as File).name).toBe("الفصول.xlsx");

    await user.click(screen.getByRole("button", { name: t("semesterFile.confirm") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("semesterFile.confirm") }));

    expect(await screen.findByText(t("semesterFile.done"))).toBeVisible();
    expect(server.callsTo("POST", COMMAND)).toHaveLength(2);
    expect((server.callsTo("POST", COMMAND)[1]?.body as FormData).get("confirm")).toBe("true");
    expect(screen.queryByRole("button", { name: t("semesterFile.confirm") })).toBeNull();
  });

  it("offers no correction while a line is wrong, and says what is wrong with it", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => json(WRONG));
    const user = userEvent.setup();
    renderApp(ROUTE);
    await fill(user);

    await user.click(screen.getByRole("button", { name: t("semesterFile.read") }));

    expect(await screen.findByText(t("semesterFile.hasProblems"))).toBeVisible();
    expect(screen.getByText(/U-1999-0001 ضمن أقسامك/)).toBeVisible();
    expect(screen.queryByRole("button", { name: t("semesterFile.confirm") })).toBeNull();
  });

  it("reads again after the reason changes", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => json(SEEN));
    const user = userEvent.setup();
    renderApp(ROUTE);
    await fill(user);
    await user.click(screen.getByRole("button", { name: t("semesterFile.read") }));
    await screen.findByRole("button", { name: t("semesterFile.confirm") });

    await user.type(screen.getByLabelText(t("pastTerms.reason")), " آخر");

    expect(screen.queryByRole("button", { name: t("semesterFile.confirm") })).toBeNull();
  });

  it("asks for the file, the reason and the reference, and shows a refusal", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp(ROUTE);
    await user.click(await screen.findByRole("button", { name: t("semesterFile.read") }));
    expect(await screen.findAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", COMMAND)).toHaveLength(0);

    const refusal = "الملف ليس ملف Excel (xlsx). احفظه بصيغة xlsx ثم ارفعه.";
    server.on("POST", COMMAND, () => apiError(400, "FILE_UNREADABLE", refusal));
    await fill(user);
    await user.click(screen.getByRole("button", { name: t("semesterFile.read") }));
    expect(await screen.findByText(refusal)).toBeVisible();
  });
});
