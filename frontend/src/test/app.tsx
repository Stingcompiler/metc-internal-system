import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";

import { App } from "../App";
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

/** A server where the given user is already signed in with these permissions. */
export function serverFor(permissions: string[], user = ADMIN): FakeServer {
  const server = fakeServer();
  server.on("POST", "/auth/refresh/", () => json({ access: "token", user }));
  server.on("GET", "/auth/me/", () => json({ user, roles: [], permissions }));
  server.on("GET", "/college/departments/", () => json([]));
  return server;
}

export function page<T>(results: T[]) {
  return { count: results.length, next: null, previous: null, results };
}
