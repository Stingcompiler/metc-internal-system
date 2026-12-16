/**
 * The lists the registry's forms choose from are read once an account that opens files is
 * in, so that a form never opened on the device is ready when the server is out of reach
 * (developer's decision of 2026-12-11: preparing works offline).
 */
import { QueryClient } from "@tanstack/react-query";
import { act, cleanup, screen, waitFor } from "@testing-library/react";
import { openDB } from "idb";
import { afterEach, describe, expect, it, vi } from "vitest";

import { forgetOwner } from "./api/kept";
import { pagePath } from "./api/paging";
import { ask, markOutOfReach } from "./api/reach";
import { readFormLists } from "./api/readAhead";
import { t } from "./i18n";
import { ADMIN, renderAppAsBuilt, serveList, serverFor } from "./test/app";
import { json, noAnswer } from "./test/server";
import type { FakeServer } from "./test/server";
import { CLOSED, FOREIGN, IT, PROGRAM, SUDANESE, TARIFFS, YEAR } from "./test/students";

const PROGRAMS = pagePath("/college/programs/", { department: String(IT.id) });
const LISTS = [
  "/college/departments/",
  "/college/years/",
  "/students/certificate-types/",
  PROGRAMS,
  `/college/programs/${PROGRAM.id}/tariffs/`,
];

function college(permissions: string[]): FakeServer {
  const server = serverFor(permissions);
  server.on("POST", "/auth/refresh/", () =>
    json({ access: "token", user: ADMIN, idle_lock_minutes: 10 }),
  );
  server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
  server.on("GET", "/college/departments/", () => json([IT]));
  server.on("GET", "/college/years/", () => json([YEAR, CLOSED]));
  server.on("GET", "/students/certificate-types/", () => json([SUDANESE, FOREIGN]));
  serveList(server, "/college/programs/", [PROGRAM], `department=${IT.id}`);
  server.on("GET", `/college/programs/${PROGRAM.id}/tariffs/`, () => json(TARIFFS));
  return server;
}

async function keptPaths(): Promise<string[]> {
  const db = await openDB("metc-kept");
  const paths = (await db.getAllKeys("answers")) as string[];
  db.close();
  return paths;
}

afterEach(() => {
  vi.useRealTimers();
});

describe("the lists the forms choose from", () => {
  it("are on the device of whoever opens files, though no form was opened", async () => {
    const server = college(["students.read", "students.write"]);
    renderAppAsBuilt("/");
    await screen.findByRole("button", { name: t("home.signOut") });

    await waitFor(async () => expect(await keptPaths()).toEqual(expect.arrayContaining(LISTS)));
    // Each department's programs are asked for by department, one after another.
    expect(server.callsTo("GET", PROGRAMS)).toHaveLength(1);
  });

  it("let the admission form open without a connection on a device that never opened it", async () => {
    const server = college(["students.read", "students.write"]);
    renderAppAsBuilt("/");
    await screen.findByRole("button", { name: t("home.signOut") });
    await waitFor(async () => expect(await keptPaths()).toEqual(expect.arrayContaining(LISTS)));
    await waitFor(() => expect(localStorage.getItem("metc.lastSync")).not.toBeNull());
    cleanup();
    forgetOwner();
    for (const path of ["/auth/me/", "/health/", ...LISTS]) {
      server.on("GET", path, noAnswer);
    }
    server.on("POST", "/auth/refresh/", noAnswer);

    renderAppAsBuilt("/students/new");

    expect(
      await screen.findByRole("option", { name: `${PROGRAM.name} (${PROGRAM.degree_label})` }),
    ).toBeInTheDocument();
    expect(screen.getByRole("option", { name: YEAR.name })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: new RegExp(SUDANESE.name) })).toBeInTheDocument();
    expect(await screen.findByText(new RegExp(t("connection.offline")))).toBeInTheDocument();
  });

  it("are read again when the server returns after an outage, and not while it is away", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    const server = college(["students.read", "students.write"]);
    renderAppAsBuilt("/");
    await screen.findByRole("button", { name: t("home.signOut") });
    await waitFor(async () => expect(await keptPaths()).toEqual(expect.arrayContaining(LISTS)));
    expect(server.callsTo("GET", "/students/certificate-types/")).toHaveLength(1);

    server.on("GET", "/health/", noAnswer);
    vi.setSystemTime(Date.now() + 10 * 60_000);
    await act(async () => {
      markOutOfReach();
      await Promise.resolve();
    });
    await screen.findByText(new RegExp(t("connection.offline")));
    expect(server.callsTo("GET", "/students/certificate-types/")).toHaveLength(1);

    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    await act(async () => {
      await ask();
    });

    await waitFor(() =>
      expect(server.callsTo("GET", `/college/programs/${PROGRAM.id}/tariffs/`)).toHaveLength(2),
    );
    expect(server.callsTo("GET", "/students/certificate-types/")).toHaveLength(2);
  });

  it("are not read for an account that opens no files", async () => {
    const server = college(["students.read"]);
    renderAppAsBuilt("/");
    await screen.findByRole("button", { name: t("home.signOut") });
    await waitFor(() => expect(server.callsTo("GET", "/auth/me/")).not.toHaveLength(0));
    await new Promise((resolve) => setTimeout(resolve, 50));

    expect(server.callsTo("GET", "/students/certificate-types/")).toEqual([]);
    expect(server.callsTo("GET", PROGRAMS)).toEqual([]);
  });

  it("are a courtesy: a list that cannot be read stops nothing, and its form asks for it", async () => {
    const server = college(["students.read", "students.write"]);
    server.on("GET", "/college/years/", () => json({ code: "ERROR", message: "خطأ" }, 500));

    await expect(readFormLists(new QueryClient(), ADMIN.id)).resolves.toBeUndefined();
  });

  it("stop being read once the page that asked is gone, as at sign-out", async () => {
    const server = college(["students.read", "students.write"]);
    let gone = false;
    server.on("GET", "/college/departments/", () => {
      gone = true;
      return json([IT]);
    });

    await readFormLists(new QueryClient(), ADMIN.id, () => gone);

    expect(server.callsTo("GET", PROGRAMS)).toEqual([]);
    expect(server.callsTo("GET", `/college/programs/${PROGRAM.id}/tariffs/`)).toEqual([]);
  });
});
