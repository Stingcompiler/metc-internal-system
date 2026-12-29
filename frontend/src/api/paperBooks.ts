import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api } from "./client";
import type { Schemas } from "./client";
import { pagePath } from "./paging";
import type { Listing } from "./paging";

/** A numbered book of emergency receipts in a collector's hands, and how its leaves stand. */
export type PaperBook = Schemas["PaperBook"];
export type PaperBookHolder = Schemas["PaperBookHolder"];

export const PAPER_BOOKS = ["receipts", "paper", "books"] as const;
const BOOKS = "/payments/paper-books/";

/** Where a book stands with the box that is open now. */
export function bookState(book: PaperBook): StatusKey {
  if (book.finished) {
    return "paperBook.finished";
  }
  return book.matched_now ? "paperBook.matched" : "paperBook.unmatched";
}

/** A book the box open now still waits on before it is closed by hand. */
export const awaitsMatch = (book: PaperBook) => !book.finished && !book.matched_now;

export function usePaperBooks(enabled = true) {
  return useQuery({
    queryKey: [...PAPER_BOOKS, "list"],
    // The books still in use are the latest handed out: the first page holds them.
    queryFn: () => api<Listing<PaperBook>>(pagePath(BOOKS)),
    enabled,
  });
}

/** Who a book may be handed to. The finance manager's to read. */
export function usePaperBookHolders(enabled: boolean) {
  return useQuery({
    queryKey: [...PAPER_BOOKS, "holders"],
    queryFn: () => api<PaperBookHolder[]>(`${BOOKS}holders/`),
    enabled,
  });
}
