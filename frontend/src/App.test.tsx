import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { collectionScope, keepPending, readPending } from "./api/attempts";
import { App } from "./App";
import { ADMISSION_DRAFT, keepDraft, readDraft } from "./api/drafts";
import { t } from "./i18n";
import { SessionProvider } from "./session/SessionProvider";
import { apiError, fakeServer, json } from "./test/server";
import type { FakeServer } from "./test/server";

const AMNA = { id: 7, email: "amna@example.com", full_name: "آمنة محمد أحمد", ui_theme: "system" };
const IT = { id: 1, code: "IT", name: "تقانة المعلومات" };

function renderApp(route = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <SessionProvider>
          <App />
        </SessionProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** A server with no session cookie and a working health check. */
function signedOutServer(): FakeServer {
  const server = fakeServer();
  server.on("POST", "/auth/refresh/", () => apiError(401, "SESSION_EXPIRED", "انتهت الجلسة."));
  server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
  return server;
}

function withAccount(server: FakeServer, user = AMNA) {
  server.on("GET", "/auth/me/", () =>
    json({
      user,
      roles: [{ role: "registrar", role_label: "مسجل القسم", department: IT, ends_at: null }],
    }),
  );
  server.on("GET", "/college/departments/", () => json([IT]));
}

async function fillLogin(email: string, password: string) {
  const user = userEvent.setup();
  const emailField = await screen.findByLabelText(t("login.email"));
  if (email) await user.type(emailField, email);
  if (password) await user.type(screen.getByLabelText(t("login.password")), password);
  await user.click(screen.getByRole("button", { name: t("login.submit") }));
  return user;
}

describe("session start", () => {
  it("shows the sign-in page when there is no session", async () => {
    signedOutServer();
    renderApp();

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("says nothing of the server while it answers", async () => {
    const server = signedOutServer();
    renderApp();

    await screen.findByRole("heading", { name: t("login.title") });
    await waitFor(() => expect(server.callsTo("GET", "/health/")).not.toHaveLength(0));
    await waitFor(() => expect(screen.queryByText(t("server.offline"))).not.toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("warns above the form when the server is out of reach, and asks again on request", async () => {
    const server = signedOutServer();
    server.on("GET", "/health/", () => json({}, 503));
    renderApp();

    const warning = await screen.findByRole("alert");
    expect(warning).toHaveTextContent(t("server.offline"));
    expect(warning).toHaveTextContent(t("server.offlineHint"));
    // Above the form: it is why a sign-in fails, read before trying.
    expect(warning.compareDocumentPosition(screen.getByLabelText(t("login.email")))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );

    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await userEvent.setup().click(within(warning).getByRole("button", { name: t("server.retry") }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("restores the session from the cookie after a reload", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", () => json({ access: "from-cookie", user: AMNA }));
    withAccount(server);

    renderApp();

    expect(await screen.findByText(AMNA.full_name)).toBeInTheDocument();
    expect(await screen.findByText("مسجل القسم")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t("login.title") })).not.toBeInTheDocument();
    expect(server.callsTo("GET", "/auth/me/")[0]?.headers.get("Authorization")).toBe(
      "Bearer from-cookie",
    );
  });

  it("sends an unknown address to the home page", async () => {
    signedOutServer();
    renderApp("/no/such/page");

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });
});

describe("signing in", () => {
  it("opens the home page with the roles and departments of the account", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/login/", () => json({ access: "new-token", user: AMNA }));
    withAccount(server);
    renderApp();

    await fillLogin("amna@example.com", "a-long-passphrase");

    expect(await screen.findByText(AMNA.full_name)).toBeInTheDocument();
    expect(await screen.findByText("مسجل القسم")).toBeInTheDocument();
    // Once under the role and once in the list of departments, which is asked for when the page
    // is drawn and so arrives a moment after the role.
    await waitFor(() => expect(screen.getAllByText(IT.name)).toHaveLength(2));
    expect(server.callsTo("POST", "/auth/login/")[0]?.body).toEqual({
      email: "amna@example.com",
      password: "a-long-passphrase",
      // Nothing is trusted unless the employee says the device is theirs.
      trust_device: false,
    });
  });

  it("shows the server's message for wrong credentials and lets the user try again", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/login/", () =>
      apiError(401, "INVALID_CREDENTIALS", "البريد أو كلمة المرور غير صحيحة."),
    );
    renderApp();

    await fillLogin("amna@example.com", "wrong");

    expect(await screen.findByRole("alert")).toHaveTextContent("البريد أو كلمة المرور غير صحيحة.");
    expect(screen.getByRole("button", { name: t("login.submit") })).toBeEnabled();
    expect(screen.getByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("asks for the missing fields without calling the server", async () => {
    const server = signedOutServer();
    renderApp();

    await fillLogin("", "");

    expect(screen.getAllByText(t("field.required"))).toHaveLength(2);
    expect(screen.getByLabelText(t("login.email"))).toHaveAttribute("aria-invalid", "true");
    expect(server.callsTo("POST", "/auth/login/")).toHaveLength(0);
  });

  it("puts a field error from the server under its field", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/login/", () =>
      apiError(400, "INVALID_INPUT", "راجع الحقول", { email: ["أدخل بريداً صالحاً."] }),
    );
    renderApp();

    await fillLogin("not-an-email", "x");

    const email = await screen.findByLabelText(t("login.email"));
    await waitFor(() => expect(email).toHaveAccessibleDescription("أدخل بريداً صالحاً."));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("explains a lockout and a lost connection", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/login/", () =>
      apiError(429, "TOO_MANY_LOGIN_ATTEMPTS", "محاولات دخول فاشلة كثيرة. انتظر ربع ساعة."),
    );
    renderApp();
    const user = await fillLogin("amna@example.com", "guess");
    expect(await screen.findByRole("alert")).toHaveTextContent("انتظر ربع ساعة");

    server.on("POST", "/auth/login/", () => Promise.reject(new TypeError("Failed to fetch")));
    await user.click(screen.getByRole("button", { name: t("login.submit") }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(t("error.network")));
  });

  it("applies the theme saved on the account", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/login/", () =>
      json({ access: "new-token", user: { ...AMNA, ui_theme: "warm" } }),
    );
    withAccount(server);
    renderApp();

    await fillLogin("amna@example.com", "a-long-passphrase");

    await screen.findByText(AMNA.full_name);
    expect(document.documentElement.dataset.theme).toBe("warm");
    await userEvent.click(screen.getByRole("button", { name: AMNA.full_name }));
    expect(screen.getByRole("radio", { name: t("theme.warm") })).toBeChecked();
  });
});

describe("signed in", () => {
  function signedInServer(): FakeServer {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", () => json({ access: "from-cookie", user: AMNA }));
    withAccount(server);
    return server;
  }

  it("signs out through the server and returns to the sign-in page", async () => {
    const server = signedInServer();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: t("home.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    const logout = server.callsTo("POST", "/auth/logout/");
    expect(logout).toHaveLength(1);
    expect(logout[0]?.headers.get("X-Requested-With")).toBe("XMLHttpRequest");
  });

  it("leaves no unanswered command of the account on this device after signing out", async () => {
    const server = signedInServer();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await keepPending(collectionScope(21), AMNA.id, { attempt_key: "k" });
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: t("home.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(await readPending(collectionScope(21), AMNA.id)).toBeNull();
  });

  it("says a draft would be lost before signing out, and goes only when told to", async () => {
    const server = signedInServer();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await keepDraft(ADMISSION_DRAFT, AMNA.id, { name_ar: "منى" });
    const user = userEvent.setup();
    renderApp();

    await user.click(await screen.findByRole("button", { name: t("home.signOut") }));
    const warning = await screen.findByRole("dialog", { name: t("draft.signOutTitle") });
    expect(warning).toHaveTextContent(t("draft.signOutWarning"));
    await user.click(screen.getByRole("button", { name: t("common.cancel") }));
    // Staying keeps both the session and the draft.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(server.callsTo("POST", "/auth/logout/")).toHaveLength(0);
    expect(await readDraft(ADMISSION_DRAFT, AMNA.id)).not.toBeNull();

    await user.click(screen.getByRole("button", { name: t("home.signOut") }));
    await user.click(await screen.findByRole("button", { name: t("draft.signOutAnyway") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(server.callsTo("POST", "/auth/logout/")).toHaveLength(1);
    expect(await readDraft(ADMISSION_DRAFT, AMNA.id)).toBeNull();
  });

  it("asks nothing for a draft another account left on the device", async () => {
    const server = signedInServer();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await keepDraft(ADMISSION_DRAFT, AMNA.id + 1, { name_ar: "منى" });
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: t("home.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("forgets the session on this device even if the server cannot be reached", async () => {
    const server = signedInServer();
    server.on("POST", "/auth/logout/", () => Promise.reject(new TypeError("Failed to fetch")));
    server.on("GET", "/health/", () => Promise.reject(new TypeError("Failed to fetch")));
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: t("home.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("returns to the sign-in page when the session can no longer be renewed", async () => {
    const server = fakeServer();
    let renewals = 0;
    server.on("POST", "/auth/refresh/", () => {
      renewals += 1;
      return renewals === 1
        ? json({ access: "from-cookie", user: AMNA })
        : apiError(401, "SESSION_EXPIRED", "انتهت الجلسة.");
    });
    server.on("GET", "/auth/me/", () => apiError(401, "NOT_AUTHENTICATED", "سجّل الدخول للمتابعة."));
    server.on("GET", "/college/departments/", () => json([]));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));

    renderApp();

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });

  it("saves a theme change, made from the account menu, to the account", async () => {
    const server = signedInServer();
    server.on("PUT", "/auth/me/theme/", () => json({ ui_theme: "dark" }));
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: AMNA.full_name }));
    await userEvent.click(await screen.findByRole("radio", { name: t("theme.dark") }));

    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() =>
      expect(server.callsTo("PUT", "/auth/me/theme/")[0]?.body).toEqual({ ui_theme: "dark" }),
    );
  });

  it("switches light and dark from the header, saves it, and shows the way back", async () => {
    const server = signedInServer();
    server.on("PUT", "/auth/me/theme/", () => json({}));
    renderApp();

    // Light now: the moon leads to dark.
    await userEvent.click(await screen.findByRole("button", { name: t("theme.toDark") }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    await waitFor(() =>
      expect(server.callsTo("PUT", "/auth/me/theme/")[0]?.body).toEqual({ ui_theme: "dark" }),
    );
    expect(window.localStorage.getItem("metc.theme")).toBe("dark");

    // Dark now: the same place leads back to light.
    await userEvent.click(await screen.findByRole("button", { name: t("theme.toLight") }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(screen.queryByRole("button", { name: t("theme.toLight") })).toBeNull();
    await waitFor(() =>
      expect(server.callsTo("PUT", "/auth/me/theme/")[1]?.body).toEqual({ ui_theme: "light" }),
    );
  });

  it("follows a choice made in the account menu, and takes warm to dark", async () => {
    const server = signedInServer();
    server.on("PUT", "/auth/me/theme/", () => json({}));
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: AMNA.full_name }));
    await userEvent.click(await screen.findByRole("radio", { name: t("theme.dark") }));
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: t("theme.toLight") })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: AMNA.full_name }));
    await userEvent.click(await screen.findByRole("radio", { name: t("theme.warm") }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(await screen.findByRole("button", { name: t("theme.toDark") }));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("says so when the account has no role and no department", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", () => json({ access: "from-cookie", user: AMNA }));
    server.on("GET", "/auth/me/", () => json({ user: AMNA, roles: [] }));
    server.on("GET", "/college/departments/", () => json([]));

    renderApp();

    expect(await screen.findByText(t("home.noRoles"))).toBeInTheDocument();
    expect(await screen.findByText(t("home.noDepartments"))).toBeInTheDocument();
  });
});

describe("choosing a password with a setup code", () => {
  const LINK = "/set-password#email=clerk%40example.com&code=abc123-def";

  async function fillPasswords(password: string, confirm: string) {
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(t("setPassword.password")), password);
    await user.type(screen.getByLabelText(t("setPassword.confirm")), confirm);
    await user.click(screen.getByRole("button", { name: t("setPassword.submit") }));
  }

  it("reads the address and code from the link and returns to sign-in when saved", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/set-password/", () => new Response(null, { status: 204 }));
    renderApp(LINK);

    expect(await screen.findByLabelText(t("login.email"))).toHaveValue("clerk@example.com");
    expect(screen.getByLabelText(t("setPassword.code"))).toHaveValue("abc123-def");
    await fillPasswords("correct-horse-battery-7", "correct-horse-battery-7");

    expect(await screen.findByText(t("login.passwordSaved"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/auth/set-password/")[0]?.body).toEqual({
      email: "clerk@example.com",
      code: "abc123-def",
      password: "correct-horse-battery-7",
    });
  });

  it("catches a mismatch before calling the server", async () => {
    const server = signedOutServer();
    renderApp(LINK);

    await fillPasswords("correct-horse-battery-7", "correct-horse-battery-8");

    expect(screen.getByText(t("setPassword.mismatch"))).toBeInTheDocument();
    expect(server.callsTo("POST", "/auth/set-password/")).toHaveLength(0);
  });

  it("shows why the server refused the code or the password", async () => {
    const server = signedOutServer();
    server.on("POST", "/auth/set-password/", () =>
      apiError(400, "WEAK_PASSWORD", "كلمة المرور هذه شائعة جداً."),
    );
    renderApp(LINK);

    await fillPasswords("password123456", "password123456");

    expect(await screen.findByRole("alert")).toHaveTextContent("كلمة المرور هذه شائعة جداً.");
    expect(screen.getByRole("button", { name: t("setPassword.submit") })).toBeEnabled();
  });
});

describe("opened again without a connection (plan §11, 11.1)", () => {
  const unreachable = () => {
    throw new TypeError("Failed to fetch");
  };

  it("says the server is out of reach, since when, and that the account is still signed in", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", unreachable);
    server.on("GET", "/health/", unreachable);
    localStorage.setItem("metc.lastSync", String(Date.UTC(2026, 11, 9, 8, 30)));

    renderApp("/students");

    expect(await screen.findByRole("heading", { name: t("offline.title") })).toBeInTheDocument();
    expect(screen.getByText(t("offline.signedIn"))).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(`${t("connection.lastSync")}: `);
    expect(screen.queryByRole("heading", { name: t("login.title") })).not.toBeInTheDocument();
  });

  it("goes back in by itself when the connection returns", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", unreachable);
    withAccount(server);
    localStorage.setItem("metc.lastSync", String(Date.now() - 60_000));
    renderApp("/");
    await screen.findByRole("heading", { name: t("offline.title") });

    server.on("POST", "/auth/refresh/", () => json({ access: "token", user: AMNA }));
    window.dispatchEvent(new Event("online"));

    expect(await screen.findByRole("button", { name: t("home.signOut") })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t("offline.title") })).not.toBeInTheDocument();
  });

  it("asks for the password when the server refuses the session, connection or not", async () => {
    signedOutServer();
    localStorage.setItem("metc.lastSync", String(Date.now()));

    renderApp("/");

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(localStorage.getItem("metc.lastSync")).toBeNull();
  });

  it("asks for the password on a device where nobody was signed in", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", unreachable);
    server.on("GET", "/health/", unreachable);

    renderApp("/");

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });
});

