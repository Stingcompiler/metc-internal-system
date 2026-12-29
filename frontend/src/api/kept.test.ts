import { openDB } from "idb";
import { describe, expect, it } from "vitest";

import { apiError, fakeServer, json, noAnswer } from "../test/server";
import { api } from "./client";
import {
  KEPT_HOURS,
  dropKept,
  forgetOwner,
  isKept,
  keepAccount,
  keepAnswer,
  keptAccount,
  keptAnswer,
  oldestShown,
} from "./kept";
import { ask, isReachable, markOutOfReach } from "./reach";

const AMNA = { id: 7, full_name: "آمنة الطيب" };
const MUSAB = { id: 8, full_name: "مصعب حسن" };
const FILE = { id: 3, name_ar: "رفيدة عمر صالح", id_document_no: "P1234567", phone: "0912345678" };
const HOUR = 3_600_000;

async function keptOnDevice(): Promise<string[]> {
  const db = await openDB("metc-kept");
  const paths = (await db.getAllKeys("answers")) as string[];
  db.close();
  return paths;
}

describe("what the device keeps of what it read", () => {
  it("keeps an answer for whoever asked, not for whoever signed in while it was on its way", async () => {
    const server = fakeServer();
    let answer: (response: Response) => void = () => {};
    server.on("GET", "/students/3/", () => new Promise<Response>((done) => (answer = done)));
    await keepAccount(AMNA, 10);
    const asked = api("/students/3/");
    await keepAccount(MUSAB, 10);

    answer(json(FILE));
    await asked;
    await new Promise((settle) => setTimeout(settle, 50));

    expect(await keptOnDevice()).toEqual([]);
  });

  it("answers a read from its copy when the server stops answering, and says when it was read", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    const before = Date.now();
    await api("/students/3/");
    expect(oldestShown()).toBeNull();

    server.on("GET", "/students/3/", noAnswer);
    const again = await api<typeof FILE>("/students/3/");

    expect(again.name_ar).toBe("رفيدة عمر صالح");
    expect(isReachable()).toBe(false);
    expect(oldestShown()).toBeGreaterThanOrEqual(before);
    expect(oldestShown()).toBeLessThanOrEqual(Date.now());
  });

  it("does not ask a network known not to answer for a read it holds, or one it does not", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");
    markOutOfReach();

    await api("/students/3/");
    await expect(api("/students/4/")).rejects.toMatchObject({ status: 0 });

    expect(server.callsTo("GET", "/students/3/")).toHaveLength(1);
    expect(server.callsTo("GET", "/students/4/")).toHaveLength(0);
  });

  it("answers from its copy when the gateway answers in the server's place", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");

    server.on("GET", "/students/3/", () => apiError(502, "GATEWAY", "no server behind"));

    expect(await api<typeof FILE>("/students/3/")).toMatchObject({ name_ar: "رفيدة عمر صالح" });
  });

  it("never keeps an identity document's number", async () => {
    const server = fakeServer();
    server.on("GET", "/students/", () => json({ count: 1, results: [FILE] }));
    await keepAccount(AMNA, 10);
    const read = await api<{ results: (typeof FILE)[] }>("/students/");
    expect(read.results[0]?.id_document_no).toBe("P1234567");

    markOutOfReach();
    const copy = await api<{ results: (typeof FILE)[] }>("/students/");

    expect(copy.results[0]?.id_document_no).toBe("");
    expect(copy.results[0]?.phone).toBe("0912345678");
  });

  it.each([
    "/reports/arrears/",
    "/treasury/sessions/",
    "/accounts/",
    "/audit/finance/",
    "/access/grants/",
    "/permits/batches/",
    "/payments/receipts/",
    "/auth/devices/",
  ])("keeps nothing of %s", async (path) => {
    const server = fakeServer();
    server.on("GET", path, () => json({ secret: 1 }));
    await keepAccount(AMNA, 10);
    expect(isKept(path)).toBe(false);
    await api(path);

    server.on("GET", path, noAnswer);

    await expect(api(path)).rejects.toMatchObject({ status: 0 });
    expect(await keptOnDevice()).toEqual([]);
  });

  it.each([
    "/auth/me/",
    "/college/departments/",
    "/college/years/",
    "/students/?limit=50&offset=0",
    "/students/3/",
    "/students/enrollments/5/registrations/",
    "/fees/enrollments/5/statement/",
    "/permits/?enrollment=5",
    "/permits/9/",
    "/payments/permits/9/quote/?currency=SDG",
    "/treasury/currencies/",
    "/treasury/rates/",
  ])("keeps %s", (path) => {
    expect(isKept(path)).toBe(true);
  });

  it("keeps a command's answer never, whatever its address", async () => {
    const server = fakeServer();
    server.on("POST", "/students/3/contact/", () => json(FILE));
    await keepAccount(AMNA, 10);

    await api("/students/3/contact/", { method: "POST", body: {} });

    expect(await keptOnDevice()).toEqual([]);
  });

  it("shows one account's copies to no other account on the device", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");

    await keepAccount(MUSAB, 10);
    markOutOfReach();

    await expect(api("/students/3/")).rejects.toMatchObject({ status: 0 });
    expect(await keptOnDevice()).toEqual([]);
  });

  it("does not show a copy that another account left behind", async () => {
    await keepAccount(AMNA, 10);
    const db = await openDB("metc-kept");
    await db.put("answers", { path: "/students/3/", user: MUSAB.id, readAt: Date.now(), body: FILE });
    db.close();

    expect(await keptAnswer("/students/3/")).toBeNull();
  });

  it("keeps nothing while nobody is signed in on the page", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));

    await api("/students/3/");

    expect(await keptOnDevice()).toEqual([]);
  });

  it("does not show a copy older than its hours", async () => {
    await keepAccount(AMNA, 10);
    const now = Date.now();
    await keepAnswer("/students/3/", FILE, now - KEPT_HOURS * HOUR - 1);
    await keepAnswer("/students/4/", FILE, now - KEPT_HOURS * HOUR + 60_000);

    expect(await keptAnswer("/students/3/", now)).toBeNull();
    expect(await keptAnswer("/students/4/", now)).not.toBeNull();
  });

  it("keeps nothing of what a clerk typed to search, not in an address either", async () => {
    // Review 2026-12-29, finding 10: the number is taken out of the answer, and stayed in
    // the address the answer was kept under.
    const sought = "/students/?q=P1234567&limit=50&offset=0";
    const server = fakeServer();
    server.on("GET", sought, () => json({ count: 1, results: [FILE] }));
    await keepAccount(AMNA, 10);

    await api(sought);
    await new Promise((settle) => setTimeout(settle, 50));

    const db = await openDB("metc-kept");
    const held = JSON.stringify([await db.getAllKeys("answers"), await db.getAll("answers")]);
    db.close();
    expect(held).not.toContain("P1234567");
  });

  it("does not leave on the device a copy too old to show", async () => {
    // Finding 10: after twelve hours the copy was hidden, and stayed in the device's store.
    await keepAccount(AMNA, 10);
    const now = Date.now();
    await keepAnswer("/students/3/", FILE, now - KEPT_HOURS * HOUR - 1);

    expect(await keptAnswer("/students/3/", now)).toBeNull();

    expect(await keptOnDevice()).toEqual([]);
  });

  it("clears away at the start of a session what an earlier version kept of a search", async () => {
    await keepAccount(AMNA, 10);
    const db = await openDB("metc-kept");
    const now = Date.now();
    await db.put("answers", {
      path: "/students/?q=P1234567&limit=50&offset=0",
      user: AMNA.id,
      readAt: now,
      body: { count: 0, results: [] },
    });
    await db.put("answers", { path: "/students/3/", user: AMNA.id, readAt: now, body: FILE });
    await db.put("answers", {
      path: "/students/4/",
      user: AMNA.id,
      readAt: now - KEPT_HOURS * HOUR - 1,
      body: FILE,
    });
    db.close();

    // The app opened again on the device, with or without a connection.
    forgetOwner();
    await keptAccount();

    expect(await keptOnDevice()).toEqual(["/students/3/"]);
  });

  it("keeps the list as it was read without a search, whatever was searched after", async () => {
    const list = "/students/?limit=50&offset=0";
    const sought = "/students/?q=%D8%B1%D9%81%D9%8A%D8%AF%D8%A9&limit=50&offset=0";
    const server = fakeServer();
    server.on("GET", list, () => json({ count: 2, results: [FILE, FILE] }));
    server.on("GET", sought, () => json({ count: 1, results: [FILE] }));
    await keepAccount(AMNA, 10);
    await api(list);
    await api(sought);
    await new Promise((settle) => setTimeout(settle, 50));

    // The line is cut: the list comes from the device, and the search from nowhere.
    server.on("GET", list, noAnswer);
    server.on("GET", sought, noAnswer);

    expect((await api<{ count: number }>(list)).count).toBe(2);
    await expect(api(sought)).rejects.toThrow();
    expect(await keptOnDevice()).toEqual([list]);
  });

  it.each(["/students/?q=x", "/permits/?search=x&limit=50", "/students/?limit=50&q="])(
    "never keeps an address that carries what was typed: %s",
    (path) => {
      expect(isKept(path)).toBe(false);
    },
  );

  it("clears the old copies away as it keeps new ones", async () => {
    await keepAccount(AMNA, 10);
    const now = Date.now();
    for (let n = 1; n <= 24; n += 1) {
      await keepAnswer(`/students/${n}/`, FILE, now - KEPT_HOURS * HOUR - 1);
    }
    expect(await keptOnDevice()).toHaveLength(24);

    await keepAnswer("/students/25/", FILE, now);

    expect(await keptOnDevice()).toEqual(["/students/25/"]);
  });

  it("leaves nothing on the device at sign-out, not even the account", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");

    await dropKept();

    expect(await keptOnDevice()).toEqual([]);
    expect(await keptAccount()).toBeNull();
    markOutOfReach();
    await expect(api("/students/3/")).rejects.toMatchObject({ status: 0 });
  });

  it("gives the account back to a page opened again, with its copies", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");
    forgetOwner();
    markOutOfReach();
    await expect(api("/students/3/")).rejects.toMatchObject({ status: 0 });

    expect(await keptAccount()).toEqual({ user: AMNA, idleLockMinutes: 10 });

    expect(await api<typeof FILE>("/students/3/")).toMatchObject({ name_ar: "رفيدة عمر صالح" });
  });

  it("reads from the server again once it answers, and forgets what it showed from the device", async () => {
    const server = fakeServer();
    server.on("GET", "/students/3/", () => json(FILE));
    await keepAccount(AMNA, 10);
    await api("/students/3/");
    server.on("GET", "/health/", noAnswer);
    markOutOfReach();
    await api("/students/3/");
    expect(oldestShown()).not.toBeNull();

    server.on("GET", "/health/", () => json({ status: "ok", database: "ok" }));
    server.on("GET", "/students/3/", () => json({ ...FILE, phone: "0999999999" }));
    await ask();

    expect(oldestShown()).toBeNull();
    expect(await api<typeof FILE>("/students/3/")).toMatchObject({ phone: "0999999999" });
    expect(server.callsTo("GET", "/students/3/")).toHaveLength(2);
  });
});
