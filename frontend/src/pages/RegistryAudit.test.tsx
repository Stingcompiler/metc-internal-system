import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { renderApp, serveList, serverFor } from "../test/app";

const ENROLLED = {
  id: 7,
  at: "2026-12-01T09:30:00Z",
  action: "students.registration.open",
  summary: "قيّد طالباً في الفصل الأول",
  actor: { id: 9, full_name: "مسجل قسم التقانة" },
};
const OPENED = {
  id: 8,
  at: "2026-12-02T07:00:00Z",
  action: "college.year.open",
  summary: "فتح العام 2026-2027",
  actor: { id: 3, full_name: "كبير المسجلين" },
};

describe("registry audit", () => {
  it("is offered only to whoever may read it", async () => {
    serverFor(["students.read", "students.write"]);
    renderApp("/audit");

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.audit") })).not.toBeInTheDocument();
  });

  it("lists what the office did, who did it and when, and searches on the server", async () => {
    const server = serverFor(["audit.registry"]);
    serveList(server, "/audit/registry/", [OPENED, ENROLLED]);
    serveList(server, "/audit/registry/", [ENROLLED], "search=%D9%82%D9%8A%D9%91%D8%AF");
    renderApp("/audit");

    expect(await screen.findByRole("heading", { name: t("audit.title") })).toBeInTheDocument();
    const rows = await screen.findAllByRole("listitem");
    const opened = rows.find((row) => within(row).queryByText(OPENED.summary));
    expect(opened).toBeDefined();
    expect(within(opened!).getByText("كبير المسجلين")).toBeInTheDocument();
    expect(within(opened!).getByText(formatDateTime(OPENED.at))).toBeInTheDocument();
    expect(screen.getByText(ENROLLED.summary)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(t("audit.search")), "قيّد");

    expect(await screen.findByText(`${t("audit.count")}: 1`)).toBeInTheDocument();
    expect(screen.queryByText(OPENED.summary)).not.toBeInTheDocument();
  });

  it("says so when the office has done nothing yet", async () => {
    const server = serverFor(["audit.registry"]);
    serveList(server, "/audit/registry/", []);
    renderApp("/audit");

    expect(await screen.findByText(t("audit.none"))).toBeInTheDocument();
  });
});
