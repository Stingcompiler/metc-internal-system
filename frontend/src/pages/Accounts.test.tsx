import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { ADMIN, listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const MANAGE = ["accounts.browse", "accounts.manage", "grants.request", "assignments.revoke"];
const CLERK = {
  id: 9,
  email: "clerk@example.com",
  full_name: "مسجل قسم التقانة",
  is_active: true,
  has_password: false,
  last_login: null,
};
const REGISTRAR = {
  id: 40,
  user: { id: 9, full_name: CLERK.full_name },
  role: "registrar",
  role_label: "مسجل القسم",
  department: { id: 1, code: "IT", name: "تقانة المعلومات" },
  starts_at: "2026-11-01T08:00:00Z",
  ends_at: null,
  is_open: true,
  revoked_at: null,
  revoked_by: null,
  revoke_reason: "",
};

function withClerk(server: FakeServer, account = CLERK, assignments = [REGISTRAR]) {
  let current = account;
  let held = assignments;
  server.on("GET", "/identity/users/9/", () => json(current));
  serveList(server, "/access/assignments/", () => held, "user=9&open=true");
  return {
    set(next: Partial<typeof CLERK>) {
      current = { ...current, ...next };
    },
    clearAssignments() {
      held = [];
    },
  };
}

function staff(total: number) {
  return Array.from({ length: total }, (_, index) => ({
    ...CLERK,
    id: 100 + index,
    email: `staff${index + 1}@example.com`,
    full_name: `موظف رقم ${index + 1}`,
  }));
}

function pager() {
  return screen.getByRole("navigation", { name: t("pager.label") });
}

describe("navigation", () => {
  it("offers the accounts page only to those who may browse accounts", async () => {
    serverFor([]);
    renderApp("/accounts");

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.accounts") })).not.toBeInTheDocument();
  });

  it("marks the current page in the navigation", async () => {
    const server = serverFor(MANAGE);
    serveList(server, "/identity/users/", [CLERK]);
    renderApp("/accounts");

    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    await waitFor(() =>
      expect(within(nav).getByRole("link", { name: t("nav.accounts") })).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );
    expect(within(nav).getByRole("link", { name: t("nav.home") })).not.toHaveAttribute(
      "aria-current",
    );
  });
});

describe("accounts list", () => {
  it("lists accounts with their state and searches on the server", async () => {
    const server = serverFor(MANAGE);
    serveList(server, "/identity/users/", [
      CLERK,
      { ...CLERK, id: 10, full_name: "محاسب", has_password: true, is_active: false },
    ]);
    serveList(server, "/identity/users/", [CLERK], "search=%D9%85%D8%B3%D8%AC%D9%84");
    renderApp("/accounts");

    expect(await screen.findByText(CLERK.full_name)).toBeInTheDocument();
    expect(screen.getByText(t("account.noPassword"))).toBeInTheDocument();
    expect(screen.getByText(t("account.inactive"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: t("accounts.new") })).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(t("accounts.search")), "مسجل");

    await waitFor(() => expect(screen.queryByText("محاسب")).not.toBeInTheDocument());
    expect(screen.getByText(CLERK.full_name)).toBeInTheDocument();
  });

  it("reaches every account when there are more than one page holds", async () => {
    const server = serverFor(MANAGE);
    serveList(server, "/identity/users/", staff(120));
    const user = userEvent.setup();
    renderApp("/accounts");

    expect(await screen.findByText("موظف رقم 50")).toBeInTheDocument();
    expect(screen.queryByText("موظف رقم 51")).not.toBeInTheDocument();
    expect(within(pager()).getByRole("status")).toHaveTextContent("صفحة 1 من 3");
    expect(within(pager()).getByRole("button", { name: t("pager.previous") })).toBeDisabled();

    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));
    expect(await screen.findByText("موظف رقم 51")).toBeInTheDocument();
    expect(screen.queryByText("موظف رقم 50")).not.toBeInTheDocument();
    expect(within(pager()).getByRole("status")).toHaveTextContent("صفحة 2 من 3");
    // The reader is taken back to the top of the list, not left at its end.
    expect(screen.getByRole("heading", { name: t("accounts.title") })).toHaveFocus();

    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));
    expect(await screen.findByText("موظف رقم 120")).toBeInTheDocument();
    expect(within(pager()).getByRole("button", { name: t("pager.next") })).toBeDisabled();

    await user.click(within(pager()).getByRole("button", { name: t("pager.previous") }));
    expect(await screen.findByText("موظف رقم 51")).toBeInTheDocument();
    expect(server.callsTo("GET", listPath("/identity/users/", "", 100))).toHaveLength(1);
  });

  it("offers no paging when one page holds every account", async () => {
    const server = serverFor(MANAGE);
    serveList(server, "/identity/users/", staff(50));
    renderApp("/accounts");

    expect(await screen.findByText("موظف رقم 50")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: t("pager.label") })).not.toBeInTheDocument();
  });

  it("starts from the first page again when the search changes", async () => {
    const server = serverFor(MANAGE);
    const filters = new URLSearchParams({ search: "رقم" }).toString();
    serveList(server, "/identity/users/", staff(120));
    serveList(server, "/identity/users/", staff(60), filters);
    const user = userEvent.setup();
    renderApp("/accounts");

    await screen.findByText("موظف رقم 50");
    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));
    await screen.findByText("موظف رقم 51");

    await user.click(screen.getByLabelText(t("accounts.search")));
    await user.paste("رقم");

    await waitFor(() =>
      expect(within(pager()).getByRole("status")).toHaveTextContent("صفحة 1 من 2"),
    );
    expect(screen.getByText("موظف رقم 1")).toBeInTheDocument();
    expect(server.callsTo("GET", listPath("/identity/users/", filters, 0))).toHaveLength(1);
    expect(server.callsTo("GET", listPath("/identity/users/", filters, 50))).toHaveLength(0);
  });

  it("hides account management from someone who may only browse", async () => {
    const server = serverFor(["accounts.browse", "grants.decide", "assignments.revoke"]);
    serveList(server, "/identity/users/", [CLERK]);
    withClerk(server);
    renderApp("/accounts");

    await screen.findByText(CLERK.full_name);
    expect(screen.queryByRole("link", { name: t("accounts.new") })).not.toBeInTheDocument();

    await userEvent.click(screen.getByText(CLERK.full_name));
    await screen.findByRole("heading", { name: CLERK.full_name });
    expect(screen.queryByRole("button", { name: t("accountDetail.issueCode") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("accountDetail.deactivate") })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("accountDetail.revoke") })).toBeInTheDocument();
  });
});

