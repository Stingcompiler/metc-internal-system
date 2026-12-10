import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { ENROLLMENT, STATEMENT, STUDENT } from "../test/students";

const REGISTRAR = ["students.read", "students.write"];
const FINANCE = ["students.read"];
const ROUTE = "/students/3/enrollments/9/tuition";
const COMMAND = "/students/enrollments/9/tuition/";

const CORRECTED = {
  ...STUDENT,
  enrollments: [
    {
      ...ENROLLMENT,
      tuition_now_base: "650000.00",
      tuition_now_net: "650000.00",
      tuition_corrections: [
        {
          id: 4,
          from_base: "600000.00",
          from_net: "600000.00",
          tuition_annual_base: "650000.00",
          tuition_annual_net: "650000.00",
          reason: "خطأ في كتابة الرسوم",
          reference: "مذكرة 3",
          corrected_by: { id: 2, full_name: "مسجلة القسم" },
          corrected_at: "2026-12-10T09:30:00Z",
        },
      ],
    },
  ],
};

function desk(permissions: string[] = REGISTRAR, file: unknown = STUDENT): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(file));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(STATEMENT));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

const amount = () =>
  screen.getByRole("textbox", { name: `${t("tuitionCorrection.amount")} ${t("currency.SDG")}` });
const reason = () => screen.getByLabelText(t("tuitionCorrection.reason"));
const submit = () => screen.getByRole("button", { name: t("tuitionCorrection.submit") });

describe("the way to a tuition correction from the file", () => {
  it("is on a writer's enrollment, and not on a reader's", async () => {
    desk();
    const { unmount } = renderApp("/students/3");
    expect(
      await screen.findByRole("link", { name: t("tuitionCorrection.title") }),
    ).toHaveAttribute("href", ROUTE);
    unmount();

    desk(FINANCE);
    renderApp("/students/3");
    await screen.findByRole("heading", { level: 1, name: STUDENT.name_ar });
    expect(screen.queryByRole("link", { name: t("tuitionCorrection.title") })).toBeNull();
  });

  it("is not there once the enrollment has ended", async () => {
    desk(REGISTRAR, {
      ...STUDENT,
      enrollments: [{ ...ENROLLMENT, admin_status: "withdrawn", admin_status_label: "منسحب" }],
    });
    renderApp("/students/3");

    await screen.findByRole("heading", { level: 1, name: STUDENT.name_ar });
    expect(screen.queryByRole("link", { name: t("tuitionCorrection.title") })).toBeNull();
  });

  it("shows the tuition now and each correction with who made it and why", async () => {
    desk(REGISTRAR, CORRECTED);
    renderApp("/students/3");

    const history = await screen.findByRole("region", { name: t("tuitionCorrection.history") });
    const [row] = within(history).getAllByRole("listitem");
    expect(row).toHaveTextContent("600,000 ج.س");
    expect(row).toHaveTextContent("650,000 ج.س");
    expect(row).toHaveTextContent("خطأ في كتابة الرسوم");
    expect(row).toHaveTextContent("مسجلة القسم");
    expect(row).toHaveTextContent("مذكرة 3");
    const tuition = screen.getByText(t("enrollment.tuition")).nextElementSibling;
    expect(tuition).toHaveTextContent("650,000 ج.س");
  });
});

describe("correcting a tuition", () => {
  it("asks for an amount and a reason, then sends them and comes back to the file", async () => {
    const server = desk();
    server.on("POST", COMMAND, () => {
      // The file as it now stands, read again as it opens.
      server.on("GET", "/students/3/", () => json(CORRECTED));
      return json(CORRECTED);
    });
    const user = userEvent.setup();
    renderApp(ROUTE);

    expect(await screen.findByText(t("tuitionCorrection.charged"))).toBeVisible();
    await user.click(submit());
    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(server.callsTo("POST", COMMAND)).toEqual([]);

    await user.type(amount(), "0");
    await user.type(reason(), "خطأ");
    await user.click(submit());
    expect(screen.getByText(t("admit.tuitionPositive"))).toBeVisible();
    expect(server.callsTo("POST", COMMAND)).toEqual([]);

    await user.clear(amount());
    await user.type(amount(), "٦٥٠٬٠٠٠");
    await user.clear(reason());
    await user.type(reason(), " خطأ في كتابة الرسوم ");
    await user.click(submit());

    expect(await screen.findByText(t("tuitionCorrection.done"))).toBeVisible();
    expect(server.callsTo("POST", COMMAND)[0]?.body).toEqual({
      tuition_annual: "650000.00",
      reason: "خطأ في كتابة الرسوم",
      reference: "",
    });
    expect(
      await screen.findByRole("region", { name: t("tuitionCorrection.history") }),
    ).toBeInTheDocument();
  });

  it("shows the server's refusal and stays on the form", async () => {
    const server = desk();
    server.on("POST", COMMAND, () =>
      apiError(409, "TUITION_UNCHANGED", "الرسوم الدراسية السنوية 600000.00 SDG الآن، فلا تصحيح."),
    );
    const user = userEvent.setup();
    renderApp(ROUTE);

    await user.type(await screen.findByRole("textbox", { name: /الرسوم الدراسية السنوية الصحيحة/ }), "600000");
    await user.type(reason(), "إعادة");
    await user.click(submit());

    expect(
      await screen.findByText("الرسوم الدراسية السنوية 600000.00 SDG الآن، فلا تصحيح."),
    ).toBeVisible();
    await waitFor(() => expect(server.callsTo("POST", COMMAND)).toHaveLength(1));
    expect(screen.getByRole("heading", { level: 1, name: t("tuitionCorrection.title") })).toBeVisible();
  });

  it("says so when the enrollment has ended", async () => {
    desk(REGISTRAR, {
      ...STUDENT,
      enrollments: [{ ...ENROLLMENT, admin_status: "graduated", admin_status_label: "متخرج" }],
    });
    renderApp(ROUTE);

    expect(await screen.findByText(t("tuitionCorrection.ended"))).toBeVisible();
    expect(screen.queryByRole("button", { name: t("tuitionCorrection.submit") })).toBeNull();
  });
});
