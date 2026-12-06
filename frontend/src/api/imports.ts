import { useQuery } from "@tanstack/react-query";

import type { StatusKey } from "../design/status";
import { api, apiFile } from "./client";
import type { Schemas } from "./client";

export type ImportBatch = Schemas["ImportBatch"];
export type ImportBatchDetail = Schemas["ImportBatchDetail"];
export type ImportRow = Schemas["ImportRow"];
export type Differences = Schemas["Differences"];
export type Difference = Schemas["Difference"];

/** Everything read about the import, refreshed together after any command on it. */
export const importsKey = ["imports"] as const;

/** The uploaded batches, the latest first. */
export function useImportBatches() {
  return useQuery({
    queryKey: [...importsKey, "list"],
    queryFn: () => api<ImportBatch[]>("/imports/"),
  });
}

/** One batch: its counts, how far its trial or posting has gone, and its flagged lines. */
export function useImportBatch(id: number) {
  return useQuery({
    queryKey: [...importsKey, "one", id],
    queryFn: () => api<ImportBatchDetail>(`/imports/${id}/`),
  });
}

/** The file beside what the trial or the posting wrote. Read once there is something to set. */
export function useDifferences(id: number, enabled: boolean) {
  return useQuery({
    queryKey: [...importsKey, "differences", id],
    queryFn: () => api<Differences>(`/imports/${id}/differences/`),
    enabled,
  });
}

/** The blank template, saved under its own name through the browser. */
export async function downloadTemplate(): Promise<void> {
  const file = await apiFile("/imports/template/");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = "metc-start-up-template.xlsx";
  link.click();
  URL.revokeObjectURL(link.href);
}

export const IMPORT_STATE: Record<ImportBatch["status"], StatusKey> = {
  problems: "import.problems",
  ready: "import.ready",
  tried: "import.tried",
  approved: "import.approved",
  posted: "import.posted",
};
