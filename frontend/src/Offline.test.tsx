/**
 * Reading on without a connection (developer's decisions of 2026-12-11): each device reads
 * from the copies of what it read, and a locked screen stays locked until the server answers.
 */
import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { openDB } from "idb";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { keepDraft, liveDrafts } from "./api/drafts";
import { forgetOwner, keptAccount } from "./api/kept";
import { createQueryClient } from "./api/queryClient";
import { ask, markOutOfReach } from "./api/reach";
import { t } from "./i18n";
import { SessionProvider } from "./session/SessionProvider";
import { fakeServer, json, noAnswer } from "./test/server";
import type { FakeServer } from "./test/server";

const AMNA = { id: 7, email: "amna@example.com", full_name: "آمنة محمد أحمد", ui_theme: "system" };
const IT = { id: 1, code: "IT", name: "تقانة المعلومات" };
const LOCKED = { full_name: AMNA.full_name, email: AMNA.email, pin_available: true, pin_length: 6 };
const locked = () =>
  json(
    { code: "SESSION_LOCKED", message: "الشاشة مقفلة.", field_errors: {}, current_state: LOCKED },
    423,
  );

/** The app as `main.tsx` builds it: the cache follows the server's answers. */
function openApp(route = "/") {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter initialEntries={[route]}>
        <SessionProvider>
          <App />
        </SessionProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function answering(): FakeServer {
  const server = fakeServer();
  server.on("POST", "/auth/refresh/", () =>
    json({ access: "from-cookie", user: AMNA, idle_lock_minutes: 10 }),
  );
  server.on("GET", "/auth/me/", () =>
    json({
      user: AMNA,
      roles: [{ role: "registrar", role_label: "مسجل القسم", department: IT, ends_at: null }],
    }),
  );
  server.on("GET", "/college/departments/", () => json([IT]));
  server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
  return server;
}

function cut(server: FakeServer) {
  for (const [method, path] of [
    ["POST", "/auth/refresh/"],
    ["POST", "/auth/lock/"],
    ["GET", "/auth/me/"],
    ["GET", "/college/departments/"],
    ["GET", "/health/"],
  ] as const) {
    server.on(method, path, noAnswer);
  }
}

/** Signs in, reads the home page, then closes the app: what a device holds when the line goes. */
async function readThenClose(): Promise<FakeServer> {
  const server = answering();
  openApp();
  await screen.findByRole("button", { name: t("home.signOut") });
  await screen.findByText("مسجل القسم");
  await waitFor(() => expect(localStorage.getItem("metc.lastSync")).not.toBeNull());
  // The copies are written behind the page: the device holds them before the app closes.
  await waitFor(async () => expect(await keptPaths()).toHaveLength(2));
  cleanup();
  forgetOwner();
  return server;
}

async function keptPaths(): Promise<string[]> {
  const db = await openDB("metc-kept");
  const paths = (await db.getAllKeys("answers")) as string[];
  db.close();
  return paths;
}

describe("opened again without a connection, on a device that read before", () => {
  it("reads on from the device's copies, and says they are the device's and since when", async () => {
    const server = await readThenClose();
    cut(server);

    openApp();

    expect(await screen.findByRole("button", { name: t("home.signOut") })).toBeInTheDocument();
    expect(await screen.findByText("مسجل القسم")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: t("offline.title") })).not.toBeInTheDocument();
    const notice = await screen.findByText(new RegExp(t("connection.offline")));
    await waitFor(() => expect(notice).toHaveTextContent(`${t("connection.fromDevice")}: `));
    expect(notice).toHaveTextContent(`${t("connection.lastSync")}: `);
    expect(notice).not.toHaveTextContent(t("connection.never"));
  });

  it("reads from the server again by itself when it answers", async () => {
    const server = await readThenClose();
    cut(server);
    openApp();
    await screen.findByText(new RegExp(t("connection.offline")));

    server.on("POST", "/auth/refresh/", () =>
      json({ access: "renewed", user: AMNA, idle_lock_minutes: 10 }),
    );
    server.on("GET", "/auth/me/", () =>
      json({
        user: AMNA,
        roles: [{ role: "registrar", role_label: "كبير المسجلين", department: IT, ends_at: null }],
      }),
    );
    server.on("GET", "/college/departments/", () => json([IT]));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await act(() => ask());

    expect(await screen.findByText("كبير المسجلين")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText(new RegExp(t("connection.offline")))).not.toBeInTheDocument(),
    );
  });

  it("shows nothing when the screen locked while the server was out of reach", async () => {
    const server = await readThenClose();
    cut(server);
    localStorage.setItem("metc.lockOwed", "1");

    openApp();

    expect(await screen.findByRole("heading", { name: t("offline.title") })).toBeInTheDocument();
    expect(screen.getByText(t("offline.locked"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("home.signOut") })).not.toBeInTheDocument();
    expect(screen.queryByText("مسجل القسم")).not.toBeInTheDocument();
  });

  it("shows nothing when the device was left idle past the college's minutes", async () => {
    const server = await readThenClose();
    cut(server);
    localStorage.setItem("metc.lastActivity", String(Date.now() - 10 * 60_000));

    openApp();

    expect(await screen.findByRole("heading", { name: t("offline.title") })).toBeInTheDocument();
    expect(screen.getByText(t("offline.locked"))).toBeInTheDocument();
    expect(screen.queryByText("مسجل القسم")).not.toBeInTheDocument();
  });

  it("gives the server the lock it was never told of before asking for the session", async () => {
    const server = await readThenClose();
    localStorage.setItem("metc.lockOwed", "1");
    let lockedThere = false;
    server.on("POST", "/auth/lock/", () => {
      lockedThere = true;
      return new Response(null, { status: 204 });
    });
    server.on("POST", "/auth/refresh/", () =>
      lockedThere ? locked() : json({ access: "open", user: AMNA, idle_lock_minutes: 10 }),
    );

    openApp();

    expect(await screen.findByRole("dialog", { name: t("lock.title") })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("home.signOut") })).not.toBeInTheDocument();
    expect(localStorage.getItem("metc.lockOwed")).toBeNull();
  });

  it("keeps nothing of an account the server no longer takes", async () => {
    const server = await readThenClose();
    expect(await keptPaths()).not.toEqual([]);
    server.on("POST", "/auth/refresh/", () =>
      json({ code: "NOT_AUTHENTICATED", message: "انتهت الجلسة.", field_errors: {} }, 401),
    );

    openApp();

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    await waitFor(async () => expect(await keptPaths()).toEqual([]));
    expect(await keptAccount()).toBeNull();
  });

  it("keeps no draft of an account whose session the server ended, for whoever comes next", async () => {
    const server = await readThenClose();
    await keepDraft("admission", AMNA.id, { name: "رفيدة عمر صالح" });
    expect(await liveDrafts(AMNA.id)).toHaveLength(1);
    server.on("POST", "/auth/refresh/", () =>
      json({ code: "NOT_AUTHENTICATED", message: "انتهت الجلسة.", field_errors: {} }, 401),
    );

    openApp();

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    await waitFor(async () => expect(await liveDrafts(AMNA.id)).toEqual([]));
  });

  it("keeps nothing after signing out", async () => {
    const server = answering();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    openApp();
    await screen.findByText("مسجل القسم");
    await waitFor(async () => expect(await keptPaths()).not.toEqual([]));

    await userEvent.click(screen.getByRole("button", { name: t("home.signOut") }));

    expect(await screen.findByRole("heading", { name: t("login.title") })).toBeInTheDocument();
    expect(await keptPaths()).toEqual([]);
    expect(await keptAccount()).toBeNull();
  });
});

