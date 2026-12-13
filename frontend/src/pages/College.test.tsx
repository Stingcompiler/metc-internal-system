import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const CHIEF = ["accounts.browse", "grants.request", "grants.decide", "college.manage"];
const IT = { id: 1, code: "IT", name: "تقانة المعلومات" };
const BA = { id: 2, code: "BA", name: "إدارة الأعمال" };

const YEAR = {
  id: 5,
  start_year: 2026,
  name: "2026-2027",
  status: "open",
  status_label: "مفتوح",
  opened_at: "2026-08-01T08:00:00Z",
  studied: true,
  not_studied_reason: "",
  terms: [
    {
      id: 11,
      half: 1,
      half_label: "الفصل الأول",
      actual_start: "2026-09-01",
      cutoff_date: null,
      effective_cutoff: "2026-09-01",
    },
    {
      id: 12,
      half: 2,
      half_label: "الفصل الثاني",
      actual_start: null,
      cutoff_date: null,
      effective_cutoff: null,
    },
  ],
  registration_fee: [
    { currency: "SDG", amount: "100000.00" },
    { currency: "USD", amount: "100.00" },
  ],
  withdrawal_fee: {
    before: [
      { currency: "SDG", amount: "20000.00" },
      { currency: "USD", amount: "20.00" },
    ],
    after: [
      { currency: "SDG", amount: "50000.00" },
      { currency: "USD", amount: "50.00" },
    ],
  },
  exam_fee: [
    { currency: "SDG", amount: "30000.00" },
    { currency: "USD", amount: "30.00" },
  ],
  certificate_fees: [
    {
      certificate_kind: 1,
      name: "كشف درجات",
      amounts: [
        { currency: "SDG", amount: "20000.00" },
        { currency: "USD", amount: "20.00" },
      ],
    },
    {
      certificate_kind: 3,
      name: "إفادة قديمة",
      amounts: [
        { currency: "SDG", amount: "5000.00" },
        { currency: "USD", amount: "5.00" },
      ],
    },
  ],
};
const KINDS = [
  { id: 1, name: "كشف درجات", needs_passport: false, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 2, name: "شهادة تخرج", needs_passport: true, is_active: true, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 3, name: "إفادة قديمة", needs_passport: false, is_active: false, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
  { id: 4, name: "نوع موقوف بلا رسوم", needs_passport: false, is_active: false, created_by: "كبير المسجلين", created_at: "2026-12-01T09:00:00Z" },
];
const CLOSED = { ...YEAR, id: 4, start_year: 2025, name: "2025-2026", status: "closed" };
const PROGRAM = {
  id: 7,
  department: IT,
  name: "علوم الحاسوب",
  degree_level: "bachelor",
  degree_label: "بكالوريوس",
  last_semester_no: 8,
  is_active: true,
};
const COHORT = { id: 5, start_year: 2026, name: "2026-2027", status: "open" };
const TARIFFS = [
  {
    id: 1,
    cohort_year: COHORT,
    currency: "SDG",
    annual_amount: "600000.00",
    set_by: { id: 3, full_name: "كبير المسجلين" },
    set_at: "2026-08-02T08:00:00Z",
  },
  {
    id: 2,
    cohort_year: COHORT,
    currency: "USD",
    annual_amount: "600.50",
    set_by: { id: 3, full_name: "كبير المسجلين" },
    set_at: "2026-08-02T08:00:00Z",
  },
];

function college(years: unknown[] = [YEAR]): FakeServer {
  const server = serverFor(CHIEF);
  server.on("GET", "/college/years/", () => json(years));
  server.on("GET", "/college/departments/", () => json([IT, BA]));
  server.on("GET", "/college/certificate-kinds/", () => json(KINDS));
  return server;
}

/** The amount field of one currency: its name is the label followed by the currency. */
function amountField(label: string, currency: "SDG" | "USD") {
  return screen.getByRole("textbox", { name: `${label} ${t(`currency.${currency}`)}` });
}

describe("who reaches the college directory", () => {
  it("offers it in the navigation to the chief registrar", async () => {
    college();
    renderApp("/college");

    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    await waitFor(() =>
      expect(within(nav).getByRole("link", { name: t("nav.college") })).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );
  });

  it.each(["/college", "/college/years/new", "/college/programs", "/college/programs/7"])(
    "sends anyone else home from %s",
    async (route) => {
      serverFor(["accounts.browse"]);
      renderApp(route);

      expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: t("nav.college") })).not.toBeInTheDocument();
    },
  );
});

