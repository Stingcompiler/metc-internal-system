import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api } from "./client";

/** Rows on one page. Sent with every list request, so no screen leans on the server's default. */
export const PAGE_SIZE = 50;

export interface Listing<Row> {
  count: number;
  results: Row[];
}

export function pagePath(path: string, filters: Record<string, string> = {}, page = 1): string {
  const params = new URLSearchParams(filters);
  params.set("limit", String(PAGE_SIZE));
  params.set("offset", String((page - 1) * PAGE_SIZE));
  return `${path}?${params.toString()}`;
}

/**
 * One page of a server list, with what a pager needs to reach the others.
 *
 * `key` names the list; `filters` narrow it. Changing a filter starts again from
 * the first page. While another page or filter of the same list loads, the rows
 * already shown stay; rows of a different list are never shown in its place.
 */
export function usePagedList<Row>(
  key: readonly unknown[],
  path: string,
  filters: Record<string, string> = {},
) {
  const signature = new URLSearchParams(filters).toString();
  const [at, setAt] = useState({ signature, page: 1 });
  const page = at.signature === signature ? at.page : 1;
  const top = useRef<HTMLHeadingElement>(null);
  const list = JSON.stringify(key);

  const query = useQuery({
    queryKey: [...key, signature, page],
    queryFn: () => api<Listing<Row>>(pagePath(path, filters, page)),
    placeholderData: (previous, previousQuery) =>
      previousQuery && JSON.stringify(previousQuery.queryKey.slice(0, key.length)) === list
        ? previous
        : undefined,
  });

  const pages = query.data ? Math.max(1, Math.ceil(query.data.count / PAGE_SIZE)) : page;
  // Rows were removed after this page was opened, and it no longer exists.
  if (query.data && !query.isPlaceholderData && page > pages) {
    setAt({ signature, page: pages });
  }

  return {
    data: query.data,
    error: query.error,
    isPending: query.isPending,
    page,
    pages,
    /** Put on the heading above the list: the reader is taken there when the page changes. */
    top,
    goTo(next: number) {
      setAt({ signature, page: next });
      top.current?.focus();
    },
  };
}
