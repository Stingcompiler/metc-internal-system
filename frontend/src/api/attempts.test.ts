import { describe, expect, it, vi } from "vitest";

import { dropAllPending, dropPending, keepPending, readPending } from "./attempts";

const BODY = { permit_id: 21, attempt_key: "k-1" };

describe("pending commands on this device", () => {
  it("keeps a command for the account that sent it, and no other", async () => {
    await keepPending("collect:21", 1, BODY);

    expect((await readPending("collect:21", 1))?.body).toEqual(BODY);
    expect(await readPending("collect:21", 2)).toBeNull();
    expect(await readPending("collect:22", 1)).toBeNull();
  });

  it("remembers when it was first sent when the same command is checked again", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-12-06T08:00:00Z"));
      await keepPending("collect:21", 1, BODY);
      vi.setSystemTime(new Date("2026-12-06T09:30:00Z"));
      await keepPending("collect:21", 1, BODY);
      expect((await readPending("collect:21", 1))?.sentAt).toBe("2026-12-06T08:00:00.000Z");

      // Another command for the same permit is a new attempt.
      await keepPending("collect:21", 1, { ...BODY, attempt_key: "k-2" });
      expect((await readPending("collect:21", 1))?.sentAt).toBe("2026-12-06T09:30:00.000Z");
    } finally {
      vi.useRealTimers();
    }
  });

  it("drops one command once answered, and all of them on sign-out", async () => {
    await keepPending("collect:21", 1, BODY);
    await keepPending("collect:22", 1, BODY);

    await dropPending("collect:21");
    expect(await readPending("collect:21", 1)).toBeNull();
    expect(await readPending("collect:22", 1)).not.toBeNull();

    await dropAllPending();
    expect(await readPending("collect:22", 1)).toBeNull();
  });
});
