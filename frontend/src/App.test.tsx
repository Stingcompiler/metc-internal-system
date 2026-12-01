import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { t } from "./i18n";

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
}

function mockHealth(response: Response | Error) {
  const fetchMock = vi.fn(() =>
    response instanceof Error ? Promise.reject(response) : Promise.resolve(response),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("shows the server as online when the health check answers", async () => {
    const fetchMock = mockHealth(Response.json({ status: "ok", database: "ok" }));

    renderApp();

    expect(await screen.findByText(t("server.online"))).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/health/", expect.anything());
  });

  it("explains what to do when the server cannot be reached, and retries", async () => {
    const fetchMock = mockHealth(new TypeError("network down"));

    renderApp();

    expect(await screen.findByText(t("server.offline"))).toBeInTheDocument();
    expect(screen.getByText(t("server.offlineHint"))).toBeInTheDocument();

    fetchMock.mockImplementation(() => Promise.resolve(Response.json({ status: "ok", database: "ok" })));
    await userEvent.click(screen.getByRole("button", { name: t("server.retry") }));

    expect(await screen.findByText(t("server.online"))).toBeInTheDocument();
  });

  it("treats an error status from the server as offline", async () => {
    mockHealth(Response.json({ status: "unavailable" }, { status: 503 }));

    renderApp();

    expect(await screen.findByText(t("server.offline"))).toBeInTheDocument();
  });

  it("switches theme immediately and remembers the choice", async () => {
    mockHealth(Response.json({ status: "ok", database: "ok" }));
    renderApp();

    await userEvent.click(screen.getByRole("radio", { name: t("theme.warm") }));
    expect(document.documentElement.dataset.theme).toBe("warm");
    expect(window.localStorage.getItem("metc.theme")).toBe("warm");

    await userEvent.click(screen.getByRole("radio", { name: t("theme.dark") }));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("offers the four theme choices by name", () => {
    mockHealth(Response.json({ status: "ok", database: "ok" }));
    renderApp();

    for (const key of ["theme.system", "theme.light", "theme.dark", "theme.warm"] as const) {
      expect(screen.getByRole("radio", { name: t(key) })).toBeInTheDocument();
    }
    expect(screen.getByRole("radio", { name: t("theme.system") })).toBeChecked();
  });
});
