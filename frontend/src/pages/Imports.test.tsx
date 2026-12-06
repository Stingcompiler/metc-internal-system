import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { json } from "../test/server";
import type { FakeServer } from "../test/server";

const CHIEF = ["college.manage", "students.read", "imports.read", "imports.run"];
const FINANCE = ["treasury.read", "imports.read", "imports.balances"];

const PROGRESS = {
  students: 2,
  tried: 0,
  tried_refused: 0,
  posted: 0,
  posted_refused: 0,
  skipped: 0,
};

const BATCH = {
  id: 7,
  file_name: "سجلات.xlsx",
  file_sha256: "a".repeat(64),
  reference: "سجلات 30 نوفمبر",
  status: "ready",
  status_label: "جاهز للتجربة",
  uploaded_by: "كبير المسجلين",
  uploaded_at: "2026-12-01T08:00:00Z",
  tried_at: null,
  registry_approved_by: null,
  registry_approved_at: null,
  finance_approved_by: null,
  finance_approved_at: null,
  posted_by: null,
  posted_at: null,
};

const DETAIL = {
  ...BATCH,
  summary: {
    rows: { students: 2, charges: 2, banks: 1, cash: 1 },
    with_problems: 0,
    with_warnings: 0,
    students_by_department: { IT: 2 },
  },
  progress: PROGRESS,
  flagged: [],
};

const PROBLEMS = {
  ...DETAIL,
  status: "problems",
  status_label: "فيه أخطاء",
  flagged: [
    {
      id: 1,
      sheet: "students",
      sheet_label: "الطلاب",
      row_no: 3,
      key: "OLD-002",
      problems: [
        { column: "البرنامج", code: "PROGRAM_NOT_FOUND", message: "لا برنامج «الطب» في القسم IT." },
      ],
      warnings: [],
    },
    {
      id: 2,
      sheet: "students",
      sheet_label: "الطلاب",
      row_no: 0,
      key: "",
      problems: [],
      warnings: [{ column: "", code: "X", message: "تنبيه للورقة كلها." }],
    },
  ],
};

const TRIED = {
  ...DETAIL,
  status: "tried",
  status_label: "ينتظر الاعتماد",
  tried_at: "2026-12-01T09:00:00Z",
  progress: { ...PROGRESS, tried: 2 },
};

const APPROVED = {
  ...TRIED,
  status: "approved",
  status_label: "معتمد للترحيل",
  registry_approved_by: "كبير المسجلين",
  registry_approved_at: "2026-12-01T10:00:00Z",
  finance_approved_by: "المدير المالي",
  finance_approved_at: "2026-12-01T11:00:00Z",
};

const DIFFERENCES = {
  basis: "tried",
  lines: [
    {
      group: "students",
      name: "IT",
      kind: "count",
      currency: "",
      file: "2",
      system: "2",
      difference: "0",
    },
    {
      group: "money",
      name: "المستحق",
      kind: "money",
      currency: "SDG",
      file: "300000.00",
      system: "250000.00",
      difference: "-50000.00",
    },
    {
      group: "banks",
      name: "بنك الخرطوم 1234",
      kind: "money",
      currency: "SDG",
      file: "900000.00",
      system: null,
      difference: null,
    },
  ],
};

function serving(permissions: string[], detail: object = DETAIL): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/imports/", () => json([BATCH]));
  server.on("GET", "/imports/7/", () => json(detail));
  server.on("GET", "/imports/7/differences/", () => json(DIFFERENCES));
  return server;
}