describe("years", () => {
  it("lists each year with its state and its fee in both currencies", async () => {
    college([YEAR, CLOSED]);
    renderApp("/college");

    const list = await screen.findByRole("list", { name: t("years.list") });
    const [open, closed] = await within(list).findAllByRole("listitem");
    expect(within(open!).getByText("2026-2027")).toBeInTheDocument();
    expect(within(open!).getByText(t("year.open"))).toBeInTheDocument();
    expect(within(open!).getByText("100,000 ج.س")).toBeInTheDocument();
    expect(within(open!).getByText("100 دولار")).toBeInTheDocument();
    expect(within(closed!).getByText(t("year.closed"))).toBeInTheDocument();
    expect(within(open!).getByRole("link")).toHaveAttribute("href", "/college/years/5");
  });

  it("says so when no year has been opened", async () => {
    college([]);
    renderApp("/college");

    expect(await screen.findByText(t("years.none"))).toBeInTheDocument();
  });

  it("asks for the year and both amounts before sending anything", async () => {
    const server = college();
    const user = userEvent.setup();
    renderApp("/college/years/new");

    await user.click(await screen.findByRole("button", { name: t("yearNew.submit") }));

    expect(screen.getAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", "/college/years/")).toHaveLength(0);
  });

  it("refuses an amount that is not one, and a year that is not four digits", async () => {
    const server = college();
    const user = userEvent.setup();
    renderApp("/college/years/new");

    await user.type(await screen.findByLabelText(t("yearNew.startYear")), "26");
    await user.type(amountField(t("yearNew.fee"), "SDG"), "100.001");
    await user.type(amountField(t("yearNew.fee"), "USD"), "مئة");
    await user.click(screen.getByRole("button", { name: t("yearNew.submit") }));

    expect(screen.getByText(t("yearNew.startYearInvalid"))).toBeInTheDocument();
    expect(screen.getAllByText(t("money.invalid"))).toHaveLength(2);
    expect(amountField(t("yearNew.fee"), "SDG")).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/college/years/")).toHaveLength(0);
  });

  it("gives the start year's hint as an example, not as words to type (F-044)", async () => {
    college();
    renderApp("/college/years/new");

    const field = await screen.findByLabelText(t("yearNew.startYear"));
    // A registrar typed the whole old hint, «اكتب 2026 للعام 2026-2027.», and was refused.
    expect(field).toHaveAccessibleDescription(expect.stringMatching(/^مثال: 2026\b/));
    expect(t("yearNew.startYearHint")).not.toMatch(/^اكتب/);
  });

  it("opens a year, sending amounts as plain text whichever digits were typed", async () => {
    const server = college();
    const opened = { ...YEAR, id: 6, start_year: 2027, name: "2027-2028" };
    server.on("POST", "/college/years/", () => {
      server.on("GET", "/college/years/", () => json([opened, YEAR]));
      return json(opened, 201);
    });
    const user = userEvent.setup();
    renderApp("/college/years/new");

    await user.type(await screen.findByLabelText(t("yearNew.startYear")), "٢٠٢٧");
    await user.type(amountField(t("yearNew.fee"), "SDG"), "١٠٠٬٠٠٠");
    await user.type(amountField(t("yearNew.fee"), "USD"), "100.5");
    await user.type(screen.getByLabelText(t("yearNew.firstStart")), "2027-09-01");
    await user.click(screen.getByRole("button", { name: t("yearNew.submit") }));

    expect(await screen.findByText(t("year.created"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "2027-2028" })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/")[0]?.body).toEqual({
      start_year: 2027,
      registration_fee: [
        { currency: "SDG", amount: "100000.00" },
        { currency: "USD", amount: "100.50" },
      ],
      first_term_start: "2027-09-01",
      second_term_start: null,
    });
  });

  it("puts the server's word about one amount under that currency's field", async () => {
    const server = college();
    server.on("POST", "/college/years/", () =>
      apiError(400, "INVALID_INPUT", "راجع الحقول.", {
        "registration_fee.1.amount": ["مبلغ الدولار غير مقبول."],
        start_year: ["السنة خارج المدى."],
      }),
    );
    const user = userEvent.setup();
    renderApp("/college/years/new");

    await user.type(await screen.findByLabelText(t("yearNew.startYear")), "2027");
    await user.type(amountField(t("yearNew.fee"), "SDG"), "100");
    await user.type(amountField(t("yearNew.fee"), "USD"), "100");
    await user.click(screen.getByRole("button", { name: t("yearNew.submit") }));

    await waitFor(() =>
      expect(amountField(t("yearNew.fee"), "USD")).toHaveAccessibleDescription(
        /مبلغ الدولار غير مقبول/,
      ),
    );
    expect(amountField(t("yearNew.fee"), "SDG")).not.toHaveAttribute("aria-invalid");
    expect(screen.getByText("السنة خارج المدى.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a refusal about the whole request above the form, with a way to the existing year", async () => {
    const server = college();
    server.on("POST", "/college/years/", () =>
      json(
        {
          code: "YEAR_EXISTS",
          message: "العام 2026-2027 موجود من قبل.",
          field_errors: {},
          current_state: { year_id: 5, status: "open" },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/college/years/new");

    await user.type(await screen.findByLabelText(t("yearNew.startYear")), "2026");
    await user.type(amountField(t("yearNew.fee"), "SDG"), "100");
    await user.type(amountField(t("yearNew.fee"), "USD"), "100");
    await user.click(screen.getByRole("button", { name: t("yearNew.submit") }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("العام 2026-2027 موجود من قبل.");
    expect(within(alert).getByRole("link", { name: t("yearNew.openExisting") })).toHaveAttribute(
      "href",
      "/college/years/5",
    );
  });

  it("shows a year with its fee, its terms and where each cutoff stands", async () => {
    college();
    renderApp("/college/years/5");

    expect(await screen.findByRole("heading", { level: 1, name: "2026-2027" })).toBeInTheDocument();
    expect(screen.getByText("100,000 ج.س")).toBeInTheDocument();
    const [first, second] = within(
      screen.getByRole("region", { name: t("year.terms") }),
    ).getAllByRole("listitem");
    expect(first).toHaveTextContent("الفصل الأول");
    expect(first).toHaveTextContent("1 سبتمبر 2026");
    expect(second).toHaveTextContent(t("year.notSet"));
    expect(
      within(second!).getByRole("link", { name: `${t("year.setDates")}: الفصل الثاني` }),
    ).toHaveAttribute("href", "/college/years/5/terms/2");
    expect(screen.getByRole("link", { name: t("year.changeFee") })).toHaveAttribute(
      "href",
      "/college/years/5/fee",
    );
  });

  it("offers no change on a closed year", async () => {
    college([CLOSED]);
    renderApp("/college/years/4");

    expect(await screen.findByText(t("year.closedNote"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("year.changeFee") })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /تحديد المواعيد/ })).not.toBeInTheDocument();
  });

  it("says so when the year does not exist", async () => {
    college();
    renderApp("/college/years/999");

    expect(await screen.findByText(t("years.notFound"))).toBeInTheDocument();
  });

  it("changes the registration fee from today when no date is chosen", async () => {
    const server = college();
    server.on("POST", "/college/years/5/registration-fee/", () => json(YEAR));
    const user = userEvent.setup();
    renderApp("/college/years/5/fee");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "120000");
    await user.type(amountField(t("yearNew.fee"), "USD"), "120");
    await user.click(screen.getByRole("button", { name: t("yearFee.submit") }));

    expect(await screen.findByRole("heading", { level: 1, name: "2026-2027" })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/registration-fee/")[0]?.body).toEqual({
      amounts: [
        { currency: "SDG", amount: "120000.00" },
        { currency: "USD", amount: "120.00" },
      ],
      effective_from: null,
    });
  });

  it("keeps the fee form open and explains when the server refuses the value", async () => {
    const server = college();
    server.on("POST", "/college/years/5/registration-fee/", () =>
      apiError(400, "REGISTRATION_FEE_NOT_EVEN", "رسوم التسجيل تُقسم على فصلين بالتساوي."),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/fee");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "100.01");
    await user.type(amountField(t("yearNew.fee"), "USD"), "100");
    await user.click(screen.getByRole("button", { name: t("yearFee.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("تُقسم على فصلين");
    expect(amountField(t("yearNew.fee"), "SDG")).toHaveValue("100.01");
  });

  it("opens a term's dates as recorded and saves an empty cutoff as none", async () => {
    const server = college();
    server.on("POST", "/college/terms/11/dates/", () => json(YEAR.terms[0]));
    const user = userEvent.setup();
    renderApp("/college/years/5/terms/1");

    const start = await screen.findByLabelText(t("year.start"));
    expect(start).toHaveValue("2026-09-01");
    expect(screen.getByLabelText(t("year.cutoff"))).toHaveValue("");
    await user.clear(start);
    await user.type(start, "2026-09-15");
    await user.click(screen.getByRole("button", { name: t("termDates.submit") }));

    await waitFor(() =>
      expect(server.callsTo("POST", "/college/terms/11/dates/")[0]?.body).toEqual({
        actual_start: "2026-09-15",
        cutoff_date: null,
      }),
    );
    expect(await screen.findByRole("heading", { level: 1, name: "2026-2027" })).toBeInTheDocument();
  });
});

describe("a fee asked in both currencies", () => {
  it("is named once over its two fields, each field named by the fee and its currency", async () => {
    college();
    renderApp("/college/years/new");

    const group = await screen.findByRole("group", { name: t("yearNew.fee") });
    expect(screen.getAllByText(t("yearNew.fee"))).toHaveLength(1);
    expect(within(group).getAllByRole("textbox").map((field) => field.getAttribute("id"))).toEqual([
      "year-fee-SDG",
      "year-fee-USD",
    ]);
    expect(amountField(t("yearNew.fee"), "SDG")).toBeVisible();
    expect(amountField(t("yearNew.fee"), "USD")).toBeVisible();
    expect(group).toHaveAccessibleDescription(t("yearNew.feeHint"));
  });
});

describe("the withdrawal fee", () => {
  const NO_FEE = { ...YEAR, withdrawal_fee: { before: [], after: [] } };

  it("shows the fee before and after the cutoff, with the way to change it", async () => {
    college();
    renderApp("/college/years/5");

    const area = await screen.findByRole("region", { name: t("withdrawalFee.heading") });
    expect(within(area).getByText(t("withdrawalFee.before")).parentElement).toHaveTextContent(
      "20,000 ج.س",
    );
    expect(within(area).getByText(t("withdrawalFee.after")).parentElement).toHaveTextContent(
      "50 دولار",
    );
    expect(within(area).getByRole("link", { name: t("withdrawalFee.change") })).toHaveAttribute(
      "href",
      "/college/years/5/withdrawal-fee",
    );
  });

  it("says when none is set, since no voluntary withdrawal is taken without it", async () => {
    college([NO_FEE]);
    renderApp("/college/years/5");

    const area = await screen.findByRole("region", { name: t("withdrawalFee.heading") });
    expect(within(area).getByText(t("withdrawalFee.none"))).toBeVisible();
  });

  it("offers no change on a closed year", async () => {
    college([CLOSED]);
    renderApp("/college/years/4");

    const area = await screen.findByRole("region", { name: t("withdrawalFee.heading") });
    expect(within(area).queryByRole("link")).toBeNull();
  });

  it("sends both timings in both currencies, and says it was saved", async () => {
    const server = college([NO_FEE]);
    server.on("POST", "/college/years/5/withdrawal-fee/", () => {
      server.on("GET", "/college/years/", () => json([YEAR]));
      return json(YEAR);
    });
    const user = userEvent.setup();
    renderApp("/college/years/5/withdrawal-fee");

    expect(await screen.findByText(t("withdrawalFee.none"))).toBeVisible();
    await user.type(amountField(t("withdrawalFee.before"), "SDG"), "٢٠٬٠٠٠");
    await user.type(amountField(t("withdrawalFee.before"), "USD"), "20");
    await user.type(amountField(t("withdrawalFee.after"), "SDG"), "50000");
    await user.type(amountField(t("withdrawalFee.after"), "USD"), "50.5");
    await user.type(screen.getByLabelText(t("yearFee.from")), "2026-12-15");
    await user.click(screen.getByRole("button", { name: t("withdrawalFee.submit") }));

    expect(await screen.findByText(t("withdrawalFee.saved"))).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "2026-2027" })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/withdrawal-fee/")[0]?.body).toEqual({
      before: [
        { currency: "SDG", amount: "20000.00" },
        { currency: "USD", amount: "20.00" },
      ],
      after: [
        { currency: "SDG", amount: "50000.00" },
        { currency: "USD", amount: "50.50" },
      ],
      effective_from: "2026-12-15",
    });
  });

  it("asks for all four amounts before sending anything", async () => {
    const server = college([NO_FEE]);
    const user = userEvent.setup();
    renderApp("/college/years/5/withdrawal-fee");

    await user.type(await screen.findByRole("textbox", { name: /قبل الحد الفاصل ج\.س/ }), "100");
    await user.click(screen.getByRole("button", { name: t("withdrawalFee.submit") }));

    expect(await screen.findAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", "/college/years/5/withdrawal-fee/")).toEqual([]);
  });

  it("puts the server's word under the amount it is about, and keeps what was typed", async () => {
    const server = college([NO_FEE]);
    server.on("POST", "/college/years/5/withdrawal-fee/", () =>
      apiError(400, "VALIDATION", "تحقق من الحقول.", {
        "after.1.amount": ["مبلغ الدولار غير مقبول."],
      }),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/withdrawal-fee");

    for (const label of [t("withdrawalFee.before"), t("withdrawalFee.after")]) {
      await user.type(await screen.findByRole("textbox", { name: `${label} ${t("currency.SDG")}` }), "10");
      await user.type(amountField(label, "USD"), "10");
    }
    await user.click(screen.getByRole("button", { name: t("withdrawalFee.submit") }));

    expect(await screen.findByText("مبلغ الدولار غير مقبول.")).toBeVisible();
    expect(amountField(t("withdrawalFee.after"), "USD")).toHaveAccessibleDescription(
      /مبلغ الدولار غير مقبول/,
    );
    expect(amountField(t("withdrawalFee.before"), "SDG")).toHaveValue("10");
  });

  it("shows a refusal about the whole request above the form", async () => {
    const server = college([NO_FEE]);
    server.on("POST", "/college/years/5/withdrawal-fee/", () =>
      apiError(400, "FEE_DATE_BEFORE_LATEST", "تاريخ النفاذ لا يسبق آخر تاريخ مسجل (2026-12-20)."),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/withdrawal-fee");

    for (const label of [t("withdrawalFee.before"), t("withdrawalFee.after")]) {
      await user.type(await screen.findByRole("textbox", { name: `${label} ${t("currency.SDG")}` }), "10");
      await user.type(amountField(label, "USD"), "10");
    }
    await user.click(screen.getByRole("button", { name: t("withdrawalFee.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("لا يسبق آخر تاريخ مسجل");
  });
});

describe("programs", () => {
  it("lists programs with their degree and department, and narrows to one department", async () => {
    const server = college();
    const accounting = { ...PROGRAM, id: 8, department: BA, name: "المحاسبة", is_active: false };
    serveList(server, "/college/programs/", [PROGRAM, accounting]);
    serveList(server, "/college/programs/", [accounting], "department=2");
    const user = userEvent.setup();
    renderApp("/college/programs");

    expect(await screen.findByText("علوم الحاسوب")).toBeInTheDocument();
    expect(screen.getByText("بكالوريوس · تقانة المعلومات")).toBeInTheDocument();
    expect(screen.getByText(t("program.inactive"))).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(t("programs.department")), "إدارة الأعمال");

    await waitFor(() => expect(screen.queryByText("علوم الحاسوب")).not.toBeInTheDocument());
    expect(screen.getByText("المحاسبة")).toBeInTheDocument();
    expect(server.callsTo("GET", listPath("/college/programs/", "department=2"))).toHaveLength(1);
  });

  it("reaches the programs past the first fifty", async () => {
    const server = college();
    const many = Array.from({ length: 53 }, (_, index) => ({
      ...PROGRAM,
      id: 100 + index,
      name: `برنامج رقم ${index + 1}`,
    }));
    serveList(server, "/college/programs/", many);
    const user = userEvent.setup();
    renderApp("/college/programs");

    expect(await screen.findByText("برنامج رقم 50")).toBeInTheDocument();
    expect(screen.queryByText("برنامج رقم 51")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("pager.next") }));

    expect(await screen.findByText("برنامج رقم 53")).toBeInTheDocument();
  });

  it("asks for every field of a new program and checks the last semester", async () => {
    const server = college();
    const user = userEvent.setup();
    renderApp("/college/programs/new");

    await user.click(await screen.findByRole("button", { name: t("programNew.submit") }));
    expect(screen.getAllByText(t("field.required"))).toHaveLength(4);

    await user.type(screen.getByLabelText(t("programNew.lastSemester")), "11");
    await user.click(screen.getByRole("button", { name: t("programNew.submit") }));

    expect(screen.getByText(t("programNew.lastSemesterInvalid"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/programs/")).toHaveLength(0);
  });

  it("adds a program and opens it to set its tariff", async () => {
    const server = college();
    server.on("POST", "/college/programs/", () => json(PROGRAM, 201));
    server.on("GET", "/college/programs/7/", () => json(PROGRAM));
    server.on("GET", "/college/programs/7/tariffs/", () => json([]));
    const user = userEvent.setup();
    renderApp("/college/programs/new");

    await user.selectOptions(
      await screen.findByLabelText(t("programs.department")),
      await screen.findByRole("option", { name: "تقانة المعلومات" }),
    );
    await user.type(screen.getByLabelText(t("programNew.name")), "  علوم الحاسوب ");
    await user.selectOptions(screen.getByLabelText(t("programNew.degree")), "bachelor");
    await user.type(screen.getByLabelText(t("programNew.lastSemester")), "٨");
    await user.click(screen.getByRole("button", { name: t("programNew.submit") }));

    expect(await screen.findByText(t("program.created"))).toBeInTheDocument();
    expect(screen.getByText(t("program.noTariff"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/programs/")[0]?.body).toEqual({
      department_id: 1,
      name: "علوم الحاسوب",
      degree_level: "bachelor",
      last_semester_no: 8,
    });
  });

  it("points to the program that already exists when the same one is sent again", async () => {
    const server = college();
    server.on("POST", "/college/programs/", () =>
      json(
        {
          code: "PROGRAM_EXISTS",
          message: "في هذا القسم برنامج بالاسم والدرجة نفسيهما.",
          field_errors: {},
          current_state: { program_id: 7 },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/college/programs/new");

    await user.selectOptions(
      await screen.findByLabelText(t("programs.department")),
      await screen.findByRole("option", { name: "تقانة المعلومات" }),
    );
    await user.type(screen.getByLabelText(t("programNew.name")), "علوم الحاسوب");
    await user.selectOptions(screen.getByLabelText(t("programNew.degree")), "bachelor");
    await user.type(screen.getByLabelText(t("programNew.lastSemester")), "8");
    await user.click(screen.getByRole("button", { name: t("programNew.submit") }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("link", { name: t("programNew.openExisting") })).toHaveAttribute(
      "href",
      "/college/programs/7",
    );
  });
});

describe("a program's tariff", () => {
  function withProgram(tariffs: unknown[] = TARIFFS, years: unknown[] = [YEAR]) {
    const server = college(years);
    let held = tariffs;
    server.on("GET", "/college/programs/7/", () => json(PROGRAM));
    server.on("GET", "/college/programs/7/tariffs/", () => json(held));
    return {
      server,
      set(next: unknown[]) {
        held = next;
      },
    };
  }

  it("shows one line per cohort with both amounts, cents only where there are any", async () => {
    withProgram();
    renderApp("/college/programs/7");

    const tariffs = await screen.findByRole("region", { name: t("program.tariffs") });
    const line = await within(tariffs).findByRole("listitem");
    expect(line).toHaveTextContent("2026-2027");
    expect(within(line).getByText("600,000 ج.س")).toBeInTheDocument();
    expect(within(line).getByText("600.50 دولار")).toBeInTheDocument();
    expect(screen.getByText(/بكالوريوس · تقانة المعلومات/)).toBeInTheDocument();
  });

  it("asks for the cohort and both amounts", async () => {
    const { server } = withProgram([]);
    const user = userEvent.setup();
    renderApp("/college/programs/7");

    await user.click(await screen.findByRole("button", { name: t("tariff.submit") }));

    expect(screen.getAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", "/college/programs/7/tariffs/")).toHaveLength(0);
  });

  it("sets the tariff of a cohort and shows it at once", async () => {
    const { server, set } = withProgram([]);
    server.on("POST", "/college/programs/7/tariffs/", () => {
      set(TARIFFS);
      return json(TARIFFS);
    });
    const user = userEvent.setup();
    renderApp("/college/programs/7");

    await user.selectOptions(
      await screen.findByLabelText(t("tariff.cohort")),
      await screen.findByRole("option", { name: "2026-2027" }),
    );
    await user.type(amountField(t("tariff.amount"), "SDG"), "٦٠٠٠٠٠");
    await user.type(amountField(t("tariff.amount"), "USD"), "600.5");
    await user.click(screen.getByRole("button", { name: t("tariff.submit") }));

    expect(await screen.findByText(t("tariff.saved"))).toBeInTheDocument();
    expect(await screen.findByText("600,000 ج.س")).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/programs/7/tariffs/")[0]?.body).toEqual({
      cohort_year_id: 5,
      amounts: [
        { currency: "SDG", amount: "600000.00" },
        { currency: "USD", amount: "600.50" },
      ],
    });
    expect(amountField(t("tariff.amount"), "SDG")).toHaveValue("");
  });

  it("asks for a year to be opened first when there is none", async () => {
    withProgram([], []);
    renderApp("/college/programs/7");

    expect(await screen.findByText(t("tariff.noYears"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("tariff.submit") })).not.toBeInTheDocument();
  });

  it("says so when the program is outside the caller's reach", async () => {
    college();
    renderApp("/college/programs/999");

    expect(await screen.findByText(t("programs.notFound"))).toBeInTheDocument();
  });
});

describe("the exam fee", () => {
  const NO_FEE = { ...YEAR, exam_fee: [] };

  it("shows the fee in both currencies, with the way to change it", async () => {
    college();
    renderApp("/college/years/5");

    const area = await screen.findByRole("region", { name: t("examFee.heading") });
    expect(area).toHaveTextContent("30,000 ج.س");
    expect(area).toHaveTextContent("30 دولار");
    expect(within(area).getByRole("link", { name: t("examFee.change") })).toHaveAttribute(
      "href",
      "/college/years/5/exam-fee",
    );
  });

  it("says when none is set, since no exam permit is issued without it", async () => {
    college([NO_FEE]);
    renderApp("/college/years/5");

    const area = await screen.findByRole("region", { name: t("examFee.heading") });
    expect(within(area).getByText(t("examFee.none"))).toBeVisible();
  });

  it("offers no change on a closed year", async () => {
    college([CLOSED]);
    renderApp("/college/years/4");

    const area = await screen.findByRole("region", { name: t("examFee.heading") });
    expect(within(area).queryByRole("link")).toBeNull();
  });

  it("sends both currencies from the chosen date, and says it was saved", async () => {
    const server = college([NO_FEE]);
    server.on("POST", "/college/years/5/exam-fee/", () => {
      server.on("GET", "/college/years/", () => json([YEAR]));
      return json(YEAR);
    });
    const user = userEvent.setup();
    renderApp("/college/years/5/exam-fee");

    expect(await screen.findByText(t("examFee.none"))).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: /رسوم الامتحانات 2026-2027/ })).toBeVisible();
    await user.type(amountField(t("examFee.amount"), "SDG"), "٣٠٬٠٠٠");
    await user.type(amountField(t("examFee.amount"), "USD"), "30.5");
    await user.type(screen.getByLabelText(t("yearFee.from")), "2026-12-15");
    await user.click(screen.getByRole("button", { name: t("examFee.submit") }));

    expect(await screen.findByText(t("examFee.saved"))).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "2026-2027" })).toBeInTheDocument();
    expect(server.callsTo("POST", "/college/years/5/exam-fee/")[0]?.body).toEqual({
      amounts: [
        { currency: "SDG", amount: "30000.00" },
        { currency: "USD", amount: "30.50" },
      ],
      effective_from: "2026-12-15",
    });
    expect(server.callsTo("POST", "/college/years/5/registration-fee/")).toEqual([]);
  });

  it("asks for both amounts before sending anything", async () => {
    const server = college([NO_FEE]);
    const user = userEvent.setup();
    renderApp("/college/years/5/exam-fee");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "100");
    await user.click(screen.getByRole("button", { name: t("examFee.submit") }));

    expect(await screen.findAllByText(t("field.required"))).toHaveLength(1);
    expect(server.callsTo("POST", "/college/years/5/exam-fee/")).toEqual([]);
  });

  it("puts the server's word under the amount it is about", async () => {
    const server = college([NO_FEE]);
    server.on("POST", "/college/years/5/exam-fee/", () =>
      apiError(400, "VALIDATION", "تحقق من الحقول.", {
        "amounts.1.amount": ["مبلغ الدولار غير مقبول."],
      }),
    );
    const user = userEvent.setup();
    renderApp("/college/years/5/exam-fee");

    await user.type(await screen.findByRole("textbox", { name: /ج\.س/ }), "100");
    await user.type(amountField(t("examFee.amount"), "USD"), "1");
    await user.click(screen.getByRole("button", { name: t("examFee.submit") }));

    expect(await screen.findByText("مبلغ الدولار غير مقبول.")).toBeVisible();
    expect(amountField(t("examFee.amount"), "USD")).toHaveValue("1");
  });
});

describe("the kinds of certificate", () => {
  const KIND_PATH = "/college/certificate-kinds/";

  it("are reached from the college page, each with what it asks for and whether it is in use", async () => {
    college();
    const user = userEvent.setup();
    renderApp("/college");

    await user.click(await screen.findByRole("link", { name: t("certificateKinds.title") }));

    const list = await screen.findByRole("list", { name: t("certificateKinds.list") });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent?.split(t("certificateKinds.rename"))[0])).toEqual([
      `كشف درجات${t("certificateKinds.withoutPassport")}`,
      `شهادة تخرج${t("certificateKinds.withPassport")}`,
      `إفادة قديمة${t("certificateKind.inactive")}${t("certificateKinds.withoutPassport")}`,
      `نوع موقوف بلا رسوم${t("certificateKind.inactive")}${t("certificateKinds.withoutPassport")}`,
    ]);
  });

  it("are added with a tidy name and whether the passport is printed, and nothing is sent without a name", async () => {
    const server = college();
    server.on("POST", KIND_PATH, (call) => json({ ...KINDS[0], id: 9, ...(call.body as object) }, 201));
    const user = userEvent.setup();
    renderApp("/college/certificate-kinds");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(t("certificateKinds.name")) }), "   ");
    await user.click(screen.getByRole("button", { name: t("certificateKinds.addSubmit") }));
    expect(await screen.findByText(t("certificateKinds.nameRequired"))).toBeVisible();
    expect(server.callsTo("POST", KIND_PATH)).toEqual([]);

    await user.type(screen.getByRole("textbox", { name: new RegExp(t("certificateKinds.name")) }), " إفادة   قيد ");
    await user.click(screen.getByRole("checkbox", { name: t("certificateKinds.needsPassport") }));
    await user.click(screen.getByRole("button", { name: t("certificateKinds.addSubmit") }));

    expect(await screen.findByText(`${t("certificateKinds.added")} «إفادة قيد»`)).toBeVisible();
    expect(server.callsTo("POST", KIND_PATH)[0]?.body).toEqual({ name: "إفادة قيد", needs_passport: true });
    expect(screen.getByRole("checkbox", { name: t("certificateKinds.needsPassport") })).not.toBeChecked();
  });

  it("puts the server's word under the name when the kind exists", async () => {
    const server = college();
    server.on("POST", KIND_PATH, () =>
      apiError(409, "CERTIFICATE_KIND_EXISTS", "يوجد نوع شهادة بهذا الاسم."),
    );
    const user = userEvent.setup();
    renderApp("/college/certificate-kinds");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(t("certificateKinds.name")) }), "كشف درجات");
    await user.click(screen.getByRole("button", { name: t("certificateKinds.addSubmit") }));

    expect(await screen.findByText("يوجد نوع شهادة بهذا الاسم.")).toBeVisible();
  });

  it("are renamed, asked or spared the passport, and put out of use, each sending only its change", async () => {
    const server = college();
    server.on("PATCH", `${KIND_PATH}2/`, (call) => json({ ...KINDS[1], ...(call.body as object) }));
    const user = userEvent.setup();
    renderApp("/college/certificate-kinds");

    const row = (await screen.findByText("شهادة تخرج")).closest("li") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: t("certificateKinds.dropPassport") }));
    await user.click(within(row).getByRole("button", { name: t("certificateKinds.stop") }));
    await user.click(within(row).getByRole("button", { name: t("certificateKinds.rename") }));
    const renamed = within(row).getByRole("textbox", { name: t("certificateKinds.newName") });
    await user.clear(renamed);
    await user.type(renamed, "شهادة  التخرج");
    await user.click(within(row).getByRole("button", { name: t("certificateKinds.renameSubmit") }));

    await waitFor(() => expect(server.callsTo("PATCH", `${KIND_PATH}2/`)).toHaveLength(3));
    expect(server.callsTo("PATCH", `${KIND_PATH}2/`).map((call) => call.body)).toEqual([
      { needs_passport: false },
      { is_active: false },
      { name: "شهادة التخرج" },
    ]);
  });
});

