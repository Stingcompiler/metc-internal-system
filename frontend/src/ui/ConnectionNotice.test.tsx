import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { formatDateTime } from "../design/format";
import { api } from "../api/client";
import { keepAccount, keepAnswer } from "../api/kept";
import { createQueryClient } from "../api/queryClient";
import { markOutOfReach } from "../api/reach";
import { t } from "../i18n";
import { fakeServer, noAnswer } from "../test/server";
import { ConnectionNotice } from "./ConnectionNotice";

/** The device loses its network, or says it is back: then the server is asked, and answers. */
async function goOnline(online: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(online);
  await act(async () => {
    window.dispatchEvent(new Event(online ? "online" : "offline"));
    await Promise.resolve();
  });
}

function shown(client = new QueryClient()) {
  render(
    <QueryClientProvider client={client}>
      <ConnectionNotice />
    </QueryClientProvider>,
  );
  return client;
}

describe("the connection notice", () => {
  beforeEach(() => {
    // The health check answers: the server is there whenever the device has a network.
    fakeServer();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("says nothing while the device is connected", () => {
    shown();

    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says the connection is gone and when the server last answered, then goes when it is back", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-06T07:30:00Z"));
    await api("/accounts/").catch(() => undefined);
    vi.setSystemTime(new Date("2026-12-06T09:00:00Z"));
    shown();

    await goOnline(false);

    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent(t("connection.offline"));
    expect(notice).toHaveTextContent(
      `${t("connection.lastSync")}: ${formatDateTime("2026-12-06T07:30:00Z")}`,
    );
    expect(notice).not.toHaveTextContent(t("connection.fromDevice"));
    expect(notice).not.toHaveTextContent(t("connection.waiting"));

    await goOnline(true);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says since when on a page opened again without a connection, from what the device remembers", async () => {
    localStorage.setItem("metc.lastSync", String(Date.parse("2026-12-06T05:15:00Z")));
    shown();

    await goOnline(false);

    expect(screen.getByRole("status")).toHaveTextContent(
      `${t("connection.lastSync")}: ${formatDateTime("2026-12-06T05:15:00Z")}`,
    );
  });

  it("says how old the oldest copy on show is, when pages are answered from the device", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await keepAccount({ id: 7 }, 10);
    await keepAnswer("/students/3/", { id: 3 }, Date.parse("2026-12-06T04:00:00Z"));
    await keepAnswer("/students/4/", { id: 4 }, Date.parse("2026-12-06T06:00:00Z"));
    vi.setSystemTime(new Date("2026-12-06T09:00:00Z"));
    shown();
    await goOnline(false);
    expect(screen.getByRole("status")).not.toHaveTextContent(t("connection.fromDevice"));

    await act(async () => {
      await api("/students/4/");
      await api("/students/3/");
    });

    expect(screen.getByRole("status")).toHaveTextContent(
      `${t("connection.fromDevice")}: ${formatDateTime("2026-12-06T04:00:00Z")}`,
    );
  });

  it("says that what the device never read has to wait", async () => {
    const client = createQueryClient();
    function Page() {
      useQuery({ queryKey: ["students", 9], queryFn: () => api("/students/9/") });
      return null;
    }
    render(
      <QueryClientProvider client={client}>
        <ConnectionNotice />
        <Page />
      </QueryClientProvider>,
    );
    // The first read is answered (no such student in this test) before the line goes.
    await waitFor(() => expect(client.getQueryState(["students", 9])?.status).toBe("error"));
    expect(screen.queryByRole("status")).toBeNull();

    fakeServer().on("GET", "/health/", noAnswer);
    await goOnline(false);
    act(() => void client.invalidateQueries());

    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(t("connection.waiting")),
    );
  });

  it("says nothing was read yet when the device was never in sync", async () => {
    shown();

    await goOnline(false);

    expect(screen.getByRole("status")).toHaveTextContent(t("connection.never"));
  });

  it("says so when the server stops answering though the device still has its network", () => {
    shown();
    expect(navigator.onLine).toBe(true);

    act(() => markOutOfReach());

    expect(screen.getByRole("status")).toHaveTextContent(t("connection.offline"));
  });

  it("stays when the device says its network is back but the server still does not answer", async () => {
    fakeServer().on("GET", "/health/", noAnswer);
    shown();
    await goOnline(false);

    await goOnline(true);

    expect(screen.getByRole("status")).toHaveTextContent(t("connection.offline"));
  });
});
