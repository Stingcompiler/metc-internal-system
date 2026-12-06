import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { dayAfter, formatDate } from "../design/format";
import { t } from "../i18n";
import { renderApp, serverFor } from "../test/app";
import { apiError, json } from "../test/server";
import type { FakeServer } from "../test/server";

const ACADEMIC = ["certificates.decide", "discounts.delegate"];
const LIST = "/reports/discount-delegations/";
const GRANT = "/access/discount-delegations/";
const REGISTRARS = "/access/discount-delegations/registrars/";

const PEOPLE = [
  { id: 2, full_name: "سارة المسجلة", departments: ["إدارة الأعمال", "تقانة المعلومات"] },
  { id: 3, full_name: "كبير المسجلين", departments: [] },
];

const IN_FORCE = {
  delegation: 5,
  registrar_name: "سارة المسجلة",
  max_percent: "30.00",
  valid_from: "2026-12-01",
  valid_to: "2026-12-31",
  reference: "قرار 12",
  granted_by_name: "عميد الشؤون العلمية",
  state: "in_force",
  revoked_at: null,
  revoke_reason: "",
  used_count: 2,
  highest_percent: "25.00",
  used: [{ currency: "SDG", amount: "75000.00" }],
};
const UPCOMING = { ...IN_FORCE, delegation: 6, registrar_name: "هدى المسجلة", state: "upcoming", used_count: 0, used: [] };
const ENDED = { ...IN_FORCE, delegation: 3, registrar_name: "يوسف المسجل", state: "ended" };
const REVOKED = {
  ...IN_FORCE,
  delegation: 4,
  registrar_name: "خالد المسجل",
  state: "revoked",
  revoked_at: "2026-11-20T09:00:00Z",
  revoke_reason: "انتهى الغرض",
  used_count: 0,
  used: [],
};

function listOf(rows: unknown[]) {
  return { extracted_at: "2026-12-05T10:00:00Z", in_force_only: false, delegations: rows };
}

function delegations(rows: unknown[] = [UPCOMING, IN_FORCE, REVOKED, ENDED]): FakeServer {
  const server = serverFor(ACADEMIC);
  server.on("GET", LIST, () => json(listOf(rows)));
  server.on("GET", REGISTRARS, () => json(PEOPLE));
  return server;
}

function form() {
  return screen.getByRole("form", { name: t("delegations.grant") });
}

function rowOf(name: RegExp) {
  return screen.getByRole("listitem", { name });
}

