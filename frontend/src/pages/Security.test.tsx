import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { ADMIN, renderApp, serveList, serverFor } from "../test/app";
import { apiError, fakeServer, json } from "../test/server";

const SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";
const URI = `otpauth://totp/METC%3Aadmin%40example.com?secret=${SECRET}&issuer=METC`;
const CODES = ["ABCDE-FGHJK", "MNPQR-STUVW", "XYZ23-45678", "9ABCD-EFGHJ"];

describe("signing in with a second factor", () => {
  function signedOut() {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", () => apiError(401, "SESSION_EXPIRED", "انتهت الجلسة."));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    return server;
  }

  async function submitPassword() {
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(t("login.email")), ADMIN.email);
    await user.type(screen.getByLabelText(t("login.password")), "a-long-passphrase");
    await user.click(screen.getByRole("button", { name: t("login.submit") }));
    return user;
  }

  it("asks for the code as a second step, not as an error, then signs in with it", async () => {
    const server = signedOut();
    server.on("POST", "/auth/login/", (call) =>
      (call.body as { otp?: string }).otp === "123456"
        ? json({ access: "token", user: ADMIN })
        : apiError(401, "MFA_CODE_REQUIRED", "أدخل الرمز الظاهر في تطبيق المصادقة على هاتفك."),
    );
    server.on("GET", "/auth/me/", () =>
      json({ user: ADMIN, roles: [], permissions: [], mfa_enabled: true, mfa_required: true }),
    );
    server.on("GET", "/college/departments/", () => json([]));
    renderApp();
    expect(screen.queryByLabelText(t("login.otp"))).not.toBeInTheDocument();

    const user = await submitPassword();

    const code = await screen.findByLabelText(t("login.otp"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(code).toHaveAttribute("autocomplete", "one-time-code");
    await user.type(code, "123456");
    await user.click(screen.getByRole("button", { name: t("login.submit") }));

    expect(await screen.findByText(t("home.mfaOn"))).toBeInTheDocument();
    const attempts = server.callsTo("POST", "/auth/login/");
    expect(attempts[0]?.body).toEqual({
      email: ADMIN.email,
      password: "a-long-passphrase",
      trust_device: false,
    });
    expect(attempts[1]?.body).toEqual({
      email: ADMIN.email,
      password: "a-long-passphrase",
      otp: "123456",
      trust_device: false,
    });
  });

  it("shows a wrong code under the code field and asks for an empty one", async () => {
    const server = signedOut();
    server.on("POST", "/auth/login/", (call) =>
      (call.body as { otp?: string }).otp
        ? apiError(401, "INVALID_MFA_CODE", "الرمز غير صحيح أو سبق استعماله.")
        : apiError(401, "MFA_CODE_REQUIRED", "أدخل الرمز."),
    );
    renderApp();
    const user = await submitPassword();
    const code = await screen.findByLabelText(t("login.otp"));

    await user.click(screen.getByRole("button", { name: t("login.submit") }));
    expect(code).toHaveAccessibleDescription(expect.stringContaining(t("field.required")));
    expect(server.callsTo("POST", "/auth/login/")).toHaveLength(1);

    await user.type(code, "000000");
    await user.click(screen.getByRole("button", { name: t("login.submit") }));

    await waitFor(() =>
      expect(code).toHaveAccessibleDescription(expect.stringContaining("الرمز غير صحيح")),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("a privileged role without a second factor", () => {
  it("is shown the setup page whatever address was opened, and nothing else", async () => {
    serverFor(["accounts.browse", "accounts.manage"], ADMIN, { mfa_required: true });
    renderApp("/accounts");

    expect(await screen.findByText(t("mfa.requiredNotice"))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("mfa.start") })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: t("nav.accounts") })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t("accounts.title") })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: t("home.signOut") })).toBeInTheDocument();
  });

  it("sets the factor up, shows the recovery codes once, then opens the app", async () => {
    const server = serverFor(["accounts.browse"], ADMIN, { mfa_required: true });
    let enabled = false;
    server.on("GET", "/auth/me/", () =>
      json({
        user: ADMIN,
        roles: [],
        permissions: ["accounts.browse"],
        mfa_enabled: enabled,
        mfa_required: true,
      }),
    );
    server.on("POST", "/auth/mfa/setup/", () => json({ secret: SECRET, otpauth_uri: URI }));
    server.on("POST", "/auth/mfa/confirm/", (call) => {
      if ((call.body as { code: string }).code !== "654321") {
        return apiError(400, "INVALID_MFA_CODE", "الرمز غير صحيح. تأكد من ساعة هاتفك.");
      }
      enabled = true;
      return json({ recovery_codes: CODES });
    });
    const user = userEvent.setup();
    renderApp("/");

    await user.click(await screen.findByRole("button", { name: t("mfa.start") }));

    const qr = await screen.findByRole("img", { name: t("mfa.qrAlt") });
    expect(qr.getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
    expect(screen.getByLabelText(t("mfa.secret"))).toHaveValue(SECRET);
    expect(screen.getByRole("link", { name: t("mfa.openApp") })).toHaveAttribute("href", URI);

    const code = screen.getByLabelText(t("mfa.code"));
    await user.click(screen.getByRole("button", { name: t("mfa.confirm") }));
    expect(code).toHaveAccessibleDescription(t("field.required"));
    await user.type(code, "111111");
    await user.click(screen.getByRole("button", { name: t("mfa.confirm") }));
    await waitFor(() => expect(code).toHaveAccessibleDescription("الرمز غير صحيح. تأكد من ساعة هاتفك."));

    await user.clear(code);
    await user.type(code, "654321");
    await user.click(screen.getByRole("button", { name: t("mfa.confirm") }));

    const list = await screen.findByRole("list", { name: t("mfa.recoveryTitle") });
    expect(within(list).getAllByRole("listitem").map((item) => item.textContent)).toEqual(CODES);
    // The gate stays closed until the employee says the codes are saved.
    expect(screen.queryByRole("link", { name: t("nav.accounts") })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: t("mfa.recoveryDone") }));

    expect(await screen.findByRole("link", { name: t("nav.accounts") })).toBeInTheDocument();
    expect(await screen.findByText(t("home.mfaOn"))).toBeInTheDocument();
  });
});

