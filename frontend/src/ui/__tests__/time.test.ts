import { describe, expect, it } from "vitest";
import { formatBst, formatBstTime, formatDuration, formatRelative, formatUtc } from "../lib/time";

describe("BST formatting", () => {
  it("formats an offset-aware BST input", () => {
    expect(formatBst("2026-12-03T02:01:00+06:00")).toBe("03 Dec 02:01:00 BST");
  });

  it("formats the same instant given in UTC identically", () => {
    expect(formatBst("2026-12-02T20:01:00Z")).toBe("03 Dec 02:01:00 BST");
  });

  it("crosses the date line correctly", () => {
    expect(formatBst("2026-12-31T19:30:00Z")).toBe("01 Jan 01:30:00 BST");
  });

  it("prints time only and UTC", () => {
    expect(formatBstTime("2026-12-03T02:01:09+06:00")).toBe("02:01:09");
    expect(formatBstTime("2026-12-03T02:01:09+06:00", false)).toBe("02:01");
    expect(formatUtc("2026-12-03T02:01:00+06:00")).toBe("2026-12-02 20:01:00 UTC");
  });

  it("returns the raw value for an unparseable input instead of inventing a time", () => {
    expect(formatBst("not-a-time")).toBe("not-a-time");
  });
});

describe("relative time against the simulation clock", () => {
  const now = "2026-12-03T02:23:00+06:00";

  it("measures age from the given now, not the wall clock", () => {
    expect(formatRelative("2026-12-03T02:01:00+06:00", now)).toBe("22 min ago");
  });

  it("handles future times and sub-minute ages", () => {
    expect(formatRelative("2026-12-03T02:33:00+06:00", now)).toBe("in 10 min");
    expect(formatRelative("2026-12-03T02:22:15+06:00", now)).toBe("45 s ago");
    expect(formatRelative(now, now)).toBe("just now");
  });

  it("formats durations", () => {
    expect(formatDuration(3 * 3600_000 + 5 * 60_000)).toBe("3 h 5 min");
    expect(formatDuration(3 * 86400_000)).toBe("3 d");
  });
});
