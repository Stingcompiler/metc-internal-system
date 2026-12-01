import { describe, expect, it, vi } from "vitest";

import { apiError, fakeServer, json } from "../test/server";
import { api, ApiError, renewSession, setAccessToken, setSessionLostHandler } from "./client";

const USER = { id: 1, email: "a@example.com", full_name: "A", ui_theme: "system" };

describe("api client", () => {
  it("sends the access token and returns the JSON body", async () => {
    const server = fakeServer();
    server.on("GET", "/auth/me/", () => json({ user: USER, roles: [] }));
    setAccessToken("token-1");

    const body = await api<{ user: typeof USER }>("/auth/me/");

    expect(body.user.full_name).toBe("A");
    expect(server.calls[0]?.headers.get("Authorization")).toBe("Bearer token-1");
  });

  it("renews the session once on 401 and repeats the request with the new token", async () => {
    const server = fakeServer();
    server.on("GET", "/auth/me/", (call) =>
      call.headers.get("Authorization") === "Bearer fresh"
        ? json({ user: USER, roles: [] })
        : apiError(401, "NOT_AUTHENTICATED", "expired"),
    );
    server.on("POST", "/auth/refresh/", () => json({ access: "fresh", user: USER }));
    setAccessToken("stale");

    await api("/auth/me/");

    const refresh = server.callsTo("POST", "/auth/refresh/");
    expect(refresh).toHaveLength(1);
    expect(refresh[0]?.headers.get("X-Requested-With")).toBe("XMLHttpRequest");
    expect(server.callsTo("GET", "/auth/me/")).toHaveLength(2);
  });

  it("shares one renewal between requests that fail together", async () => {
    const server = fakeServer();
    const guarded = (call: { headers: Headers }) =>
      call.headers.get("Authorization") === "Bearer fresh"
        ? json([])
        : apiError(401, "NOT_AUTHENTICATED", "expired");
    server.on("GET", "/college/departments/", guarded);
    server.on("GET", "/access/assignments/", guarded);
    server.on("POST", "/auth/refresh/", () => json({ access: "fresh", user: USER }));
    setAccessToken("stale");

    await Promise.all([api("/college/departments/"), api("/access/assignments/")]);

    expect(server.callsTo("POST", "/auth/refresh/")).toHaveLength(1);
  });

  it("reports a lost session when renewal fails, and does not loop", async () => {
    const server = fakeServer();
    server.on("GET", "/auth/me/", () => apiError(401, "NOT_AUTHENTICATED", "سجّل الدخول للمتابعة."));
    server.on("POST", "/auth/refresh/", () => apiError(401, "SESSION_EXPIRED", "انتهت الجلسة."));
    const lost = vi.fn();
    setSessionLostHandler(lost);
    setAccessToken("stale");

    await expect(api("/auth/me/")).rejects.toMatchObject({ status: 401, code: "NOT_AUTHENTICATED" });

    expect(lost).toHaveBeenCalledTimes(1);
    expect(server.callsTo("GET", "/auth/me/")).toHaveLength(1);
  });

  it("does not try to renew for endpoints that work without a session", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/login/", () => apiError(401, "INVALID_CREDENTIALS", "خطأ"));

    await expect(
      api("/auth/login/", { method: "POST", body: { email: "a", password: "b" }, auth: false }),
    ).rejects.toMatchObject({ code: "INVALID_CREDENTIALS" });

    expect(server.callsTo("POST", "/auth/refresh/")).toHaveLength(0);
    expect(server.calls[0]?.body).toEqual({ email: "a", password: "b" });
  });

  it("carries the server's code, message, field errors and state", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/login/", () =>
      json(
        {
          code: "INVALID_INPUT",
          message: "راجع الحقول",
          field_errors: { email: ["بريد غير صالح"] },
          current_state: { step: 1 },
        },
        400,
      ),
    );

    const error = await api("/auth/login/", { method: "POST", body: {}, auth: false }).catch(
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 400,
      code: "INVALID_INPUT",
      message: "راجع الحقول",
      fieldErrors: { email: ["بريد غير صالح"] },
      currentState: { step: 1 },
    });
  });

  it("survives an error page that is not JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("<html>Bad Gateway</html>", { status: 502 })),
    );

    const error = (await api("/health/", { auth: false }).catch((caught: unknown) => caught)) as ApiError;

    expect(error.status).toBe(502);
    expect(error.code).toBe("ERROR");
    expect(error.message.length).toBeGreaterThan(0);
  });

  it("turns a network failure into a clear error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));

    await expect(api("/health/", { auth: false })).rejects.toMatchObject({
      status: 0,
      code: "NETWORK",
    });
  });

  it("returns nothing for 204 and keeps the token from a renewal", async () => {
    const server = fakeServer();
    server.on("POST", "/auth/logout/", () => new Response(null, { status: 204 }));
    server.on("POST", "/auth/refresh/", () => json({ access: "renewed", user: USER }));
    server.on("GET", "/auth/me/", () => json({ user: USER, roles: [] }));

    expect(await api("/auth/logout/", { method: "POST", auth: false, sameSite: true })).toBeUndefined();
    await renewSession();
    await api("/auth/me/");

    expect(server.callsTo("GET", "/auth/me/")[0]?.headers.get("Authorization")).toBe("Bearer renewed");
  });
});
