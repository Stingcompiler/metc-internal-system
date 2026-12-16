import type { QueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Schemas } from "./client";
import type { Program } from "./college";
import { pagePath } from "./paging";
import type { Listing } from "./paging";

/** A list its form read a moment ago is not read a second time here. */
const FRESH_MS = 60_000;

/**
 * Reads the lists the registry's forms choose from: departments, years, certificate types,
 * each department's programs and each program's prices. A form is then ready when the server
 * is out of reach though it was never opened on this device (developer's decision of
 * 2026-12-11: preparing works offline). The answers go where a form looks for them, under
 * the forms' own keys, and to the device's copies as any read does.
 *
 * It is a courtesy: a list that cannot be read is read by its form, and says so there.
 * `stopped` says the page that asked is gone, as at sign-out or when the server is lost
 * again: nothing more is read then, so two readings never run side by side.
 */
export async function readFormLists(
  client: QueryClient,
  user: number,
  stopped: () => boolean = () => false,
): Promise<void> {
  const read = <Answer>(queryKey: readonly unknown[], path: string) =>
    client.fetchQuery({ queryKey, queryFn: () => api<Answer>(path), staleTime: FRESH_MS });
  try {
    const [departments] = await Promise.all([
      read<Schemas["Department"][]>(["departments", user], "/college/departments/"),
      read(["years"], "/college/years/"),
      read(["certificate-types"], "/students/certificate-types/"),
    ]);
    // One after another: a sign-in is not the moment for a burst of requests.
    for (const department of departments) {
      if (stopped()) {
        return;
      }
      const id = String(department.id);
      const programs = await read<Listing<Program>>(
        ["programs", "of-department", id],
        pagePath("/college/programs/", { department: id }),
      );
      for (const program of programs.results) {
        if (stopped()) {
          return;
        }
        await read(["programs", "tariffs", program.id], `/college/programs/${program.id}/tariffs/`);
      }
    }
  } catch {
    // Nothing to say: the form that needs a list asks for it, and shows why it has none.
  }
}
