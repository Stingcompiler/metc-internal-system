import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";

import { App } from "../App";
import { createQueryClient } from "../api/queryClient";
import { SessionProvider } from "../session/SessionProvider";
import { fakeServer, json } from "./server";
import type { FakeServer } from "./server";

export const ADMIN = {
  id: 1,
  email: "admin@example.com",
  full_name: "مدير النظام",
  ui_theme: "system",
};

export function renderApp(route = "/") {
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

/** The app as `main.tsx` builds it: its cache follows whether the server answers. */
export function renderAppAsBuilt(route = "/") {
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

/** A server where the given user is already signed in with these permissions. */
export function serverFor(
  permissions: string[],
  user = ADMIN,
  me: { mfa_enabled?: boolean; mfa_required?: boolean } = {},
): FakeServer {
  const server = fakeServer();
  server.on("POST", "/auth/refresh/", () => json({ access: "token", user }));
  server.on("GET", "/auth/me/", () =>
    json({ user, roles: [], permissions, mfa_enabled: false, mfa_required: false, ...me }),
  );
  server.on("GET", "/college/departments/", () => json([]));
  return server;
}

export function page<T>(results: T[]) {
  return { count: results.length, next: null, previous: null, results };
}

/** The address the screens ask a list for: the size is always sent, never left to the server. */
export function listPath(path: string, filters = "", offset = 0): string {
  return `${path}?${filters ? `${filters}&` : ""}limit=50&offset=${offset}`;
}

/** Serves a list the way the API does: fifty rows a page, cut by `limit` and `offset`. */
export function serveList(
  server: FakeServer,
  path: string,
  rows: unknown[] | (() => unknown[]),
  filters = "",
) {
  const all = () => (typeof rows === "function" ? rows() : rows);
  for (let offset = 0; offset < 500; offset += 50) {
    server.on("GET", listPath(path, filters, offset), () =>
      json({ ...page(all().slice(offset, offset + 50)), count: all().length }),
    );
  }
}
