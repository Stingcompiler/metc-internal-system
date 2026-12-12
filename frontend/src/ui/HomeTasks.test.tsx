import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";

async function tasks() {
  const heading = await screen.findByRole("heading", { name: t("home.tasks") });
  const section = heading.closest("section")!;
  return within(section)
    .getAllByRole("link")
    .map((link) => [link.textContent, link.getAttribute("href")]);
}

describe("the home page's tasks", () => {
  it("offers a registrar admitting, finding a student and asking for a certificate, in that order", async () => {
    serverFor(["students.read", "students.write"]);
    renderApp("/");

    expect(await tasks()).toEqual([
      [t("task.admit"), "/students/new"],
      [t("task.findStudent"), "/students"],
      [t("task.certificate"), "/certificates/new"],
    ]);
  });

  it("offers a collector collecting and a paper receipt, and nothing of the registry's", async () => {
    serverFor(["students.read", "payments.collect"]);
    renderApp("/");

    expect(await tasks()).toEqual([
      [t("task.findStudent"), "/students"],
      [t("task.collect"), "/permits"],
      [t("task.paperReceipt"), "/receipts/paper/new"],
    ]);
  });

  it("offers the dean the requests waiting for a decision, and nothing to prepare", async () => {
    serverFor(["expenses.decide"]);
    renderApp("/");

    expect(await tasks()).toEqual([[t("task.deanDecides"), "/expenses/requests"]]);
  });

  it("offers a task only with every permission its page asks for", async () => {
    // Approving spending is done from the spending pages, which ask for spending too.
    serverFor(["expenses.approve"]);
    renderApp("/");

    await screen.findByText(t("home.noRoles"));
    expect(screen.queryByRole("link", { name: t("task.approveSpending") })).not.toBeInTheDocument();
  });

  it("names no tasks for someone who has none", async () => {
    serverFor([]);
    renderApp("/");

    await screen.findByText(t("home.noRoles"));
    expect(screen.queryByRole("heading", { name: t("home.tasks") })).not.toBeInTheDocument();
  });
});
