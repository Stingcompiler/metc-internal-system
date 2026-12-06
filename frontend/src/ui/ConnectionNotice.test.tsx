import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { formatDateTime } from "../design/format";
import { t } from "../i18n";
import { ConnectionNotice } from "./ConnectionNotice";

function goOnline(online: boolean) {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(online);
  act(() => {
    window.dispatchEvent(new Event(online ? "online" : "offline"));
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
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("says nothing while the device is connected", () => {
    shown();

    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says the connection is gone and when the shown data was last read, then goes when it is back", () => {
    const client = new QueryClient();
    client.setQueryData(["older"], 1, { updatedAt: Date.parse("2026-12-06T06:00:00Z") });
    client.setQueryData(["newest"], 2, { updatedAt: Date.parse("2026-12-06T07:30:00Z") });
    shown(client);

    goOnline(false);

    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent(t("connection.offline"));
    expect(notice).toHaveTextContent(
      `${t("connection.lastSync")}: ${formatDateTime("2026-12-06T07:30:00Z")}`,
    );

    goOnline(true);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("says nothing was read yet when the device was never in sync", () => {
    shown();

    goOnline(false);

    expect(screen.getByRole("status")).toHaveTextContent(t("connection.never"));
  });
});
