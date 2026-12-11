import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiError, fakeServer, json, noAnswer } from "../test/server";
import { api } from "./client";
import { ask, isReachable, markOutOfReach, onReachChange } from "./reach";

describe("whether the server answers", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("takes a request with no answer as the server out of reach, though the device says it is online", async () => {
    const server = fakeServer();
    server.on("GET", "/students/", noAnswer);
    const heard = vi.fn();
    onReachChange(heard);
    expect(navigator.onLine).toBe(true);

    await expect(api("/students/")).rejects.toMatchObject({ status: 0 });

    expect(isReachable()).toBe(false);
    expect(heard).toHaveBeenCalledTimes(1);
  });

  it.each([502, 503, 504])("takes the gateway's %i as the server out of reach", async (status) => {
    const server = fakeServer();
    server.on("GET", "/students/", () => apiError(status, "GATEWAY", "no server behind"));

    await expect(api("/students/")).rejects.toMatchObject({ status });

    expect(isReachable()).toBe(false);
  });

  it.each([400, 403, 404, 500])("takes the server's own %i as an answer", async (status) => {
    const server = fakeServer();
    // A read the device does not keep: it always asks the server (`kept.ts`).
    server.on("GET", "/accounts/", () => apiError(status, "REFUSED", "the server said no"));
    markOutOfReach();

    await expect(api("/accounts/")).rejects.toMatchObject({ status });

    expect(isReachable()).toBe(true);
  });

  it("asks the health check until it answers, then stops asking", async () => {
    const server = fakeServer();
    server.on("GET", "/health/", noAnswer);
    markOutOfReach();

    await vi.advanceTimersByTimeAsync(10_000);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(server.callsTo("GET", "/health/")).toHaveLength(2);
    expect(isReachable()).toBe(false);

    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(isReachable()).toBe(true);

    await vi.advanceTimersByTimeAsync(30_000);
    expect(server.callsTo("GET", "/health/")).toHaveLength(3);
  });

  it("does not take the gateway's answer to the health check for the server's", async () => {
    const server = fakeServer();
    server.on("GET", "/health/", () => apiError(502, "GATEWAY", "no server behind"));
    markOutOfReach();

    await ask();

    expect(isReachable()).toBe(false);
  });

  it("believes the device at once when it loses its network", () => {
    fakeServer();

    window.dispatchEvent(new Event("offline"));

    expect(isReachable()).toBe(false);
  });

  it("does not take an answer to a request sent before the device lost its network for the server's return", async () => {
    // Seen in the browser: a read on its way when the line went was answered a moment after,
    // and the app said the server was there until the next request failed.
    const server = fakeServer();
    let answer: (response: Response) => void = () => undefined;
    server.on("GET", "/accounts/", () => new Promise<Response>((resolve) => (answer = resolve)));
    const asked = api("/accounts/");
    await vi.advanceTimersByTimeAsync(0);

    window.dispatchEvent(new Event("offline"));
    answer(json([]));
    await asked;

    expect(isReachable()).toBe(false);
  });

  it("takes an answer to a request sent after the device lost its network as the server's return", async () => {
    // A device may say it has no network while it has one: an answer then is still an answer.
    const server = fakeServer();
    server.on("GET", "/accounts/", () => json([]));
    window.dispatchEvent(new Event("offline"));
    expect(isReachable()).toBe(false);

    await api("/accounts/");

    expect(isReachable()).toBe(true);
  });

  it("does not take the health check's answer for the server's return when the device lost its network while it was asked", async () => {
    const server = fakeServer();
    let answer: (response: Response) => void = () => undefined;
    server.on("GET", "/health/", () => new Promise<Response>((resolve) => (answer = resolve)));
    markOutOfReach();
    const asked = ask();
    await vi.advanceTimersByTimeAsync(0);

    window.dispatchEvent(new Event("offline"));
    answer(json({ status: "ok" }));
    await asked;

    expect(isReachable()).toBe(false);
  });

  it("asks the server when the device says its network is back, and believes only the server", async () => {
    const server = fakeServer();
    server.on("GET", "/health/", noAnswer);
    markOutOfReach();

    window.dispatchEvent(new Event("online"));
    await vi.advanceTimersByTimeAsync(0);
    expect(server.callsTo("GET", "/health/")).toHaveLength(1);
    expect(isReachable()).toBe(false);

    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    window.dispatchEvent(new Event("online"));
    await vi.advanceTimersByTimeAsync(0);
    expect(isReachable()).toBe(true);
  });
});
