import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { formatDateTime } from "../design/format";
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
    vi.restoreAllMocks();
  });

  it("says nothing while the device is connected", () => {
    shown();

    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says the connection is gone and when the shown data was last read, then goes when it is back", async () => {
    const client = new QueryClient();
    client.setQueryData(["older"], 1, { updatedAt: Date.parse("2026-12-06T06:00:00Z") });
    client.setQueryData(["newest"], 2, { updatedAt: Date.parse("2026-12-06T07:30:00Z") });
    shown(client);

    await goOnline(false);

    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent(t("connection.offline"));
    expect(notice).toHaveTextContent(
      `${t("connection.lastSync")}: ${formatDateTime("2026-12-06T07:30:00Z")}`,
    );

    await goOnline(true);
    expect(screen.queryByRole("status")).toBeNull();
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
