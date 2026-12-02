import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { serveList } from "../test/app";
import { fakeServer } from "../test/server";
import { pagePath, usePagedList } from "./paging";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

interface Row {
  id: number;
}

describe("paged lists", () => {
  it("always asks for a size and an offset", () => {
    expect(pagePath("/identity/users/")).toBe("/identity/users/?limit=50&offset=0");
    expect(pagePath("/identity/users/", { search: "a b" }, 3)).toBe(
      "/identity/users/?search=a+b&limit=50&offset=100",
    );
  });

  it("keeps the rows on screen while another filter of the same list loads", async () => {
    const server = fakeServer();
    serveList(server, "/access/grant-requests/", [{ id: 1 }], "status=pending");
    serveList(server, "/access/grant-requests/", [{ id: 1 }, { id: 2 }]);
    const { result, rerender } = renderHook(
      ({ pending }) =>
        usePagedList<Row>(["grants"], "/access/grant-requests/", pending ? { status: "pending" } : {}),
      { wrapper, initialProps: { pending: true } },
    );
    await waitFor(() => expect(result.current.data?.results).toHaveLength(1));

    rerender({ pending: false });

    expect(result.current.data?.results).toHaveLength(1);
    await waitFor(() => expect(result.current.data?.results).toHaveLength(2));
  });

  it("never shows one list's rows as another's while that one loads", async () => {
    const server = fakeServer();
    serveList(server, "/access/assignments/", [{ id: 40 }], "user=9&open=true");
    serveList(server, "/access/assignments/", [{ id: 41 }, { id: 42 }], "user=10&open=true");
    const { result, rerender } = renderHook(
      ({ id }) =>
        usePagedList<Row>(["assignments", "of", id], "/access/assignments/", {
          user: String(id),
          open: "true",
        }),
      { wrapper, initialProps: { id: 9 } },
    );
    await waitFor(() => expect(result.current.data?.results).toEqual([{ id: 40 }]));

    rerender({ id: 10 });

    expect(result.current.data).toBeUndefined();
    await waitFor(() => expect(result.current.data?.results).toHaveLength(2));
  });
});