describe("the fee of each kind of certificate", () => {
  it("is shown on the year for every kind in use, and a stopped kind that still has one", async () => {
    college();
    renderApp("/college/years/5");

    const list = await screen.findByRole("list", { name: t("certificateFee.heading") });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => row.firstChild?.textContent)).toEqual([
      "كشف درجات",
      "شهادة تخرج",
      "إفادة قديمة",
    ]);
    expect(rows[0]).toHaveTextContent("20,000 ج.س");
    expect(rows[1]).toHaveTextContent(t("certificateFee.none"));
    expect(within(list).getByRole("link", { name: `${t("certificateFee.change")}: شهادة تخرج` })).toHaveAttribute(
      "href",
      "/college/years/5/certificate-fee/2",
    );
  });

  it("offers no change on a closed year", async () => {
    college([CLOSED]);
    renderApp("/college/years/4");

    const list = await screen.findByRole("list", { name: t("certificateFee.heading") });
    expect(within(list).queryByRole("link")).toBeNull();
  });

  it("is set for its kind in both currencies, and the year says it was saved", async () => {
    const server = college();
    server.on("POST", "/college/years/5/certificate-fee/", () => json(YEAR));
    const user = userEvent.setup();
    renderApp("/college/years/5/certificate-fee/2");

    expect(await screen.findByText(`${t("certificateFee.kind")}: شهادة تخرج`)).toBeVisible();
    expect(screen.getByText(t("certificateFee.none"))).toBeVisible();
    await user.type(amountField(t("certificateFee.amount"), "SDG"), "٢٥٬٠٠٠");
    await user.type(amountField(t("certificateFee.amount"), "USD"), "25");
    await user.click(screen.getByRole("button", { name: t("certificateFee.submit") }));

    expect(await screen.findByText(t("certificateFee.saved"))).toBeVisible();
    expect(server.callsTo("POST", "/college/years/5/certificate-fee/")[0]?.body).toEqual({
      certificate_kind: 2,
      amounts: [
        { currency: "SDG", amount: "25000.00" },
        { currency: "USD", amount: "25.00" },
      ],
      effective_from: null,
    });
  });

  it("shows the fee in force for the kind before it is changed", async () => {
    college();
    renderApp("/college/years/5/certificate-fee/1");

    expect(await screen.findByText(`${t("certificateFee.kind")}: كشف درجات`)).toBeVisible();
    expect(screen.getByText("20,000 ج.س")).toBeVisible();
  });
});