describe("locked while the server answered, then opened again without a connection", () => {
  it("stays locked, and shows nothing of the account from the device's copies", async () => {
    const server = answering();
    server.on("POST", "/auth/lock/", () => new Response(null, { status: 204 }));
    openApp();
    await screen.findByText("مسجل القسم");
    await waitFor(async () => expect(await keptPaths()).toHaveLength(2));
    server.on("POST", "/auth/refresh/", () => locked());

    await userEvent.click(screen.getByRole("button", { name: AMNA.full_name }));
    await userEvent.click(await screen.findByRole("button", { name: t("lock.now") }));
    await screen.findByRole("dialog", { name: t("lock.title") });
    cleanup();
    forgetOwner();
    cut(server);

    openApp();

    expect(await screen.findByRole("heading", { name: t("offline.title") })).toBeInTheDocument();
    expect(screen.getByText(t("offline.locked"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: t("home.signOut") })).not.toBeInTheDocument();
    expect(screen.queryByText("مسجل القسم")).not.toBeInTheDocument();
  });
});

describe("locked while the server is out of reach", () => {
  it("says the lock opens when the connection returns, and then asks the server how", async () => {
    const server = answering();
    openApp();
    await screen.findByText("مسجل القسم");
    cut(server);
    act(() => markOutOfReach());

    await userEvent.click(screen.getByRole("button", { name: AMNA.full_name }));
    await userEvent.click(await screen.findByRole("button", { name: t("lock.now") }));

    const lock = await screen.findByRole("dialog", { name: t("lock.title") });
    expect(lock).toHaveTextContent(t("lock.offline"));
    expect(localStorage.getItem("metc.lockOwed")).toBe("1");
    // The server could not say how it opens: the password alone is offered.
    expect(screen.queryByLabelText(t("lock.pin"))).not.toBeInTheDocument();

    let lockedThere = false;
    server.on("POST", "/auth/lock/", () => {
      lockedThere = true;
      return new Response(null, { status: 204 });
    });
    server.on("POST", "/auth/refresh/", () =>
      lockedThere ? locked() : json({ access: "open", user: AMNA, idle_lock_minutes: 10 }),
    );
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await act(() => ask());

    expect(await screen.findByLabelText(t("lock.pin"))).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: t("lock.title") })).not.toHaveTextContent(
      t("lock.offline"),
    );
    expect(server.callsTo("POST", "/auth/lock/").length).toBeGreaterThanOrEqual(1);
    expect(localStorage.getItem("metc.lockOwed")).toBeNull();
  });
});