describe("granting a delegation", () => {
  it("delegates the chosen registrar up to a ceiling, for some days, by a decision", async () => {
    const server = delegations([]);
    server.on("POST", GRANT, () =>
      json(
        {
          id: 9,
          registrar: { id: 2, full_name: "سارة المسجلة" },
          max_percent: "12.50",
          valid_from: dayAfter(0),
          valid_to: "2027-01-31",
          reference: "قرار 20",
          granted_by: { id: 1, full_name: "عميد الشؤون العلمية" },
          granted_at: "2026-12-05T10:00:00Z",
          in_force: true,
          revoked_at: null,
          revoked_by: null,
          revoke_reason: "",
        },
        201,
      ),
    );
    const user = userEvent.setup();
    renderApp("/delegations");
    await screen.findByText(t("delegations.none"));

    const select = within(form()).getByLabelText(t("delegations.registrar"));
    // Each registrar with the departments they write in, or all of them.
    expect(within(select).getByRole("option", { name: "سارة المسجلة · إدارة الأعمال، تقانة المعلومات" })).toBeInTheDocument();
    expect(within(select).getByRole("option", { name: `كبير المسجلين · ${t("delegations.allDepartments")}` })).toBeInTheDocument();
    await user.selectOptions(select, "2");
    await user.type(within(form()).getByLabelText(t("delegations.ceiling")), "١٢٫٥");
    expect(within(form()).getByLabelText(t("delegations.from"))).toHaveValue(dayAfter(0));
    await user.type(within(form()).getByLabelText(t("delegations.to")), "2027-01-31");
    await user.type(within(form()).getByLabelText(t("delegations.reference")), "  قرار 20 ");
    await user.click(within(form()).getByRole("button", { name: t("delegations.submit") }));

    await waitFor(() => expect(server.callsTo("POST", GRANT)).toHaveLength(1));
    expect(server.callsTo("POST", GRANT)[0]?.body).toEqual({
      registrar_id: 2,
      max_percent: "12.50",
      valid_from: dayAfter(0),
      valid_to: "2027-01-31",
      reference: "قرار 20",
    });
    expect(
      await within(form()).findByText(`${t("delegations.granted")}سارة المسجلة ${t("delegations.upTo")} 12.5%`),
    ).toBeInTheDocument();
    // The list is read again with the new delegation in it.
    await waitFor(() => expect(server.callsTo("GET", LIST).length).toBeGreaterThan(1));
    expect(within(form()).getByLabelText(t("delegations.reference"))).toHaveValue("");
  });

  it("says what is missing or wrong before sending anything", async () => {
    const server = delegations([]);
    const user = userEvent.setup();
    renderApp("/delegations");
    await screen.findByText(t("delegations.none"));

    await user.click(within(form()).getByRole("button", { name: t("delegations.submit") }));
    expect(within(form()).getByText(t("delegations.registrarRequired"))).toBeInTheDocument();
    expect(within(form()).getByText(t("delegations.ceilingInvalid"))).toBeInTheDocument();
    expect(within(form()).getAllByText(t("delegations.dayRequired"))).toHaveLength(1);
    expect(within(form()).getByText(t("delegations.referenceRequired"))).toBeInTheDocument();

    await user.selectOptions(within(form()).getByLabelText(t("delegations.registrar")), "3");
    await user.type(within(form()).getByLabelText(t("delegations.ceiling")), "150");
    await user.type(within(form()).getByLabelText(t("delegations.to")), "2020-01-01");
    await user.type(within(form()).getByLabelText(t("delegations.reference")), "قرار");
    await user.click(within(form()).getByRole("button", { name: t("delegations.submit") }));
    expect(within(form()).getByText(t("delegations.ceilingInvalid"))).toBeInTheDocument();
    expect(within(form()).getByText(t("delegations.periodInvalid"))).toBeInTheDocument();
    expect(within(form()).queryByText(t("delegations.registrarRequired"))).toBeNull();

    expect(server.callsTo("POST", GRANT)).toHaveLength(0);
  });

  it("says why the college refused it", async () => {
    const server = delegations([]);
    server.on("POST", GRANT, () =>
      apiError(409, "DELEGATION_OVERLAP", "لسارة المسجلة تفويض قائم. يُسحب أولاً ثم يُمنح غيره."),
    );
    const user = userEvent.setup();
    renderApp("/delegations");
    await screen.findByText(t("delegations.none"));

    await user.selectOptions(within(form()).getByLabelText(t("delegations.registrar")), "2");
    await user.type(within(form()).getByLabelText(t("delegations.ceiling")), "20");
    await user.type(within(form()).getByLabelText(t("delegations.to")), "2027-01-31");
    await user.type(within(form()).getByLabelText(t("delegations.reference")), "قرار");
    await user.click(within(form()).getByRole("button", { name: t("delegations.submit") }));

    expect(await within(form()).findByText("لسارة المسجلة تفويض قائم. يُسحب أولاً ثم يُمنح غيره.")).toBeInTheDocument();
  });
});