describe("departments", () => {
  const PATH = "/college/departments/";
  const DIRECTORY = [
    { ...IT, is_active: true, program_count: 2, code_fixed: true },
    { id: 3, code: "NUR", name: "التمريض", is_active: false, program_count: 0, code_fixed: false },
  ];

  function withDirectory(): FakeServer {
    const server = college();
    server.on("GET", `${PATH}directory/`, () => json(DIRECTORY));
    return server;
  }

  const codeField = () => screen.getByRole("textbox", { name: new RegExp(t("departments.code")) });
  const nameField = () => screen.getByRole("textbox", { name: new RegExp(t("departments.name")) });

  it("are reached from the college page, stopped ones too, each with its code and programs", async () => {
    withDirectory();
    const user = userEvent.setup();
    renderApp("/college");

    await user.click(await screen.findByRole("link", { name: t("departments.title") }));

    const list = await screen.findByRole("list", { name: t("departments.list") });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("تقانة المعلومات (IT)");
    expect(rows[0]).toHaveTextContent(`${t("departments.programCount")}: 2`);
    expect(rows[0]).toHaveTextContent(t("departments.codeFixed"));
    expect(rows[1]).toHaveTextContent("التمريض (NUR)");
    expect(within(rows[1] as HTMLElement).getByText(t("department.inactive"))).toBeVisible();
    expect(within(rows[1] as HTMLElement).getByRole("button", { name: t("departments.resume") })).toBeVisible();
  });

  it("are added with the code in capitals and a tidy name, and nothing is sent out of shape", async () => {
    const server = withDirectory();
    server.on("POST", PATH, (call) =>
      json({ id: 9, is_active: true, program_count: 0, code_fixed: false, ...(call.body as object) }, 201),
    );
    const user = userEvent.setup();
    renderApp("/college/departments");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(t("departments.code")) }), "1T");
    await user.click(screen.getByRole("button", { name: t("departments.addSubmit") }));
    expect(await screen.findByText(t("departments.codeShape"))).toBeVisible();
    expect(screen.getByText(t("departments.nameRequired"))).toBeVisible();
    expect(server.callsTo("POST", PATH)).toEqual([]);

    await user.clear(codeField());
    await user.type(codeField(), " med ");
    await user.type(nameField(), " الطب   البشري ");
    await user.click(screen.getByRole("button", { name: t("departments.addSubmit") }));

    expect(await screen.findByText(`${t("departments.added")} «الطب البشري (MED)»`)).toBeVisible();
    expect(server.callsTo("POST", PATH)[0]?.body).toEqual({ code: "MED", name: "الطب البشري" });
    expect(codeField()).toHaveValue("");
  });

  it("puts the server's word under the code when another department has it", async () => {
    const server = withDirectory();
    server.on("POST", PATH, () => apiError(409, "DEPARTMENT_CODE_EXISTS", "الرمز IT لقسم «تقانة المعلومات» من قبل."));
    const user = userEvent.setup();
    renderApp("/college/departments");

    await user.type(await screen.findByRole("textbox", { name: new RegExp(t("departments.code")) }), "it");
    await user.type(nameField(), "قسم آخر");
    await user.click(screen.getByRole("button", { name: t("departments.addSubmit") }));

    expect(await screen.findByText("الرمز IT لقسم «تقانة المعلومات» من قبل.")).toBeVisible();
    expect(codeField()).toHaveAccessibleDescription(expect.stringContaining("الرمز IT"));
  });

  it("are edited and stopped, the code only while no program uses it, each sending its change", async () => {
    const server = withDirectory();
    server.on("PATCH", `${PATH}1/`, (call) => json({ ...DIRECTORY[0], ...(call.body as object) }));
    server.on("PATCH", `${PATH}3/`, (call) => json({ ...DIRECTORY[1], ...(call.body as object) }));
    const user = userEvent.setup();
    renderApp("/college/departments");

    const rows = within(await screen.findByRole("list", { name: t("departments.list") })).getAllByRole("listitem");
    const used = rows[0] as HTMLElement;
    await user.click(within(used).getByRole("button", { name: t("departments.edit") }));
    expect(within(used).queryByRole("textbox", { name: new RegExp(t("departments.newCode")) })).toBeNull();
    const renamed = within(used).getByRole("textbox", { name: t("departments.newName") });
    await user.clear(renamed);
    await user.type(renamed, "تقانة  المعلومات والاتصالات");
    await user.click(within(used).getByRole("button", { name: t("departments.save") }));
    await user.click(within(used).getByRole("button", { name: t("departments.stop") }));

    const unused = rows[1] as HTMLElement;
    await user.click(within(unused).getByRole("button", { name: t("departments.edit") }));
    const recoded = within(unused).getByRole("textbox", { name: new RegExp(t("departments.newCode")) });
    await user.clear(recoded);
    await user.type(recoded, "nrs");
    await user.click(within(unused).getByRole("button", { name: t("departments.save") }));

    await waitFor(() => expect(server.callsTo("PATCH", `${PATH}3/`)).toHaveLength(1));
    expect(server.callsTo("PATCH", `${PATH}1/`).map((call) => call.body)).toEqual([
      { name: "تقانة المعلومات والاتصالات" },
      { is_active: false },
    ]);
    expect(server.callsTo("PATCH", `${PATH}3/`)[0]?.body).toEqual({ name: "التمريض", code: "NRS" });
  });

  it("are offered from a new program's form when there is none yet", async () => {
    const server = college();
    server.on("GET", PATH, () => json([]));
    server.on("GET", `${PATH}directory/`, () => json([]));
    const user = userEvent.setup();
    renderApp("/college/programs/new");

    expect(await screen.findByText(t("programNew.noDepartments"), { exact: false })).toBeVisible();
    await user.click(screen.getByRole("link", { name: t("programNew.addDepartment") }));

    expect(await screen.findByText(t("departments.none"))).toBeVisible();
  });
});
