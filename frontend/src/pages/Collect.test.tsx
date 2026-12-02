import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { page, renderApp, serveList, serverFor } from "../test/app";
import { CANCELLED, PERMIT, REPLACED } from "../test/permits";
import { RECEIPT } from "../test/receipts";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";
import { OPEN_SESSION } from "../test/treasury";

const ACCOUNTANT = ["students.read", "treasury.read", "payments.collect"];
const FINANCE = ["students.read", "treasury.read", "treasury.keep", "payments.collect"];
const REGISTRAR = ["students.read", "students.write"];

/** An accountant at the counter: the permit to collect, and today's box open or not. */
function counter(permissions = ACCOUNTANT, permit: unknown = PERMIT, open: unknown = OPEN_SESSION) {
  const server = serverFor(permissions);
  server.on("GET", "/permits/21/", () => json(permit));
  server.on("GET", "/treasury/sessions/?status=open&limit=1&offset=0", () =>
    json(page(open ? [open] : [])),
  );
  server.on("GET", "/payments/receipts/51/", () => json(RECEIPT));
  return server;
}

function collecting(server: FakeServer) {
  return server.calls
    .filter((call) => call.method === "POST" && call.path === "/payments/receipts/")
    .map((call) => call.body as Record<string, unknown>);
}

const cash = () => screen.getByRole("textbox", { name: new RegExp(t("collect.cash")) });

describe("collecting a permit", () => {
  it("takes the whole amount in cash from the permit and shows the receipt", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () => json(RECEIPT, 201));
    const user = userEvent.setup();
    renderApp("/permits/21");

    await user.click(await screen.findByRole("link", { name: t("permit.collect") }));
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
      `${t("collect.title")} 4`,
    );
    await user.type(cash(), "٣٥٠٬٠٠٠");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(`${t("receipt.title")} 1`);
    const [sent] = collecting(server);
    expect(sent).toMatchObject({
      permit_id: 21,
      parts: [{ method: "cash", currency: "SDG", amount: "350000.00" }],
    });
    expect(sent?.attempt_key).toMatch(/^[A-Za-z0-9_-]{16,80}$/);
    const paid = screen.getByRole("region", { name: t("receipt.allocations") });
    expect(within(paid).getAllByRole("listitem")).toHaveLength(2);
    expect(paid).toHaveTextContent(`${t("receipt.remainingNow")}: ٣٥٠٬٠٠٠ ج.س`);
    expect(screen.getByRole("link", { name: "٢ ديسمبر ٢٠٢٦" })).toHaveAttribute(
      "href",
      "/treasury/sessions/8",
    );
  });

  it("is not offered to the registry", async () => {
    counter(REGISTRAR);
    renderApp("/permits/21");

    expect(await screen.findByRole("button", { name: t("permit.cancel") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("permit.collect") })).toBeNull();
  });

  it("takes neither part of the permit nor more, and says by how much", async () => {
    const server = counter();
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.click(await screen.findByRole("button", { name: t("collect.submit") }));
    expect(await screen.findByText(t("field.required"))).toBeInTheDocument();
    await user.type(cash(), "300000");
    expect(screen.getByText(`${t("cash.difference")}:`, { exact: false })).toHaveTextContent(
      "-٥٠٬٠٠٠ ج.س",
    );
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("collect.wholeOnly"))).toBeInTheDocument();
    expect(collecting(server)).toHaveLength(0);
  });

  it("checks a lost answer with the same command instead of posting a second", async () => {
    const server = counter();
    let tries = 0;
    server.on("POST", "/payments/receipts/", () =>
      tries++ === 0 ? apiError(502, "BAD_GATEWAY", "تعذّر الوصول") : json(RECEIPT, 201),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(t("attempt.lost"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("collect.submit") })).toBeNull();
    expect(cash()).toHaveAttribute("readonly");
    await user.click(screen.getByRole("button", { name: t("attempt.check") }));

    expect(await screen.findByText(t("receipt.collectedDone"))).toBeInTheDocument();
    const [first, second] = collecting(server);
    expect(second).toEqual(first);
  });

  it("leads to the receipt of a permit collected meanwhile", async () => {
    const server = counter();
    server.on("POST", "/payments/receipts/", () =>
      json(
        {
          code: "PERMIT_COLLECTED",
          message: "حُصِّل الإذن 4 من قبل بالإيصال 1.",
          field_errors: {},
          current_state: { receipt_id: 51, receipt_number: 1 },
        },
        409,
      ),
    );
    const user = userEvent.setup();
    renderApp("/permits/21/collect");

    await user.type(await screen.findByRole("textbox", { name: /المقبوض نقداً/ }), "350000");
    await user.click(screen.getByRole("button", { name: t("collect.submit") }));

    expect(await screen.findByText(/حُصِّل الإذن 4 من قبل/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("collect.openReceipt") })).toHaveAttribute(
      "href",
      "/receipts/51",
    );
  });

  it("takes no cash while the box is closed, and offers its keeper to open it", async () => {
    counter(FINANCE, PERMIT, null);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.boxClosed"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("cash.openBox") })).toHaveAttribute(
      "href",
      "/treasury/open",
    );
    expect(screen.queryByRole("button", { name: t("collect.submit") })).toBeNull();
  });

  it("does not offer an accountant to open the closed box", async () => {
    counter(ACCOUNTANT, PERMIT, null);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.boxClosed"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("cash.openBox") })).toBeNull();
  });

  it("collects no replaced permit, and leads to the replacement", async () => {
    counter(ACCOUNTANT, REPLACED);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.not.replaced"), { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: `${t("permit.replacement")} 5` })).toHaveAttribute(
      "href",
      "/permits/22/collect",
    );
    expect(screen.queryByRole("textbox", { name: /المقبوض نقداً/ })).toBeNull();
  });

  it("collects no cancelled permit", async () => {
    counter(ACCOUNTANT, CANCELLED);
    renderApp("/permits/21/collect");

    expect(await screen.findByText(t("collect.not.cancelled"))).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /المقبوض نقداً/ })).toBeNull();
  });
});

