import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { ADMIN, listPath, renderApp, serveList, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const APPROVER = { id: 2, email: "approver@example.com", full_name: "معتمِد الأدوار", ui_theme: "system" };
const IT = { id: 1, code: "IT", name: "تقانة المعلومات" };
const CLERK = {
  id: 9,
  email: "clerk@example.com",
  full_name: "مسجل قسم التقانة",
  is_active: true,
  has_password: true,
  last_login: null,
};

function role(code: string, label: string, flags: Partial<Record<string, boolean>> = {}) {
  return {
    role: code,
    role_label: label,
    department_scoped: code === "registrar" || code === "accountant",
    single_holder: code === "finance_manager",
    can_request: false,
    can_decide: false,
    can_revoke: false,
    ...flags,
  };
}

function grant(overrides: Record<string, unknown> = {}) {
  return {
    id: 5,
    target_user: { id: 9, full_name: CLERK.full_name },
    role: "registrar",
    role_label: "مسجل القسم",
    department: IT,
    ends_at: null,
    reason: "تكليف بقسم التقانة",
    requested_by: { id: ADMIN.id, full_name: ADMIN.full_name },
    requested_at: "2026-12-01T09:00:00Z",
    status: "pending",
    status_label: "بانتظار الاعتماد",
    decided_by: null,
    decided_at: null,
    decision_note: "",
    ...overrides,
  };
}

function many(total: number) {
  return Array.from({ length: total }, (_, index) =>
    grant({ id: index + 1, reason: `سبب رقم ${index + 1}` }),
  );
}

function pager() {
  return screen.getByRole("navigation", { name: t("pager.label") });
}

/** A grant list whose content the test can change after a decision. */
function withGrants(server: FakeServer, initial: unknown[]) {
  let rows = initial;
  serveList(
    server,
    "/access/grant-requests/",
    () => rows.filter((row) => (row as { status: string }).status === "pending"),
    "status=pending",
  );
  serveList(server, "/access/grant-requests/", () => rows);
  return {
    replace(next: unknown[]) {
      rows = next;
    },
  };
}

function asApprover(): FakeServer {
  const server = serverFor(["accounts.browse", "grants.decide", "assignments.revoke"], APPROVER);
  server.on("GET", "/access/roles/", () =>
    json([
      role("registrar", "مسجل القسم", { can_decide: true }),
      role("accountant", "موظف الحسابات", { can_decide: true }),
    ]),
  );
  return server;
}

function asAdmin(): FakeServer {
  const server = serverFor(["accounts.browse", "accounts.manage", "grants.request", "assignments.revoke"]);
  server.on("GET", "/access/roles/", () =>
    json([
      role("registrar", "مسجل القسم", { can_request: true }),
      role("dean", "العميد", { can_request: true }),
    ]),
  );
  server.on("GET", "/college/departments/", () => json([IT, { id: 2, code: "BA", name: "إدارة الأعمال" }]));
  return server;
}

describe("grant requests list", () => {
  it("shows pending requests first and all of them on demand", async () => {
    const server = asApprover();
    withGrants(server, [
      grant(),
      grant({
        id: 6,
        status: "rejected",
        decided_by: { id: 2, full_name: APPROVER.full_name },
        decision_note: "لم يكتمل ملفه",
      }),
    ]);
    renderApp("/grants");

    expect(await screen.findByText(CLERK.full_name)).toBeInTheDocument();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(within(rows[0] as HTMLElement).getByText(t("grant.pending"))).toBeInTheDocument();

    await userEvent.click(screen.getByRole("radio", { name: t("grants.showAll") }));

    expect(await screen.findByText(t("grant.rejected"))).toBeInTheDocument();
    expect(screen.getByText(/لم يكتمل ملفه/)).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("approves after showing who gets which role", async () => {
    const server = asApprover();
    const list = withGrants(server, [grant()]);
    server.on("POST", "/access/grant-requests/5/approve/", () => {
      list.replace([grant({ status: "approved" })]);
      return json({ id: 40 });
    });
    const user = userEvent.setup();
    renderApp("/grants");

    await user.click(await screen.findByRole("button", { name: t("grants.approve") }));
    const dialog = await screen.findByRole("dialog", { name: t("approveDialog.title") });
    expect(dialog).toHaveTextContent("مسجل القسم");
    expect(dialog).toHaveTextContent("تقانة المعلومات");
    expect(dialog).toHaveTextContent(CLERK.full_name);
    await user.click(within(dialog).getByRole("button", { name: t("approveDialog.confirm") }));

    expect(await screen.findByText(t("grants.none"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/grant-requests/5/approve/")).toHaveLength(1);
  });

  it("keeps the dialog open with the server's reason when approval is refused", async () => {
    const server = asApprover();
    withGrants(server, [grant({ role: "accountant", role_label: "موظف الحسابات" })]);
    server.on("POST", "/access/grant-requests/5/approve/", () =>
      apiError(409, "OFFICE_MANAGER_EXISTS", "يشغل فلان هذا الدور حالياً. أنهِ تكليفه أولاً."),
    );
    const user = userEvent.setup();
    renderApp("/grants");

    await user.click(await screen.findByRole("button", { name: t("grants.approve") }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: t("approveDialog.confirm") }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("أنهِ تكليفه أولاً");
    expect(server.callsTo("POST", "/access/grant-requests/5/approve/")).toHaveLength(1);
  });

  it("rejects only with a reason", async () => {
    const server = asApprover();
    const list = withGrants(server, [grant()]);
    server.on("POST", "/access/grant-requests/5/reject/", () => {
      list.replace([]);
      return json(grant({ status: "rejected" }));
    });
    const user = userEvent.setup();
    renderApp("/grants");

    await user.click(await screen.findByRole("button", { name: t("grants.reject") }));
    const dialog = await screen.findByRole("dialog", { name: t("rejectDialog.title") });
    await user.click(within(dialog).getByRole("button", { name: t("rejectDialog.confirm") }));
    expect(within(dialog).getByText(t("field.required"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/grant-requests/5/reject/")).toHaveLength(0);

    await user.type(within(dialog).getByLabelText(t("rejectDialog.note")), "لم يكتمل ملفه");
    await user.click(within(dialog).getByRole("button", { name: t("rejectDialog.confirm") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(server.callsTo("POST", "/access/grant-requests/5/reject/")[0]?.body).toEqual({
      note: "لم يكتمل ملفه",
    });
  });

  it("does not offer a decision on a request the user prepared, received, or may not decide", async () => {
    const server = asApprover();
    withGrants(server, [
      grant({ id: 1, requested_by: { id: APPROVER.id, full_name: APPROVER.full_name } }),
      grant({ id: 2, target_user: { id: APPROVER.id, full_name: APPROVER.full_name } }),
      grant({ id: 3, role: "dean", role_label: "العميد", department: null }),
    ]);
    renderApp("/grants");

    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(3));
    expect(screen.queryByRole("button", { name: t("grants.approve") })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("grants.reject") })).not.toBeInTheDocument();
    // The one the user prepared can still be withdrawn by them.
    expect(screen.getAllByRole("button", { name: t("grants.cancel") })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: t("grants.new") })).not.toBeInTheDocument();
  });

  it("keeps the filter while paging and starts over when the filter changes", async () => {
    const server = asApprover();
    withGrants(server, [
      ...many(70),
      ...Array.from({ length: 5 }, (_, index) => grant({ id: 900 + index, status: "approved" })),
    ]);
    const user = userEvent.setup();
    renderApp("/grants");

    expect(await screen.findByText("سبب رقم 50")).toBeInTheDocument();
    expect(screen.queryByText("سبب رقم 51")).not.toBeInTheDocument();
    expect(within(pager()).getByRole("status")).toHaveTextContent("صفحة 1 من 2");

    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));
    expect(await screen.findByText("سبب رقم 70")).toBeInTheDocument();
    expect(server.callsTo("GET", listPath("/access/grant-requests/", "status=pending", 50))).toHaveLength(1);
    expect(screen.getByRole("heading", { name: t("grants.title") })).toHaveFocus();

    await user.click(screen.getByRole("radio", { name: t("grants.showAll") }));
    expect(await screen.findByText("سبب رقم 1")).toBeInTheDocument();
    expect(within(pager()).getByRole("status")).toHaveTextContent("صفحة 1 من 2");
    expect(server.callsTo("GET", listPath("/access/grant-requests/", "", 0))).toHaveLength(1);
    expect(server.callsTo("GET", listPath("/access/grant-requests/", "", 50))).toHaveLength(0);
  });

  it("goes back to a page that still has rows when a decision empties the one shown", async () => {
    const server = asApprover();
    const list = withGrants(server, many(51));
    server.on("POST", "/access/grant-requests/51/approve/", () => {
      list.replace(many(50));
      return json(grant({ id: 51, status: "approved" }));
    });
    const user = userEvent.setup();
    renderApp("/grants");

    await screen.findByText("سبب رقم 50");
    await user.click(within(pager()).getByRole("button", { name: t("pager.next") }));
    await screen.findByText("سبب رقم 51");

    await user.click(screen.getByRole("button", { name: t("grants.approve") }));
    const dialog = await screen.findByRole("dialog", { name: t("approveDialog.title") });
    await user.click(within(dialog).getByRole("button", { name: t("approveDialog.confirm") }));

    expect(await screen.findByText("سبب رقم 50")).toBeInTheDocument();
    expect(screen.queryByText(t("grants.none"))).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: t("pager.label") })).not.toBeInTheDocument();
  });

  it("lets the requester cancel a pending request", async () => {
    const server = asAdmin();
    const list = withGrants(server, [grant()]);
    server.on("POST", "/access/grant-requests/5/cancel/", () => {
      list.replace([]);
      return json(grant({ status: "cancelled" }));
    });
    const user = userEvent.setup();
    renderApp("/grants");

    expect(await screen.findByRole("link", { name: t("grants.new") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("grants.approve") })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: t("grants.cancel") }));
    const dialog = await screen.findByRole("dialog", { name: t("cancelDialog.title") });
    await user.click(within(dialog).getByRole("button", { name: t("cancelDialog.confirm") }));

    expect(await screen.findByText(t("grants.none"))).toBeInTheDocument();
  });

  it("is closed to someone with no part in grants", async () => {
    serverFor([]);
    renderApp("/grants");

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.grants") })).not.toBeInTheDocument();
  });
});

describe("requesting a grant", () => {
  function withPeople(server: FakeServer) {
    serveList(
      server,
      "/identity/users/",
      [CLERK, { ...CLERK, id: 11, full_name: "مسجل سابق", is_active: false }],
      "search=%D9%85%D8%B3%D8%AC%D9%84",
    );
    server.on("GET", "/identity/users/9/", () => json(CLERK));
  }

  it("says so when more people match than the list shows", async () => {
    const server = asAdmin();
    const filters = new URLSearchParams({ search: "موظف" }).toString();
    serveList(
      server,
      "/identity/users/",
      Array.from({ length: 60 }, (_, index) => ({
        ...CLERK,
        id: 100 + index,
        full_name: `موظف رقم ${index + 1}`,
      })),
      filters,
    );
    const user = userEvent.setup();
    renderApp("/grants/new");

    await user.click(await screen.findByLabelText(t("grantNew.employeeSearch")));
    await user.paste("موظف");

    expect(await screen.findByRole("button", { name: /موظف رقم 50/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /موظف رقم 51/ })).not.toBeInTheDocument();
    expect(screen.getByText(t("grantNew.narrow"))).toBeInTheDocument();
  });

  it("finds the employee, asks for a department only when the role needs one, and sends the request", async () => {
    const server = asAdmin();
    withPeople(server);
    withGrants(server, []);
    server.on("POST", "/access/grant-requests/", () => json(grant(), 201));
    const user = userEvent.setup();
    renderApp("/grants/new");

    await user.type(await screen.findByLabelText(t("grantNew.employeeSearch")), "مسجل");
    await user.click(await screen.findByRole("button", { name: new RegExp(CLERK.full_name) }));
    expect(screen.queryByRole("button", { name: /مسجل سابق/ })).not.toBeInTheDocument();
    expect(screen.getByText(t("grantNew.selected"))).toBeInTheDocument();

    expect(screen.queryByLabelText(t("grantNew.department"))).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "dean");
    expect(screen.queryByLabelText(t("grantNew.department"))).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "registrar");
    await user.selectOptions(await screen.findByLabelText(t("grantNew.department")), "1");
    await user.type(screen.getByLabelText(t("grantNew.reason")), "تكليف بقسم التقانة");
    await user.click(screen.getByRole("button", { name: t("grantNew.submit") }));

    expect(await screen.findByText(t("grants.created"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/grant-requests/")[0]?.body).toEqual({
      target_user_id: 9,
      role: "registrar",
      department_id: 1,
      ends_at: null,
      reason: "تكليف بقسم التقانة",
    });
  });

  it("starts with the employee chosen when opened from their account", async () => {
    const server = asAdmin();
    withPeople(server);
    server.on("POST", "/access/grant-requests/", () => json(grant(), 201));
    withGrants(server, []);
    const user = userEvent.setup();
    renderApp("/grants/new?user=9");

    expect(await screen.findByText(CLERK.full_name)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "dean");
    await user.type(screen.getByLabelText(t("grantNew.endsOn")), "2027-06-30");
    await user.type(screen.getByLabelText(t("grantNew.reason")), "تكليف مؤقت");
    await user.click(screen.getByRole("button", { name: t("grantNew.submit") }));

    await screen.findByText(t("grants.created"));
    expect(server.callsTo("POST", "/access/grant-requests/")[0]?.body).toEqual({
      target_user_id: 9,
      role: "dean",
      department_id: null,
      ends_at: "2027-06-30T23:59:59+02:00",
      reason: "تكليف مؤقت",
    });
  });

  it("asks for what is missing and shows why the server refused", async () => {
    const server = asAdmin();
    withPeople(server);
    server.on("POST", "/access/grant-requests/", () =>
      apiError(409, "ALREADY_ASSIGNED", "للموظف تكليف قائم بهذا الدور والنطاق."),
    );
    const user = userEvent.setup();
    renderApp("/grants/new");

    await user.click(await screen.findByRole("button", { name: t("grantNew.submit") }));
    expect(screen.getByText(t("grantNew.chooseEmployee"))).toBeInTheDocument();
    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(server.callsTo("POST", "/access/grant-requests/")).toHaveLength(0);

    await user.type(screen.getByLabelText(t("grantNew.employeeSearch")), "مسجل");
    await user.click(await screen.findByRole("button", { name: new RegExp(CLERK.full_name) }));
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "registrar");
    await user.type(screen.getByLabelText(t("grantNew.reason")), "توزيع");
    await user.click(screen.getByRole("button", { name: t("grantNew.submit") }));

    expect(await screen.findByRole("alert")).toHaveTextContent("تكليف قائم");
  });

  it("is closed to someone who may decide but not request", async () => {
    asApprover();
    renderApp("/grants/new");

    expect(await screen.findByRole("heading", { name: t("home.roles") })).toBeInTheDocument();
  });
});

