import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { YEAR } from "../test/students";

const CHIEF = ["college.manage"];
const WHY = "توقف الدراسة بسبب الحرب";
const STOPPED = {
  ...YEAR,
  id: 9,
  start_year: 2023,
  name: "2023-2024",
  status: "closed",
  status_label: "مغلق",
  studied: false,
  not_studied_reason: WHY,
  close_reference: "قرار المجلس 4",
  closed_at: "2026-12-13T09:00:00Z",
};

function college(years: unknown[]): FakeServer {
  const server = serverFor(CHIEF);
  server.on("GET", "/college/years/", () => json(years));
  return server;
}

describe("a year the college did not study in", () => {
  it("is listed as not studied, with why instead of a fee", async () => {
    college([YEAR, STOPPED]);
    renderApp("/college");

    const list = await screen.findByRole("list", { name: t("years.list") });
    const [, stopped] = await within(list).findAllByRole("listitem");
    expect(within(stopped as HTMLElement).getByText(t("year.notStudied"))).toBeVisible();
    expect(within(stopped as HTMLElement).getByText(WHY)).toBeVisible();
    expect(within(stopped as HTMLElement).queryByText(`${t("years.fee")}:`)).toBeNull();
  });

  it("shows on its page why, on what reference, and nothing to change", async () => {
    college([YEAR, STOPPED]);
    renderApp("/college/years/9");

    expect(await screen.findByText(t("yearNotStudied.note"))).toBeVisible();
    expect(screen.getByText(`${t("yearNotStudied.reasonIs")}: ${WHY}`)).toBeVisible();
    expect(screen.getByText(new RegExp(`${t("year.closeReference")}: قرار المجلس 4`))).toBeVisible();
    expect(screen.getByText(t("year.notStudied"))).toBeVisible();
    expect(screen.queryByRole("heading", { name: t("years.fee") })).toBeNull();
    expect(screen.queryByRole("link", { name: t("year.changeFee") })).toBeNull();
  });

  it("is recorded from the years page with its year, why and reference", async () => {
    const server = college([YEAR]);
    server.on("POST", "/college/years/not-studied/", () => json(STOPPED, 201));
    const user = userEvent.setup();
    renderApp("/college");

    await user.click(await screen.findByRole("link", { name: t("years.recordNotStudied") }));
    expect(await screen.findByRole("heading", { level: 1, name: t("yearNotStudied.title") })).toBeVisible();
    expect(screen.getByText(t("yearNotStudied.confirm"))).toBeVisible();
    await user.type(screen.getByRole("textbox", { name: new RegExp(`^${t("yearNew.startYear")}`) }), "2023");
    await user.type(screen.getByRole("textbox", { name: new RegExp(`^${t("yearNotStudied.reason")}`) }), WHY);
    await user.type(screen.getByRole("textbox", { name: new RegExp(`^${t("yearNotStudied.reference")}`) }), "قرار المجلس 4");
    server.on("GET", "/college/years/", () => json([YEAR, STOPPED]));
    await user.click(screen.getByRole("button", { name: t("yearNotStudied.submit") }));

    expect(await screen.findByText(t("yearNotStudied.done"))).toBeVisible();
    const [sent] = server.callsTo("POST", "/college/years/not-studied/");
    expect(sent?.body).toEqual({ start_year: 2023, reason: WHY, reference: "قرار المجلس 4" });
  });

  it("asks for every field before sending anything", async () => {
    const server = college([YEAR]);
    const user = userEvent.setup();
    renderApp("/college/years/not-studied");

    await user.click(await screen.findByRole("button", { name: t("yearNotStudied.submit") }));

    expect(await screen.findAllByText(t("field.required"))).toHaveLength(3);
    expect(server.callsTo("POST", "/college/years/not-studied/")).toHaveLength(0);
  });

  it("says when the year exists already and leads to it", async () => {
    const server = college([YEAR]);
    server.on("POST", "/college/years/not-studied/", () =>
      apiError(409, "YEAR_EXISTS", "العام 2026-2027 موجود من قبل.", {}),
    );
    const user = userEvent.setup();
    renderApp("/college/years/not-studied");
    await user.type(await screen.findByRole("textbox", { name: new RegExp(`^${t("yearNew.startYear")}`) }), "2026");
    await user.type(screen.getByRole("textbox", { name: new RegExp(`^${t("yearNotStudied.reason")}`) }), WHY);
    await user.type(screen.getByRole("textbox", { name: new RegExp(`^${t("yearNotStudied.reference")}`) }), "قرار");

    await user.click(screen.getByRole("button", { name: t("yearNotStudied.submit") }));

    expect(await screen.findByText(/العام 2026-2027 موجود من قبل/)).toBeVisible();
    await waitFor(() => expect(server.callsTo("POST", "/college/years/not-studied/")).toHaveLength(1));
  });
});
