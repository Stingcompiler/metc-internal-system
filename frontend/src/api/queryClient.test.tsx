import { QueryClientProvider, useMutation, useQuery } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { apiError, fakeServer, json, noAnswer } from "../test/server";
import { api } from "./client";
import { createQueryClient } from "./queryClient";
import { ask, isReachable, markOutOfReach } from "./reach";

function within() {
  const client = createQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

const useStudents = () =>
  useQuery({ queryKey: ["students"], queryFn: () => api<string[]>("/students/") });

describe("the pages' cache while the server is out of reach", () => {
  it("keeps what a page shows when its next read gets no answer, and reads again when the server is back", async () => {
    const server = fakeServer();
    server.on("GET", "/students/", () => json(["آمنة"]));
    const { client, wrapper } = within();
    const { result } = renderHook(useStudents, { wrapper });
    await waitFor(() => expect(result.current.data).toEqual(["آمنة"]));

    server.on("GET", "/students/", noAnswer);
    server.on("GET", "/health/", noAnswer);
    // Not awaited: the read it starts waits for the server, and so would this.
    act(() => void client.invalidateQueries());

    await waitFor(() => expect(result.current.fetchStatus).toBe("paused"));
    expect(isReachable()).toBe(false);
    expect(result.current.status).toBe("success");
    expect(result.current.isError).toBe(false);
    expect(result.current.data).toEqual(["آمنة"]);

    server.on("GET", "/students/", () => json(["آمنة", "مصعب"]));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await act(() => ask());

    await waitFor(() => expect(result.current.data).toEqual(["آمنة", "مصعب"]));
    expect(result.current.fetchStatus).toBe("idle");
  });

  it("leaves a page never read waiting, not failed", async () => {
    const server = fakeServer();
    server.on("GET", "/students/", noAnswer);
    server.on("GET", "/health/", noAnswer);
    const { wrapper } = within();

    const { result } = renderHook(useStudents, { wrapper });

    await waitFor(() => expect(result.current.fetchStatus).toBe("paused"));
    expect(result.current.status).toBe("pending");
    expect(result.current.isError).toBe(false);
  });

  it("fails a read at once when the server itself answers with an error", async () => {
    const server = fakeServer();
    server.on("GET", "/students/", () => apiError(500, "BROKEN", "the server broke"));
    const { wrapper } = within();

    const { result } = renderHook(useStudents, { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(server.callsTo("GET", "/students/")).toHaveLength(1);
  });

  it("fails a command at once when the server is out of reach, and never sends it later by itself", async () => {
    const server = fakeServer();
    server.on("POST", "/students/", noAnswer);
    server.on("GET", "/health/", noAnswer);
    markOutOfReach();
    const { wrapper } = within();
    const { result } = renderHook(
      () => useMutation({ mutationFn: () => api("/students/", { method: "POST", body: {} }) }),
      { wrapper },
    );

    act(() => result.current.mutate());

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.isPaused).toBe(false);
    expect(result.current.error).toMatchObject({ status: 0 });

    server.on("POST", "/students/", () => json({ id: 1 }, 201));
    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await act(() => ask());
    expect(isReachable()).toBe(true);
    expect(server.callsTo("POST", "/students/")).toHaveLength(1);
  });
});