describe("the security page by choice", () => {
  it("says the factor is on when it is", async () => {
    serverFor([], ADMIN, { mfa_enabled: true });
    renderApp("/security");

    expect(await screen.findByText(t("mfa.enabled"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("mfa.start") })).not.toBeInTheDocument();
  });

  it("is offered from the home page to someone who is not required to have it", async () => {
    serverFor([]);
    renderApp("/");

    expect(await screen.findByText(t("home.mfaOff"))).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: t("home.mfaManage") }));

    expect(await screen.findByRole("button", { name: t("mfa.start") })).toBeInTheDocument();
    expect(screen.queryByText(t("mfa.requiredNotice"))).not.toBeInTheDocument();
  });
});

describe("resetting a lost second factor", () => {
  const PERSON = {
    id: 9,
    email: "finance@example.com",
    full_name: "المدير المالي",
    is_active: true,
    has_password: true,
    mfa_enabled: true,
    last_login: null,
  };

  it("needs a reason and shows the factor as gone", async () => {
    const server = serverFor(["accounts.browse", "accounts.manage"], ADMIN, { mfa_enabled: true });
    let person = PERSON;
    server.on("GET", "/identity/users/9/", () => json(person));
    serveList(server, "/access/assignments/", [], "user=9&open=true");
    server.on("POST", "/identity/users/9/reset-second-factor/", () => {
      person = { ...PERSON, mfa_enabled: false };
      return json(person);
    });
    const user = userEvent.setup();
    renderApp("/accounts/9");

    expect(await screen.findByText(t("account.mfaOn"))).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: t("accountDetail.resetMfa") }));
    const dialog = await screen.findByRole("dialog", { name: t("resetMfaDialog.title") });
    await user.click(within(dialog).getByRole("button", { name: t("resetMfaDialog.confirm") }));
    expect(within(dialog).getByText(t("field.required"))).toBeInTheDocument();

    await user.type(within(dialog).getByLabelText(t("resetMfaDialog.reason")), "فقد هاتفه");
    await user.click(within(dialog).getByRole("button", { name: t("resetMfaDialog.confirm") }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.queryByText(t("account.mfaOn"))).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: t("accountDetail.resetMfa") })).not.toBeInTheDocument();
    expect(server.callsTo("POST", "/identity/users/9/reset-second-factor/")[0]?.body).toEqual({
      reason: "فقد هاتفه",
    });
  });
});