describe("the lock screen", () => {
  const LOCKED = {
    full_name: AMNA.full_name,
    email: AMNA.email,
    pin_available: true,
    pin_length: 6,
  };
  const locked = () =>
    json(
      { code: "SESSION_LOCKED", message: "الشاشة مقفلة.", field_errors: {}, current_state: LOCKED },
      423,
    );
  const opened = () => json({ access: "opened", user: AMNA, idle_lock_minutes: 10 });

  it("opens on a locked session, and the PIN opens it", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", locked);
    server.on("POST", "/auth/unlock/", opened);
    withAccount(server);
    renderApp("/");

    expect(await screen.findByRole("dialog", { name: t("lock.title") })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t("login.title") })).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(t("lock.pin")), "48a0317");
    await user.click(screen.getByRole("button", { name: t("lock.open") }));

    expect(await screen.findByRole("button", { name: t("home.signOut") })).toBeInTheDocument();
    const call = server.callsTo("POST", "/auth/unlock/")[0];
    expect(call?.body).toEqual({ pin: "480317" });
    expect(call?.headers.get("X-Requested-With")).toBeTruthy();
  });

  it("locks over the page and keeps what was typed for when it opens", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", opened);
    server.on("POST", "/auth/lock/", () => new Response(null, { status: 204 }));
    server.on("POST", "/auth/unlock/", opened);
    withAccount(server);
    renderApp("/security");
    server.on("GET", "/auth/pin/", () =>
      json({ is_set: false, length: null, this_device_trusted: false }),
    );
    server.on("GET", "/auth/devices/", () => json([]));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: t("pin.save") }));
    await user.type(screen.getByLabelText(t("pin.password")), "half-typed");

    // The server now says the session is locked: the next answer locks the page.
    server.on("POST", "/auth/refresh/", locked);
    server.on("GET", "/auth/devices/", locked);
    await user.click(await screen.findByRole("button", { name: AMNA.full_name }));
    await user.click(await screen.findByRole("button", { name: t("lock.now") }));

    const lock = await screen.findByRole("dialog", { name: t("lock.title") });
    expect(server.callsTo("POST", "/auth/lock/")).toHaveLength(1);
    // Still there, unseen and unreachable: what was typed waits for the unlock.
    expect(screen.getByLabelText(t("pin.password"))).not.toBeVisible();
    await user.click(within(lock).getByRole("button", { name: t("lock.usePassword") }));
    await user.type(within(lock).getByLabelText(t("lock.password")), "a-long-passphrase");
    server.on("POST", "/auth/refresh/", opened);
    server.on("GET", "/auth/devices/", () => json([]));
    await user.click(within(lock).getByRole("button", { name: t("lock.open") }));

    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: t("lock.title") })).not.toBeInTheDocument(),
    );
    expect(screen.getByLabelText(t("pin.password"))).toHaveValue("half-typed");
  });

  it("leaves the password only once the PIN was refused too often", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", locked);
    server.on("POST", "/auth/unlock/", () =>
      apiError(401, "PIN_EXHAUSTED", "أخطأت الرمز مرات كثيرة. افتح الشاشة بكلمة المرور."),
    );
    withAccount(server);
    renderApp("/");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(t("lock.pin")), "111222");
    await user.click(screen.getByRole("button", { name: t("lock.open") }));

    expect(await screen.findByLabelText(t("lock.password"))).toBeInTheDocument();
    expect(screen.queryByLabelText(t("lock.pin"))).not.toBeInTheDocument();
  });

  it("signs out from the lock screen, for another employee to sign in", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/refresh/", locked);
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    renderApp("/");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: t("lock.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
  });
});