describe("receipts", () => {
  it("are reached from a collected permit", async () => {
    const server = counter(ACCOUNTANT, { ...PERMIT, state: "collected" });
    serveList(server, "/payments/receipts/", [RECEIPT], "permit=21");
    server.on("GET", "/payments/receipts/?permit=21&limit=1&offset=0", () =>
      json(page([RECEIPT])),
    );
    renderApp("/permits/21");

    expect(await screen.findByRole("link", { name: `${t("receipt.title")} 1` })).toHaveAttribute(
      "href",
      "/receipts/51",
    );
    expect(screen.queryByRole("link", { name: t("permit.collect") })).toBeNull();
  });

  it("are listed and searched", async () => {
    const server = serverFor(ACCOUNTANT);
    serveList(server, "/payments/receipts/", [RECEIPT]);
    serveList(server, "/payments/receipts/", [], "q=%D8%B3%D8%A7%D8%B1%D8%A9");
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("link", { name: t("nav.receipts") }));
    const list = await screen.findByRole("list", { name: t("receipts.list") });
    expect(await within(list).findByRole("link")).toHaveAttribute("href", "/receipts/51");
    await user.type(screen.getByRole("searchbox", { name: t("receipts.search") }), "سارة");
    await user.click(screen.getByRole("button", { name: t("common.search") }));

    expect(await screen.findByText(t("receipts.noMatch"))).toBeInTheDocument();
  });

  it("answer one out of reach as not found", async () => {
    const server = serverFor(ACCOUNTANT);
    server.on("GET", "/payments/receipts/99/", () => apiError(404, "NOT_FOUND", "غير موجود"));
    renderApp("/receipts/99");

    expect(await screen.findByText(t("receipt.notFound"))).toBeInTheDocument();
  });

  it("are not in the registry's navigation", async () => {
    serverFor(REGISTRAR);
    renderApp("/");

    await screen.findByRole("link", { name: t("nav.students") });
    expect(screen.queryByRole("link", { name: t("nav.receipts") })).toBeNull();
  });
});
