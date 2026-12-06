import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const MANAGER = ["treasury.read", "treasury.keep", "expenses.spend", "expenses.types"];
const KEEPER = ["treasury.read", "treasury.keep", "expenses.spend"];
const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];

const TYPES = "/expenses/types/";

interface Kind {
  id: number;
  name: string;
  is_active: boolean;
  created_by: string;
  created_at: string;
}

function kind(id: number, name: string, is_active = true): Kind {
  return { id, name, is_active, created_by: "المدير المالي", created_at: "2026-12-04T09:00:00Z" };
}

/** A server that keeps the kinds as the API does: added, renamed and stopped in place. */
function office(permissions = MANAGER, start: Kind[] = []): FakeServer {
  const kinds = [...start];
  const server = serverFor(permissions);
  server.on("GET", TYPES, () =>
    json([...kinds].sort((a, b) => Number(b.is_active) - Number(a.is_active))),
  );
  server.on("POST", TYPES, (call) => {
    const { name } = call.body as { name: string };
    if (kinds.some((row) => row.name === name)) {
      return apiError(409, "EXPENSE_TYPE_EXISTS", `نوع المصروف «${name}» موجود من قبل.`);
    }
    const added = kind(kinds.length + 1, name);
    kinds.push(added);
    return json(added, 201);
  });
  for (const row of start) {
    server.on("PATCH", `${TYPES}${row.id}/`, (call) => {
      Object.assign(row, call.body);
      return json(row);
    });
  }
  return server;
}

const nameField = () => screen.getByRole("textbox", { name: new RegExp(`^${t("expenseTypes.name")}`) });
const list = () => screen.findByRole("list", { name: t("expenseTypes.list") });
const rowOf = async (name: string) =>
  within(await list())
    .getAllByRole("listitem")
    .find((item) => item.textContent?.startsWith(name)) as HTMLElement;

const TITLES = [
  "expenseRequests.title",
  "expenseRequests.new",
  "expenseVouchers.title",
  "expenseTypes.title",
] as const;

