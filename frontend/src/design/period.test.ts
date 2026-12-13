import { describe, expect, it } from "vitest";

import { daysIn, isDay, periodOf, stepped } from "./period";

describe("a report's period", () => {
  it("is the day itself, or the week, month or year that holds it", () => {
    // 2026-12-13 is a Sunday.
    expect(periodOf("day", "2026-12-13")).toEqual({ kind: "day", from: "2026-12-13", to: "2026-12-13" });
    expect(periodOf("month", "2026-12-13")).toMatchObject({ from: "2026-12-01", to: "2026-12-31" });
    expect(periodOf("month", "2028-02-10")).toMatchObject({ from: "2028-02-01", to: "2028-02-29" });
    expect(periodOf("year", "2026-12-13")).toMatchObject({ from: "2026-01-01", to: "2026-12-31" });
  });

  it("starts the week on Saturday and ends it on Friday", () => {
    const week = { from: "2026-12-12", to: "2026-12-18" };
    expect(periodOf("week", "2026-12-13")).toMatchObject(week);
    // The Saturday is the first day of its own week, the Friday the last of the same one.
    expect(periodOf("week", "2026-12-12")).toMatchObject(week);
    expect(periodOf("week", "2026-12-18")).toMatchObject(week);
    expect(periodOf("week", "2026-12-11")).toMatchObject({ from: "2026-12-05", to: "2026-12-11" });
    // A week across the turn of the year.
    expect(periodOf("week", "2027-01-01")).toMatchObject({ from: "2026-12-26", to: "2027-01-01" });
  });

  it("steps to the one before and the one after", () => {
    expect(stepped(periodOf("day", "2026-12-31"), 1)).toMatchObject({ from: "2027-01-01", to: "2027-01-01" });
    expect(stepped(periodOf("week", "2026-12-13"), -1)).toMatchObject({ from: "2026-12-05", to: "2026-12-11" });
    expect(stepped(periodOf("month", "2026-12-13"), 1)).toMatchObject({ from: "2027-01-01", to: "2027-01-31" });
    // From the 31st, the month before is not skipped.
    expect(stepped(periodOf("month", "2026-03-31"), -1)).toMatchObject({ from: "2026-02-01", to: "2026-02-28" });
    expect(stepped(periodOf("year", "2026-12-13"), -1)).toMatchObject({ from: "2025-01-01", to: "2025-12-31" });
    const custom = { kind: "custom" as const, from: "2026-12-01", to: "2026-12-10" };
    expect(stepped(custom, 1)).toBe(custom);
  });

  it("counts its days and knows a real day from other words", () => {
    expect(daysIn(periodOf("week", "2026-12-13"))).toBe(7);
    expect(daysIn(periodOf("year", "2028-05-01"))).toBe(366);
    expect(isDay("2026-12-13")).toBe(true);
    for (const words of [null, "", "2026-13-01", "2026-02-30", "13/12/2026"]) {
      expect(isDay(words)).toBe(false);
    }
  });
});