describe("the start-up import", () => {
  it("is a place of its own for those who run or approve it", async () => {
    serving(CHIEF);
    renderApp("/");
    expect(await screen.findByRole("link", { name: t("nav.imports") })).toHaveAttribute(
      "href",
      "/imports",
    );
  });

  it("lists the batches with their state", async () => {
    serving(FINANCE);
    renderApp("/imports");
    const list = await screen.findByRole("list", { name: t("imports.batches") });
    const [row] = within(list).getAllByRole("listitem");
    expect(within(row!).getByRole("link", { name: "سجلات.xlsx" })).toHaveAttribute(
      "href",
      "/imports/7",
    );
    expect(row).toHaveTextContent(t("import.ready"));
    expect(row).toHaveTextContent("سجلات 30 نوفمبر");
  });

  it("offers the upload to the chief registrar and not to the finance manager", async () => {
    serving(FINANCE);
    renderApp("/imports");
    await screen.findByRole("list", { name: t("imports.batches") });
    expect(screen.queryByRole("form", { name: t("imports.upload") })).not.toBeInTheDocument();
  });

  it("offers the blank template to the finance manager too, to check what is filled", async () => {
    serving(FINANCE);
    renderApp("/imports");
    expect(await screen.findByRole("button", { name: t("imports.template") })).toBeInTheDocument();
  });

  it("sends the file with its source document and opens the batch", async () => {
    const server = serving(CHIEF);
    server.on("POST", "/imports/", () => json(DETAIL, 201));
    const user = userEvent.setup();
    renderApp("/imports");

    const file = new File(["xlsx"], "سجلات.xlsx");
    await user.upload(await screen.findByLabelText(t("imports.file")), file);
    await user.type(screen.getByLabelText(t("imports.reference")), "سجلات 30 نوفمبر");
    await user.click(screen.getByRole("button", { name: t("imports.send") }));

    expect(await screen.findByText(t("imports.uploadedReady"))).toBeInTheDocument();
    const [sent] = server.callsTo("POST", "/imports/");
    const form = sent!.body as FormData;
    expect((form.get("file") as File).name).toBe("سجلات.xlsx");
    expect(form.get("reference")).toBe("سجلات 30 نوفمبر");
    expect(sent!.headers.get("Content-Type")).toBeNull();
  });

  it("asks for the file and the source document before sending", async () => {
    const server = serving(CHIEF);
    const user = userEvent.setup();
    renderApp("/imports");

    await user.click(await screen.findByRole("button", { name: t("imports.send") }));
    expect(screen.getByText(t("imports.fileRequired"))).toBeInTheDocument();
    expect(screen.getByText(t("field.required"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/imports/")).toHaveLength(0);
  });

  it("sends nothing without a file, even with its source document written", async () => {
    const server = serving(CHIEF);
    const user = userEvent.setup();
    renderApp("/imports");

    await user.type(await screen.findByLabelText(t("imports.reference")), "سجلات");
    await user.click(screen.getByRole("button", { name: t("imports.send") }));
    expect(screen.getByText(t("imports.fileRequired"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/imports/")).toHaveLength(0);
  });

  it("shows each problem on its line and asks for a corrected file", async () => {
    serving(CHIEF, PROBLEMS);
    renderApp("/imports/7");

    expect(await screen.findByText(t("imports.fixAndUpload"))).toBeInTheDocument();
    const table = screen.getByRole("table", { name: t("imports.flagged") });
    const [, first, whole] = within(table).getAllByRole("row");
    expect(first).toHaveTextContent("OLD-002");
    expect(first).toHaveTextContent("البرنامج: لا برنامج «الطب» في القسم IT.");
    expect(whole).toHaveTextContent(t("imports.wholeSheet"));
    expect(whole).toHaveTextContent(`${t("imports.warning")}: تنبيه للورقة كلها.`);
    expect(screen.queryByRole("button", { name: t("imports.try") })).not.toBeInTheDocument();
  });

  it("says the file was taken only while the trial is still to come", async () => {
    const server = serving(CHIEF);
    let current: object = DETAIL;
    server.on("POST", "/imports/", () => json(DETAIL, 201));
    server.on("GET", "/imports/7/", () => json(current));
    server.on("POST", "/imports/7/try/", () => {
      current = TRIED;
      return json(current);
    });
    const user = userEvent.setup();
    renderApp("/imports");

    await user.upload(await screen.findByLabelText(t("imports.file")), new File(["xlsx"], "a.xlsx"));
    await user.type(screen.getByLabelText(t("imports.reference")), "سجلات");
    await user.click(screen.getByRole("button", { name: t("imports.send") }));
    expect(await screen.findByText(t("imports.uploadedReady"))).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: t("imports.try") }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: t("imports.try") }));
    expect(await screen.findByText(t("imports.approveHint"))).toBeInTheDocument();
    expect(screen.queryByText(t("imports.uploadedReady"))).not.toBeInTheDocument();
  });

  it("counts in the digits of the rest of the system, and keeps the file name in its own direction", async () => {
    serving(FINANCE, TRIED);
    renderApp("/imports/7");

    const heading = await screen.findByRole("heading", { level: 1, name: "سجلات.xlsx" });
    expect(heading.querySelector("bdi")).toHaveTextContent("سجلات.xlsx");
    const tried = screen.getByText(t("imports.tried")).nextElementSibling;
    expect(tried).toHaveTextContent("2 / 2");
    const table = await screen.findByRole("table", { name: t("imports.differences") });
    const [, students] = within(table).getAllByRole("row");
    expect(within(students!).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "2",
      "2",
      "0",
    ]);
  });

  it("tries the batch again and again until the server says it is done", async () => {
    const server = serving(CHIEF);
    const answers: object[] = [{ ...DETAIL, progress: { ...PROGRESS, tried: 1 } }, TRIED];
    let current: object = DETAIL;
    server.on("GET", "/imports/7/", () => json(current));
    server.on("POST", "/imports/7/try/", () => {
      current = answers.shift()!;
      return json(current);
    });
    const user = userEvent.setup();
    renderApp("/imports/7");

    await user.click(await screen.findByRole("button", { name: t("imports.try") }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("imports.try") }));

    expect(await screen.findByText(t("imports.approveHint"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/imports/7/try/")).toHaveLength(2);
  });

  it("lets each office approve its own part, with a key kept for a resend", async () => {
    const chief = serving(CHIEF, TRIED);
    chief.on("POST", "/imports/7/approve/", () =>
      json({ ...TRIED, registry_approved_at: "2026-12-01T10:00:00Z" }),
    );
    const user = userEvent.setup();
    renderApp("/imports/7");

    expect(
      screen.queryByRole("button", { name: t("imports.approveFinance") }),
    ).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: t("imports.approveRegistry") }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: t("imports.approveRegistry"),
      }),
    );
    const [sent] = chief.callsTo("POST", "/imports/7/approve/");
    expect(sent!.body).toMatchObject({ part: "registry" });
    expect((sent!.body as { attempt_key: string }).attempt_key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("offers the finance manager the balances only", async () => {
    serving(FINANCE, TRIED);
    renderApp("/imports/7");
    expect(
      await screen.findByRole("button", { name: t("imports.approveFinance") }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: t("imports.approveRegistry") }),
    ).not.toBeInTheDocument();
  });

  it("posts an approved batch for the chief registrar, and the finance manager waits", async () => {
    serving(FINANCE, APPROVED);
    const { unmount } = renderApp("/imports/7");
    expect(await screen.findByText(t("imports.waitingPosting"))).toBeInTheDocument();
    unmount();

    const server = serving(CHIEF, APPROVED);
    let current: object = APPROVED;
    server.on("GET", "/imports/7/", () => json(current));
    server.on("POST", "/imports/7/post/", () => {
      current = { ...APPROVED, status: "posted", posted_at: "2026-12-01T12:00:00Z" };
      return json(current);
    });
    const user = userEvent.setup();
    renderApp("/imports/7");
    await user.click(await screen.findByRole("button", { name: t("imports.post") }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: t("imports.post") }),
    );
    expect(await screen.findByText(t("imports.postedDone"))).toBeInTheDocument();
  });

  it("sets the file beside the system and marks what differs", async () => {
    serving(FINANCE, TRIED);
    renderApp("/imports/7");

    const table = await screen.findByRole("table", { name: t("imports.differences") });
    const [, students, owed, bank] = within(table).getAllByRole("row");
    expect(students).toHaveTextContent(`${t("imports.group.students")} · IT`);
    expect(owed).toHaveTextContent("300,000");
    const gap = within(owed!).getAllByRole("cell").at(-1);
    expect(gap).toHaveTextContent("-50,000");
    expect(gap).toHaveClass("text-danger-text");
    expect(bank).toHaveTextContent(t("imports.nothingInSystem"));
    expect(screen.getByText(t("imports.basisTried"))).toBeInTheDocument();
  });
});