describe("granting directly while the role approver is suspended", () => {
  function asDirectAdmin(): FakeServer {
    const server = serverFor([
      "accounts.browse",
      "accounts.manage",
      "grants.request",
      "grants.direct",
      "assignments.revoke",
    ]);
    server.on("GET", "/access/roles/", () =>
      json([
        role("registrar", "مسجل القسم", { can_request: true, can_grant_directly: true }),
        role("system_admin", "مدير النظام", { can_request: true }),
      ]),
    );
    server.on("GET", "/college/departments/", () => json([IT]));
    server.on("GET", "/identity/users/9/", () => json(CLERK));
    return server;
  }

  it("grants at once and lands on the account with the new assignment", async () => {
    const server = asDirectAdmin();
    const assignment = {
      id: 31,
      user: { id: 9, full_name: CLERK.full_name },
      role: "registrar",
      role_label: "مسجل القسم",
      department: IT,
      starts_at: "2026-12-09T09:00:00Z",
      ends_at: null,
      granted_by: { id: ADMIN.id, full_name: ADMIN.full_name },
      grant_reason: "تكليف بقسم التقانة",
      is_open: true,
      revoked_at: null,
      revoked_by: null,
      revoke_reason: "",
    };
    let held: unknown[] = [];
    serveList(server, "/access/assignments/", () => held, "user=9&open=true");
    server.on("POST", "/access/direct-grants/", () => {
      held = [assignment];
      return json(assignment, 201);
    });
    const user = userEvent.setup();
    renderApp("/grants/new?user=9");

    expect(await screen.findByRole("heading", { name: t("grantNew.directTitle") })).toBeInTheDocument();
    await screen.findByText(CLERK.full_name);
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "registrar");
    await user.selectOptions(await screen.findByLabelText(t("grantNew.department")), "1");
    await user.type(screen.getByLabelText(t("grantNew.directReason")), "تكليف بقسم التقانة");
    await user.click(screen.getByRole("button", { name: t("grantNew.grantNow") }));

    expect(await screen.findByText(t("accountDetail.granted"))).toBeInTheDocument();
    expect(
      await screen.findByText(`${t("accountDetail.grantedBy")} ${ADMIN.full_name}`),
    ).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/grant-requests/")).toHaveLength(0);
    expect(server.callsTo("POST", "/access/direct-grants/")[0]?.body).toEqual({
      target_user_id: 9,
      role: "registrar",
      department_id: 1,
      ends_at: null,
      reason: "تكليف بقسم التقانة",
    });
  });

  it("still sends a sensitive role as a request, and says it will wait", async () => {
    const server = asDirectAdmin();
    withGrants(server, []);
    server.on("POST", "/access/grant-requests/", () => json(grant({ role: "system_admin" }), 201));
    const user = userEvent.setup();
    renderApp("/grants/new?user=9");

    await screen.findByText(CLERK.full_name);
    await user.selectOptions(screen.getByLabelText(t("grantNew.role")), "system_admin");
    expect(screen.getByText(t("grantNew.notDirect"))).toBeInTheDocument();
    await user.type(screen.getByLabelText(t("grantNew.reason")), "إدارة النظام");
    await user.click(screen.getByRole("button", { name: t("grantNew.submit") }));

    expect(await screen.findByText(t("grants.created"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/access/direct-grants/")).toHaveLength(0);
    expect(server.callsTo("POST", "/access/grant-requests/")).toHaveLength(1);
  });

  it("grants a pending request at once from the list, with the request's own terms", async () => {
    const server = asDirectAdmin();
    const sensitiveRequest = grant({
      id: 6,
      role: "system_admin",
      role_label: "مدير النظام",
      department: null,
    });
    const list = withGrants(server, [grant(), sensitiveRequest]);
    server.on("POST", "/access/direct-grants/", () => {
      list.replace([grant({ status: "cancelled" }), sensitiveRequest]);
      return json({ id: 41 }, 201);
    });
    const user = userEvent.setup();
    renderApp("/grants");

    const sensitive = await screen.findByRole("listitem", { name: /مدير النظام/ });
    expect(within(sensitive).queryByRole("button", { name: t("grants.grantNow") })).toBeNull();
    expect(within(sensitive).getByRole("button", { name: t("grants.cancel") })).toBeInTheDocument();

    const clerks = screen.getByRole("listitem", { name: /مسجل القسم/ });
    await user.click(within(clerks).getByRole("button", { name: t("grants.grantNow") }));
    const dialog = await screen.findByRole("dialog", { name: t("grantNowDialog.title") });
    expect(dialog).toHaveTextContent(CLERK.full_name);
    await user.click(within(dialog).getByRole("button", { name: t("grantNowDialog.confirm") }));

    await waitFor(() =>
      expect(screen.queryByRole("listitem", { name: /مسجل القسم/ })).not.toBeInTheDocument(),
    );
    expect(server.callsTo("POST", "/access/direct-grants/")[0]?.body).toEqual({
      target_user_id: 9,
      role: "registrar",
      department_id: 1,
      ends_at: null,
      reason: "تكليف بقسم التقانة",
    });
    expect(server.callsTo("POST", "/access/grant-requests/5/approve/")).toHaveLength(0);
  });

  it("tells a suspended approver why there is nothing to decide", async () => {
    serverFor(["accounts.browse", "grants.suspended"], APPROVER);
    renderApp("/");

    expect(await screen.findByText(t("home.approverSuspended"))).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("task.decideGrants") })).not.toBeInTheDocument();
  });
});
