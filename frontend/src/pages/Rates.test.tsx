import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { CURRENCIES } from "../test/treasury";

const FINANCE = ["treasury.read", "treasury.keep", "rates.set", "payments.collect"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const [SDG, USD] = CURRENCIES;

function rate(id: number, value: string, at: string, note = "") {
  return { id, currency: "USD", rate: value, effective_at: at, set_by: "سلمى عثمان", note };
}

const CURRENT = rate(3, "2500.000000", "2026-12-01T08:00:00Z", "نشرة البنك المركزي");
const BEFORE = [rate(2, "2400.500000", "2026-11-15T08:00:00Z"), rate(1, "2300.000000", "2026-11-01T08:00:00Z")];

function board(server: FakeServer, current: unknown = CURRENT, history: unknown[] = BEFORE) {
  server.on("GET", "/treasury/rates/", () =>
    json({ base: SDG, currencies: [{ currency: USD, current, history }] }),
  );
}

const usd = () => screen.findByRole("region", { name: "دولار أمريكي" });
const typed = () => screen.getByRole("textbox", { name: /السعر الجديد/ });

describe("the approved rates", () => {
  it("shows an accountant the rate that holds and the ones before, and sets nothing", async () => {
    const server = serverFor(ACCOUNTANT);
    board(server);
    renderApp("/treasury/rates");

    const card = await usd();
    expect(card).toHaveTextContent("١ دولار = ٢٬٥٠٠ ج.س");
    expect(card).toHaveTextContent("سلمى عثمان");
    expect(card).toHaveTextContent("نشرة البنك المركزي");
    const before = within(card).getByRole("list", { name: `${t("rates.history")} دولار أمريكي` });
    const [later, earlier, ...more] = within(before).getAllByRole("listitem");
    expect(more).toEqual([]);
    expect(later).toHaveTextContent(/^١ دولار = ٢٬٤٠٠٫٥ ج.س/);
    expect(earlier).toHaveTextContent(/^١ دولار = ٢٬٣٠٠ ج.س/);
    expect(screen.getByText(new RegExp("جنيه سوداني"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("rates.set") })).toBeNull();
  });

  it("says when a currency has no rate yet, and lists no earlier ones", async () => {
    const server = serverFor(ACCOUNTANT);
    board(server, null, []);
    renderApp("/treasury/rates");

    const card = await usd();
    expect(within(card).getByText(t("rates.none"))).toBeInTheDocument();
    expect(within(card).queryByRole("list")).toBeNull();
  });

  it("is reached from the treasury page", async () => {
    const server = serverFor(ACCOUNTANT);
    board(server);
    server.on("GET", "/treasury/sessions/?status=open&limit=1&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    server.on("GET", "/treasury/sessions/?limit=20&offset=0", () =>
      json({ count: 0, next: null, previous: null, results: [] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury");

    await user.click(await screen.findByRole("link", { name: t("cash.rates") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("rates.title") })).toBeVisible();
  });

  it("is not open to a registrar", async () => {
    serverFor(["students.read", "students.write"]);
    renderApp("/treasury/rates");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("rates.title"),
    );
  });
});

describe("approving a rate", () => {
  it("confirms the new rate against the current one, sends it as text, and shows it", async () => {
    const server = serverFor(FINANCE);
    board(server);
    const approved = rate(4, "2650.250000", "2026-12-04T09:00:00Z", "سعر السوق");
    server.on("POST", "/treasury/rates/", () => {
      board(server, approved, [CURRENT, ...BEFORE]);
      return json(approved, 201);
    });
    const user = userEvent.setup();
    renderApp("/treasury/rates");

    await usd();
    await user.type(typed(), "٢٬٦٥٠٫٢٥");
    await user.type(screen.getByRole("textbox", { name: t("rates.note") }), "  سعر السوق ");
    await user.click(screen.getByRole("button", { name: t("rates.set") }));

    const dialog = await screen.findByRole("dialog", { name: t("rates.setTitle") });
    expect(within(dialog).getByText(t("rates.newRate")).nextSibling).toHaveTextContent(
      "١ دولار = ٢٬٦٥٠٫٢٥ ج.س",
    );
    expect(within(dialog).getByText(t("rates.current")).nextSibling).toHaveTextContent(
      "١ دولار = ٢٬٥٠٠ ج.س",
    );
    expect(server.callsTo("POST", "/treasury/rates/")).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: t("rates.set") }));

    expect(await screen.findByText(/٢٬٦٥٠٫٢٥/, { selector: "p span" })).toBeVisible();
    expect(server.callsTo("POST", "/treasury/rates/").map((call) => call.body)).toEqual([
      { currency: "USD", rate: "2650.250000", note: "سعر السوق" },
    ]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(typed()).toHaveValue("");
  });

  it("refuses a rate that is not one before asking anything", async () => {
    const server = serverFor(FINANCE);
    board(server);
    const user = userEvent.setup();
    renderApp("/treasury/rates");

    await usd();
    await user.type(typed(), "0");
    await user.click(screen.getByRole("button", { name: t("rates.set") }));

    expect(typed()).toHaveAccessibleDescription(new RegExp(t("rates.invalid")));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(server.callsTo("POST", "/treasury/rates/")).toHaveLength(0);
  });

  it("keeps the dialog open with the server's refusal of an unchanged rate", async () => {
    const server = serverFor(FINANCE);
    board(server);
    server.on("POST", "/treasury/rates/", () =>
      apiError(409, "RATE_UNCHANGED", "السعر النافذ لدولار أمريكي هو 2500.000000 من قبل."),
    );
    const user = userEvent.setup();
    renderApp("/treasury/rates");

    await usd();
    await user.type(typed(), "2500");
    await user.click(screen.getByRole("button", { name: t("rates.set") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("rates.set") }));

    expect(await within(dialog).findByText(/من قبل/)).toBeVisible();
  });

  it("closes the dialog to show a field error under the rate", async () => {
    const server = serverFor(FINANCE);
    board(server);
    server.on("POST", "/treasury/rates/", () =>
      apiError(400, "INVALID_INPUT", "تحقق من الحقول.", { rate: ["السعر أكبر من صفر."] }),
    );
    const user = userEvent.setup();
    renderApp("/treasury/rates");

    await usd();
    await user.type(typed(), "2600");
    await user.click(screen.getByRole("button", { name: t("rates.set") }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: t("rates.set") }),
    );

    expect(await screen.findByText("السعر أكبر من صفر.")).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(typed()).toHaveAccessibleDescription(/السعر أكبر من صفر/);
  });
});