describe("the delegations and their withdrawal", () => {
  it("shows each delegation with its state, and its use opening its discounts", async () => {
    delegations();
    renderApp("/delegations");

    const current = await screen.findByRole("listitem", { name: /سارة المسجلة/ });
    expect(current).toHaveTextContent("30%");
    expect(current).toHaveTextContent(`${formatDate("2026-12-01")} – ${formatDate("2026-12-31")}`);
    expect(current).toHaveTextContent("قرار 12");
    expect(current).toHaveTextContent(t("delegation.in_force"));
    expect(within(current).getByRole("link", { name: "2" })).toHaveAttribute("href", "/reports/delegations/5");

    const withdrawn = rowOf(/خالد المسجل/);
    expect(withdrawn).toHaveTextContent(t("delegation.revoked"));
    expect(withdrawn).toHaveTextContent("انتهى الغرض");
    expect(within(withdrawn).queryByRole("link")).toBeNull();
    // Only what can still be used can be withdrawn.
    expect(within(withdrawn).queryByRole("button")).toBeNull();
    expect(within(rowOf(/يوسف المسجل/)).queryByRole("button")).toBeNull();
    expect(rowOf(/يوسف المسجل/)).toHaveTextContent(t("delegation.ended"));
    expect(within(rowOf(/هدى المسجلة/)).getByRole("button", { name: t("delegations.revoke") })).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: t("delegations.revoke") })).toBeInTheDocument();
  });

  it("withdraws a delegation for a written reason", async () => {
    const server = delegations();
    const revoke = "/access/discount-delegations/5/revoke/";
    server.on("POST", revoke, () => json({}));
    const user = userEvent.setup();
    renderApp("/delegations");
    const current = await screen.findByRole("listitem", { name: /سارة المسجلة/ });

    await user.click(within(current).getByRole("button", { name: t("delegations.revoke") }));
    await user.click(within(current).getByRole("button", { name: t("delegations.revokeSubmit") }));
    expect(within(current).getByText(t("delegations.reasonRequired"))).toBeInTheDocument();
    expect(server.callsTo("POST", revoke)).toHaveLength(0);

    await user.type(within(current).getByLabelText(t("delegations.revokeReason")), " انتهى الفصل ");
    await user.click(within(current).getByRole("button", { name: t("delegations.revokeSubmit") }));

    await waitFor(() => expect(server.callsTo("POST", revoke)).toHaveLength(1));
    expect(server.callsTo("POST", revoke)[0]?.body).toEqual({ reason: "انتهى الفصل" });
    await waitFor(() => expect(server.callsTo("GET", LIST).length).toBeGreaterThan(1));
  });

  it("puts the withdrawal back when cancelled, and says why it was refused", async () => {
    const server = delegations();
    const revoke = "/access/discount-delegations/5/revoke/";
    server.on("POST", revoke, () => apiError(409, "ALREADY_REVOKED", "سُحب هذا التفويض من قبل."));
    const user = userEvent.setup();
    renderApp("/delegations");
    const current = await screen.findByRole("listitem", { name: /سارة المسجلة/ });

    await user.click(within(current).getByRole("button", { name: t("delegations.revoke") }));
    await user.click(within(current).getByRole("button", { name: t("common.cancel") }));
    expect(within(current).queryByLabelText(t("delegations.revokeReason"))).toBeNull();

    await user.click(within(current).getByRole("button", { name: t("delegations.revoke") }));
    await user.type(within(current).getByLabelText(t("delegations.revokeReason")), "سبب");
    await user.click(within(current).getByRole("button", { name: t("delegations.revokeSubmit") }));
    expect(await within(current).findByText("سُحب هذا التفويض من قبل.")).toBeInTheDocument();
  });
});

describe("who reaches the delegations", () => {
  it("is academic affairs, from the navigation", async () => {
    delegations();
    renderApp("/");
    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    expect(await within(nav).findByRole("link", { name: t("nav.delegations") })).toHaveAttribute("href", "/delegations");
  });

  it("is no one else, even by the address", async () => {
    const server = serverFor(["students.read", "students.write"]);
    renderApp("/delegations");
    const nav = await screen.findByRole("navigation", { name: t("nav.label") });
    // Sent home once the permissions are read, and nothing on the way asks for registrars.
    await within(nav).findByRole("link", { name: t("nav.students") });
    expect(within(nav).queryByRole("link", { name: t("nav.delegations") })).toBeNull();
    expect(screen.queryByRole("heading", { level: 1, name: t("delegations.title") })).toBeNull();
    expect(server.callsTo("GET", REGISTRARS)).toHaveLength(0);
  });
});
