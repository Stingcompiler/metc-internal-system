import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Charge } from "../api/students";
import { t } from "../i18n";
import { listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { REGISTRATION_FEE, STATEMENT, STUDENT, TUITION, charge } from "../test/students";
import { discountable, discountOf } from "./DiscountTuition";

const GRANTS = ["students.read", "students.write", "discounts.grant"];
const DELEGATIONS = "/access/discount-delegations/";
const MINE = listPath(DELEGATIONS, "registrar=1&in_force=true");
const DISCOUNT = "/fees/charges/32/discount/";

const DELEGATION = {
  id: 5,
  registrar: { id: 1, full_name: "مدير النظام" },
  max_percent: "30.00",
  valid_from: "2026-12-01",
  valid_to: "2026-12-31",
  reference: "قرار ١٢",
  granted_by: { id: 2, full_name: "الشؤون العلمية" },
  granted_at: "2026-12-01T08:00:00Z",
  in_force: true,
  revoked_at: null,
  revoked_by: null,
  revoke_reason: "",
};

/** The first term's tuition, 300,000, after a 25% discount: 75,000 off, 125,000 left. */
const DISCOUNTED = {
  ...STATEMENT,
  terms: STATEMENT.terms.map((entry, index) =>
    index === 0
      ? {
          ...entry,
          charges: entry.charges.map((one) =>
            one.id === 32
              ? {
                  ...one,
                  original: "300000.00",
                  discount: "75000.00",
                  discount_given: {
                    id: 8,
                    percent: "25.00",
                    amount: "75000.00",
                    reason: "تفوّق أكاديمي",
                    decided_by: { id: 1, full_name: "مدير النظام" },
                    decided_at: "2026-12-05T09:00:00Z",
                  },
                  net: "225000.00",
                  remaining: "125000.00",
                }
              : one,
          ),
        }
      : entry,
  ),
};

function desk(permissions = GRANTS, delegations: unknown[] = [DELEGATION]): FakeServer {
  const server = serverFor(permissions);
  server.on("GET", "/students/3/", () => json(STUDENT));
  server.on("GET", "/fees/enrollments/9/statement/", () => json(STATEMENT));
  server.on("GET", "/students/enrollments/9/decisions/", () => json([]));
  // Served as the API does, a page at a time.
  serveList(server, DELEGATIONS, delegations, "registrar=1&in_force=true");
  serveList(server, "/permits/", [], "enrollment=9");
  return server;
}

async function term(name: RegExp) {
  return screen.findByRole("region", { name });
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  const first = await term(/الفصل الأول/);
  await user.click(await within(first).findByRole("button", { name: t("discount.action") }));
  return screen.findByRole("dialog", { name: new RegExp(t("discount.title")) });
}

describe("what a percent takes off", () => {
  it.each([
    ["300000.00", "25.00", "75000.00"],
    ["600.50", "12.50", "75.06"],
    ["600.50", "10.00", "60.05"],
    ["100.00", "33.33", "33.33"],
    ["0.10", "5.00", "0.01"],
    ["9007199254740993.01", "50.00", "4503599627370496.51"],
  ])("%s at %s%% is %s, rounded half up to the cent", (original, percent, off) => {
    expect(discountOf(original, percent)).toBe(off);
  });
});

describe("what can be reduced", () => {
  it("is tuition still owed and not reduced yet", () => {
    const tuition = charge(1, TUITION, "300000.00", "0.00", "300000.00") as Charge;
    expect(discountable(tuition)).toBe(true);
    expect(discountable(charge(2, REGISTRATION_FEE, "50000.00", "0.00", "50000.00") as Charge)).toBe(false);
    // Relieved in full: nothing left to reduce.
    expect(discountable({ ...tuition, net: "0.00", remaining: "0.00" })).toBe(false);
    const reduced = DISCOUNTED.terms[0]?.charges.find((one) => one.id === 32);
    expect(reduced && discountable(reduced as Charge)).toBe(false);
  });
});

describe("reducing a term's tuition", () => {
  it("is offered on each tuition not reduced yet, to a registrar with a delegation in force", async () => {
    desk();
    renderApp("/students/3");

    for (const name of [/الفصل الأول/, /الفصل الثاني/]) {
      // Tuition only: the registration fee is owed in full.
      expect(await within(await term(name)).findAllByRole("button", { name: t("discount.action") })).toHaveLength(1);
    }
  });

  it("is not offered without a delegation in force, nor without the permission", async () => {
    const without = desk(GRANTS, []);
    const first = renderApp("/students/3");
    await term(/الفصل الأول/);
    await waitFor(() => expect(without.callsTo("GET", MINE)).toHaveLength(1));
    expect(screen.queryByRole("button", { name: t("discount.action") })).toBeNull();
    first.unmount();

    const reader = desk(["students.read", "students.write"]);
    renderApp("/students/3");
    await term(/الفصل الأول/);
    expect(screen.queryByRole("button", { name: t("discount.action") })).toBeNull();
    expect(reader.callsTo("GET", MINE)).toHaveLength(0);
  });

  it("says the ceiling and what the percent takes off, and sends it with its key", async () => {
    const server = desk();
    let answered = 0;
    server.on("POST", DISCOUNT, () => {
      if (answered++ === 0) {
        return apiError(503, "UNAVAILABLE", "الخادم مشغول");
      }
      return json(DISCOUNTED, 201);
    });
    const user = userEvent.setup();
    renderApp("/students/3");

    const dialog = await openDialog(user);
    expect(dialog).toHaveTextContent(`${t("discount.ceiling")} ٣٠٪`);
    expect(dialog).toHaveTextContent("٣٠٠٬٠٠٠ ج.س");
    await user.type(within(dialog).getByLabelText(t("discount.percent")), "٢٥");
    expect(within(dialog).getByRole("status")).toHaveTextContent(
      `${t("statement.discount")}: ٧٥٬٠٠٠ ج.س · ${t("discount.netAfter")}: ٢٢٥٬٠٠٠ ج.س`,
    );
    await user.type(within(dialog).getByLabelText(t("discount.reason")), " تفوّق أكاديمي ");
    await user.click(within(dialog).getByRole("button", { name: t("discount.confirm") }));
    expect(await within(dialog).findByText("الخادم مشغول")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: t("discount.confirm") }));

    await waitFor(() => expect(server.callsTo("POST", DISCOUNT)).toHaveLength(2));
    const [first, again] = server.callsTo("POST", DISCOUNT) as unknown as [{ body: Record<string, string> }, { body: Record<string, string> }];
    expect(first.body).toMatchObject({ percent: "25.00", reason: "تفوّق أكاديمي" });
    // Sent again with the same key, so the server never reduces the item twice.
    expect(again.body.attempt_key).toBe(first.body.attempt_key);
    expect(first.body.attempt_key).toBeTruthy();

    const after = await term(/الفصل الأول/);
    expect(await within(after).findByText(t("discount.done"))).toBeVisible();
    expect(after).toHaveTextContent(`${t("statement.discount")} ٢٥٪: ٧٥٬٠٠٠ ج.س`);
    expect(after).toHaveTextContent("تفوّق أكاديمي");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("refuses above the ceiling, a percent that is none, and no reason, before sending", async () => {
    const server = desk();
    const user = userEvent.setup();
    renderApp("/students/3");

    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: t("discount.confirm") }));
    expect(within(dialog).getByText(t("discount.percentInvalid"))).toBeVisible();
    expect(within(dialog).getByText(t("discount.reasonRequired"))).toBeVisible();

    await user.type(within(dialog).getByLabelText(t("discount.percent")), "30.5");
    await user.type(within(dialog).getByLabelText(t("discount.reason")), "سبب");
    await user.click(within(dialog).getByRole("button", { name: t("discount.confirm") }));
    expect(within(dialog).getByText(`${t("discount.aboveCeiling")} ٣٠٪`)).toBeVisible();
    // Nothing is worked out above the ceiling.
    expect(within(dialog).queryByRole("status")).toBeNull();

    await user.clear(within(dialog).getByLabelText(t("discount.percent")));
    await user.type(within(dialog).getByLabelText(t("discount.percent")), "30");
    expect(within(dialog).getByRole("status")).toHaveTextContent("٩٠٬٠٠٠ ج.س");
    expect(server.callsTo("POST", DISCOUNT)).toHaveLength(0);
  });

  it("says why the college refused it", async () => {
    const server = desk();
    server.on("POST", DISCOUNT, () =>
      apiError(409, "PAID_BEYOND_DISCOUNT", "سُدِّد من دراسة هذا الفصل أكثر مما يبقى بعد التخفيض."),
    );
    const user = userEvent.setup();
    renderApp("/students/3");

    const dialog = await openDialog(user);
    await user.type(within(dialog).getByLabelText(t("discount.percent")), "10");
    await user.type(within(dialog).getByLabelText(t("discount.reason")), "سبب");
    await user.click(within(dialog).getByRole("button", { name: t("discount.confirm") }));
    expect(await within(dialog).findByText("سُدِّد من دراسة هذا الفصل أكثر مما يبقى بعد التخفيض.")).toBeVisible();
  });

  it("is not offered again on a tuition already reduced", async () => {
    const server = desk();
    server.on("GET", "/fees/enrollments/9/statement/", () => json(DISCOUNTED));
    renderApp("/students/3");

    const first = await term(/الفصل الأول/);
    await within(await term(/الفصل الثاني/)).findByRole("button", { name: t("discount.action") });
    expect(within(first).queryByRole("button", { name: t("discount.action") })).toBeNull();
    expect(first).toHaveTextContent(`${t("statement.discount")} ٢٥٪: ٧٥٬٠٠٠ ج.س`);
  });
});