describe("creating an account", () => {
  async function fill(name: string, email: string) {
    const user = userEvent.setup();
    const nameField = await screen.findByLabelText(t("accountNew.fullName"));
    if (name) await user.type(nameField, name);
    if (email) await user.type(screen.getByLabelText(t("login.email")), email);
    await user.click(screen.getByRole("button", { name: t("accountNew.submit") }));
  }

  it("creates the account and opens it with the next step explained", async () => {
    const server = serverFor(MANAGE);
    server.on("POST", "/identity/users/", () => json(CLERK, 201));
    withClerk(server, CLERK, []);
    renderApp("/accounts/new");

    await fill(CLERK.full_name, CLERK.email);

    expect(await screen.findByText(t("accountDetail.created"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/identity/users/")[0]?.body).toEqual({
      full_name: CLERK.full_name,
      email: CLERK.email,
    });
  });

  it("asks for missing fields, then shows why the server refused", async () => {
    const server = serverFor(MANAGE);
    server.on("POST", "/identity/users/", () => apiError(409, "EMAIL_TAKEN", "يوجد حساب بهذا البريد."));
    renderApp("/accounts/new");

    await fill("", "");
    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(server.callsTo("POST", "/identity/users/")).toHaveLength(0);

    await fill(CLERK.full_name, CLERK.email);
    expect(await screen.findByRole("alert")).toHaveTextContent("يوجد حساب بهذا البريد.");
  });

  it("is closed to someone who may not manage accounts", async () => {
    serverFor(["accounts.browse"]);
    renderApp("/accounts/new");

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });
});

describe("account detail", () => {
  it("issues a setup code and shows a link that keeps the code out of server logs", async () => {
    const server = serverFor(MANAGE);
    withClerk(server);
    server.on("POST", "/identity/users/9/password-setup/", () =>
      json({ code: "abc123-def456", valid_for_hours: 24 }),
    );
    const user = userEvent.setup();
    renderApp("/accounts/9");

    await user.click(await screen.findByRole("button", { name: t("accountDetail.issueCode") }));

    const dialog = await screen.findByRole("dialog", { name: t("codeDialog.title") });
    const link = within(dialog).getByLabelText(t("codeDialog.link")) as HTMLInputElement;
    expect(link.value).toBe(
      `${window.location.origin}/set-password#email=clerk%40example.com&code=abc123-def456`,
    );
    expect(link.value.split("#")[0]).not.toContain("abc123");

    await user.click(within(dialog).getByRole("button", { name: t("common.copy") }));
    expect(await navigator.clipboard.readText()).toBe(link.value);
    expect(within(dialog).getByRole("button", { name: t("common.copied") })).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: t("common.close") }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("deactivates only with a reason and shows the new state", async () => {
    const server = serverFor(MANAGE);
    const clerk = withClerk(server);
    server.on("POST", "/identity/users/9/deactivate/", () => {
      clerk.set({ is_active: false });
      return json({ ...CLERK, is_active: false });
    });
    const user = userEvent.setup();
    renderApp("/accounts/9");

    await user.click(await screen.findByRole("button", { name: t("accountDetail.deactivate") }));
    const dialog = await screen.findByRole("dialog", { name: t("deactivateDialog.title") });
    await user.click(within(dialog).getByRole("button", { name: t("deactivateDialog.confirm") }));
    expect(within(dialog).getByText(t("field.required"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/identity/users/9/deactivate/")).toHaveLength(0);

    await user.type(within(dialog).getByLabelText(t("deactivateDialog.reason")), "انتهاء الخدمة");
    await user.click(within(dialog).getByRole("button", { name: t("deactivateDialog.confirm") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByText(t("account.inactive"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/identity/users/9/deactivate/")[0]?.body).toEqual({
      reason: "انتهاء الخدمة",
    });
    expect(screen.getByRole("button", { name: t("accountDetail.activate") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("accountDetail.issueCode") })).not.toBeInTheDocument();
  });

  it("keeps the dialog open with the server's reason when a deactivation is refused", async () => {
    const server = serverFor(MANAGE);
    withClerk(server);
    server.on("POST", "/identity/users/9/deactivate/", () =>
      apiError(409, "LAST_ESSENTIAL_HOLDER", "هذا آخر حساب نشط بدور «معتمِد الأدوار»."),
    );
    const user = userEvent.setup();
    renderApp("/accounts/9");

    await user.click(await screen.findByRole("button", { name: t("accountDetail.deactivate") }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(t("deactivateDialog.reason")), "خروج");
    await user.click(within(dialog).getByRole("button", { name: t("deactivateDialog.confirm") }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("آخر حساب نشط");
    expect(screen.getByText(t("account.active"))).toBeInTheDocument();
  });

  it("reactivates an inactive account", async () => {
    const server = serverFor(MANAGE);
    const clerk = withClerk(server, { ...CLERK, is_active: false });
    server.on("POST", "/identity/users/9/activate/", () => {
      clerk.set({ is_active: true });
      return json(CLERK);
    });
    renderApp("/accounts/9");

    await userEvent.click(await screen.findByRole("button", { name: t("accountDetail.activate") }));

    expect(await screen.findByText(t("account.active"))).toBeInTheDocument();
  });

  it("ends an assignment with a reason", async () => {
    const server = serverFor(MANAGE);
    const clerk = withClerk(server);
    server.on("POST", "/access/assignments/40/revoke/", () => {
      clerk.clearAssignments();
      return json({ ...REGISTRAR, is_open: false });
    });
    const user = userEvent.setup();
    renderApp("/accounts/9");

    expect(await screen.findByText("مسجل القسم")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("accountDetail.revoke") }));
    const dialog = await screen.findByRole("dialog", { name: t("revokeDialog.title") });
    expect(dialog).toHaveTextContent(CLERK.full_name);
    await user.type(within(dialog).getByLabelText(t("revokeDialog.reason")), "نُقل لقسم آخر");
    await user.click(within(dialog).getByRole("button", { name: t("revokeDialog.confirm") }));

    expect(await screen.findByText(t("accountDetail.noAssignments"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/assignments/40/revoke/")[0]?.body).toEqual({
      reason: "نُقل لقسم آخر",
    });
  });

  it("reaches every assignment of an account that holds more than a page of them", async () => {
    const server = serverFor(MANAGE);
    withClerk(
      server,
      CLERK,
      Array.from({ length: 60 }, (_, index) => ({
        ...REGISTRAR,
        id: 100 + index,
        department: { id: index + 1, code: `D${index + 1}`, name: `قسم رقم ${index + 1}` },
      })),
    );
    const user = userEvent.setup();
    renderApp("/accounts/9");

    expect(await screen.findByText(/قسم رقم 50 /)).toBeInTheDocument();
    expect(screen.queryByText(/قسم رقم 51 /)).not.toBeInTheDocument();

    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));

    expect(await screen.findByText(/قسم رقم 51 /)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: t("accountDetail.revoke") })).toHaveLength(10);
    expect(screen.getByRole("heading", { name: t("accountDetail.assignments") })).toHaveFocus();
  });

  it("does not offer an administrator actions on their own account", async () => {
    const server = serverFor(MANAGE);
    server.on("GET", `/identity/users/${ADMIN.id}/`, () =>
      json({ ...CLERK, id: ADMIN.id, email: ADMIN.email, full_name: ADMIN.full_name, has_password: true }),
    );
    serveList(server, "/access/assignments/", [], `user=${ADMIN.id}&open=true`);
    renderApp(`/accounts/${ADMIN.id}`);

    await screen.findByRole("heading", { name: ADMIN.full_name });
    expect(screen.queryByRole("button", { name: t("accountDetail.deactivate") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("accountDetail.issueCode") })).not.toBeInTheDocument();
  });

  it("explains when the account cannot be loaded", async () => {
    const server = serverFor(MANAGE);
    server.on("GET", "/identity/users/77/", () =>
      apiError(404, "NOT_FOUND", "السجل المطلوب غير موجود أو خارج نطاقك."),
    );
    serveList(server, "/access/assignments/", [], "user=77&open=true");
    renderApp("/accounts/77");

    expect(await screen.findByRole("alert")).toHaveTextContent("غير موجود");
    expect(screen.getByRole("link", { name: t("common.back") })).toBeInTheDocument();
  });
});
