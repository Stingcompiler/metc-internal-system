import { afterEach, describe, expect, it, vi } from "vitest";

import { dropAllDrafts, dropDraft, keepDraft, liveDrafts, readDraft } from "./drafts";

describe("drafts on this device", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("keeps a form for the account that typed it, and no other", async () => {
    await keepDraft("admission", 1, { name: "سارة" });

    expect((await readDraft("admission", 1))?.values).toEqual({ name: "سارة" });
    expect(await readDraft("admission", 2)).toBeNull();
    expect(await readDraft("other", 1)).toBeNull();
  });

  it("keeps its number and its day from when it was started, however often it is saved", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-06T08:00:00Z"));
    const first = await keepDraft("admission", 1, { name: "س" });
    vi.setSystemTime(new Date("2026-12-06T15:00:00Z"));
    const later = await keepDraft("admission", 1, { name: "سارة" });

    expect(first?.number).toMatch(/^\d{4}$/);
    expect(later).toMatchObject({
      number: first?.number,
      startedAt: "2026-12-06T08:00:00.000Z",
      savedAt: "2026-12-06T15:00:00.000Z",
      expiresAt: "2026-12-07T08:00:00.000Z",
    });
  });

  it("is gone once its day is over, and a new one starts in its place", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-06T08:00:00Z"));
    await keepDraft("admission", 1, { name: "سارة" });
    vi.setSystemTime(new Date("2026-12-07T08:00:01Z"));

    expect(await readDraft("admission", 1)).toBeNull();
    expect(await liveDrafts(1)).toEqual([]);
    const fresh = await keepDraft("admission", 1, { name: "هبة" });
    expect(fresh?.startedAt).toBe("2026-12-07T08:00:01.000Z");
  });

  it("tells what an account would lose, and drops one or all of them", async () => {
    await keepDraft("admission", 1, { name: "سارة" });
    await keepDraft("other", 2, { name: "هبة" });

    expect((await liveDrafts(1)).map((draft) => draft.scope)).toEqual(["admission"]);
    await dropDraft("admission");
    expect(await liveDrafts(1)).toEqual([]);
    await dropAllDrafts();
    expect(await readDraft("other", 2)).toBeNull();
  });
});