describe("expense types", () => {
  it("is reached from the expenses item, for those who spend", async () => {
    office(KEEPER, [kind(1, "وقود")]);
    renderApp("/");

    await userEvent.click(await screen.findByRole("link", { name: t("nav.expenses") }));
    await userEvent.click(await screen.findByRole("link", { name: t("expenseTypes.title") }));

    expect(await screen.findByRole("heading", { level: 1, name: t("expenseTypes.title") })).toBeVisible();
    expect(await list()).toHaveTextContent("وقود");
  });

  it("offers the expenses places as tiles, each named by its title alone", async () => {
    office(KEEPER);
    renderApp("/expenses");

    const main = await screen.findByRole("main");
    await within(main).findByRole("heading", { level: 1, name: t("expenses.title") });
    const tiles = within(main).getAllByRole("link");
    expect(tiles.map((tile) => tile.getAttribute("href"))).toEqual([
      "/expenses/requests",
      "/expenses/requests/new",
      "/expenses/vouchers",
      "/expenses/types",
    ]);
    // The icon is drawn and hidden from a screen reader, so each link reads as its title.
    expect(tiles.map((tile) => tile.textContent)).toEqual(TITLES.map((title) => t(title)));
    for (const tile of tiles) {
      expect(tile.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    }
    TITLES.forEach((title) => {
      expect(within(main).getByRole("link", { name: t(title) })).toBeInTheDocument();
    });
  });

  it("is not offered to those who do not spend", async () => {
    office(ACCOUNTANT);
    renderApp("/expenses/types");

    expect(await screen.findByRole("heading", { level: 1 })).not.toHaveTextContent(
      t("expenseTypes.title"),
    );
    expect(screen.queryByRole("link", { name: t("nav.expenses") })).not.toBeInTheDocument();
  });

  it("lets the finance manager add a kind, tidied as the server keeps it", async () => {
    const server = office();
    renderApp("/expenses/types");
    expect(await screen.findByText(t("expenseTypes.none"))).toBeVisible();

    await userEvent.type(nameField(), "  صيانة   المباني ");
    await userEvent.click(screen.getByRole("button", { name: t("expenseTypes.addSubmit") }));

    expect(await screen.findByText(`${t("expenseTypes.added")} «صيانة المباني»`)).toBeVisible();
    expect(server.callsTo("POST", TYPES).map((call) => call.body)).toEqual([
      { name: "صيانة المباني" },
    ]);
    expect(await list()).toHaveTextContent("صيانة المباني");
    expect(nameField()).toHaveValue("");
  });

  it("refuses an empty or overlong name before sending", async () => {
    const server = office();
    renderApp("/expenses/types");
    const add = await screen.findByRole("button", { name: t("expenseTypes.addSubmit") });

    await userEvent.type(nameField(), "   ");
    await userEvent.click(add);
    expect(await screen.findByText(t("expenseTypes.nameRequired"))).toBeVisible();

    await userEvent.clear(nameField());
    await userEvent.type(nameField(), "س".repeat(121));
    await userEvent.click(add);
    expect(await screen.findByText(t("expenseTypes.nameTooLong"))).toBeVisible();

    await userEvent.clear(nameField());
    await userEvent.type(nameField(), "س".repeat(120));
    await userEvent.click(add);
    expect(await screen.findByText(`${t("expenseTypes.added")} «${"س".repeat(120)}»`)).toBeVisible();
    expect(server.callsTo("POST", TYPES)).toHaveLength(1);
  });

  it("shows the server's word when the name is taken", async () => {
    office(MANAGER, [kind(1, "وقود")]);
    renderApp("/expenses/types");

    await userEvent.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("expenseTypes.name")}`) }), "وقود");
    await userEvent.click(screen.getByRole("button", { name: t("expenseTypes.addSubmit") }));

    expect(await screen.findByText("نوع المصروف «وقود» موجود من قبل.")).toBeVisible();
    expect(nameField()).toHaveAttribute("aria-invalid", "true");
  });

  it("renames a kind in place, and cancelling keeps its name", async () => {
    const server = office(MANAGER, [kind(1, "قرطاسيه"), kind(2, "وقود")]);
    renderApp("/expenses/types");
    const row = await rowOf("قرطاسيه");

    await userEvent.click(within(row).getByRole("button", { name: t("expenseTypes.rename") }));
    const field = within(row).getByRole("textbox", { name: t("expenseTypes.newName") });
    await userEvent.clear(field);
    await userEvent.type(field, "شيء آخر");
    await userEvent.click(within(row).getByRole("button", { name: t("common.cancel") }));
    expect(server.callsTo("PATCH", `${TYPES}1/`)).toHaveLength(0);

    await userEvent.click(within(row).getByRole("button", { name: t("expenseTypes.rename") }));
    const again = within(row).getByRole("textbox", { name: t("expenseTypes.newName") });
    expect(again).toHaveValue("قرطاسيه");
    await userEvent.clear(again);
    await userEvent.type(again, " قرطاسية ");
    await userEvent.click(within(row).getByRole("button", { name: t("expenseTypes.renameSubmit") }));

    expect(server.callsTo("PATCH", `${TYPES}1/`).map((call) => call.body)).toEqual([
      { name: "قرطاسية" },
    ]);
    expect(await within(await list()).findByText("قرطاسية")).toBeVisible();
    expect(server.callsTo("PATCH", `${TYPES}2/`)).toHaveLength(0);
  });

  it("refuses an empty new name before sending", async () => {
    const server = office(MANAGER, [kind(1, "وقود")]);
    renderApp("/expenses/types");
    const row = await rowOf("وقود");

    await userEvent.click(within(row).getByRole("button", { name: t("expenseTypes.rename") }));
    await userEvent.clear(within(row).getByRole("textbox", { name: t("expenseTypes.newName") }));
    await userEvent.click(within(row).getByRole("button", { name: t("expenseTypes.renameSubmit") }));

    expect(await within(row).findByText(t("expenseTypes.nameRequired"))).toBeVisible();
    expect(server.callsTo("PATCH", `${TYPES}1/`)).toHaveLength(0);
  });

  it("puts a kind out of use and back, marked while stopped", async () => {
    const server = office(MANAGER, [kind(1, "وقود")]);
    renderApp("/expenses/types");

    await userEvent.click(
      within(await rowOf("وقود")).getByRole("button", { name: t("expenseTypes.stop") }),
    );
    const stopped = await within(await rowOf("وقود")).findByText(t("expenseType.inactive"));
    expect(stopped).toBeVisible();

    await userEvent.click(
      within(await rowOf("وقود")).getByRole("button", { name: t("expenseTypes.resume") }),
    );
    expect(await within(await list()).findByRole("button", { name: t("expenseTypes.stop") })).toBeVisible();
    expect(screen.queryByText(t("expenseType.inactive"))).not.toBeInTheDocument();
    expect(server.callsTo("PATCH", `${TYPES}1/`).map((call) => call.body)).toEqual([
      { is_active: false },
      { is_active: true },
    ]);
  });

  it("shows a refused change on its row", async () => {
    const server = office(MANAGER, [kind(1, "وقود")]);
    server.on("PATCH", `${TYPES}1/`, () =>
      apiError(403, "ROLE_REQUIRED", "أنواع المصروفات يحددها المدير المالي."),
    );
    renderApp("/expenses/types");

    await userEvent.click(
      within(await rowOf("وقود")).getByRole("button", { name: t("expenseTypes.stop") }),
    );

    expect(
      await within(await rowOf("وقود")).findByText("أنواع المصروفات يحددها المدير المالي."),
    ).toBeVisible();
  });

  it("lets those who spend read the kinds without changing them", async () => {
    office(KEEPER, [kind(1, "وقود"), kind(2, "قديم", false)]);
    renderApp("/expenses/types");

    expect(await rowOf("قديم")).toHaveTextContent(t("expenseType.inactive"));
    expect(within(await list()).queryByRole("button")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: t("expenseTypes.addSubmit") })).toBeNull();
  });

  it("tells a reader on the expenses page who keeps the kinds", async () => {
    office(KEEPER);
    renderApp("/expenses");

    expect(await screen.findByText(t("expenseTypes.readOnly"))).toBeVisible();
  });

  it("does not tell the finance manager that someone else keeps them", async () => {
    office(MANAGER);
    renderApp("/expenses");

    expect(await screen.findByRole("link", { name: t("expenseTypes.title") })).toBeVisible();
    expect(screen.queryByText(t("expenseTypes.readOnly"))).not.toBeInTheDocument();
  });
});
