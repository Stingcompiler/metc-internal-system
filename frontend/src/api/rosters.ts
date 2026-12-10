import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api, apiFile } from "./client";
import type { Schemas } from "./client";

export type Roster = Schemas["Roster"];
export type RosterDetail = Schemas["RosterDetail"];
export type RosterRow = Schemas["RosterRow"];

/** Everything read about the lists of students, refreshed together after any command on one. */
export const rostersKey = ["rosters"] as const;

/** The uploaded lists of the user's programs, the latest first. */
export function useRosters() {
  return useQuery({
    queryKey: [...rostersKey, "list"],
    queryFn: () => api<Roster[]>("/rosters/"),
  });
}

/** One list: its counts, how far its posting has gone, and the lines with something to say. */
export function useRoster(id: number) {
  return useQuery({
    queryKey: [...rostersKey, "one", id],
    queryFn: () => api<RosterDetail>(`/rosters/${id}/`),
  });
}

/** The blank list with its two headers, saved under its own name through the browser. */
export async function downloadRosterTemplate(): Promise<void> {
  const file = await apiFile("/rosters/template/");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = "metc-students-list.xlsx";
  link.click();
  URL.revokeObjectURL(link.href);
}

export const ROSTER_STATE: Record<Roster["status"], StatusKey> = {
  problems: "roster.problems",
  ready: "roster.ready",
  posted: "roster.posted",
};

export const ROW_OUTCOME: Record<Exclude<RosterRow["outcome"], "">, StatusKey> = {
  opened: "rosterRow.opened",
  on_file: "rosterRow.on_file",
  refused: "rosterRow.refused",
};
