// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { formatRelative, type RelativeWords } from "./relativeTime";

// 2026-12-12 15:00 in Berlin (CET, UTC+1).
const NOW = new Date("2026-12-12T14:00:00Z");
const BERLIN = "Europe/Berlin";
const EN_WORDS: RelativeWords = {
  justNow: "Just now",
  minutesAgo: (n) => `${n} min ago`,
  hoursAgo: (n) => `${n} h ago`,
  yesterdayAt: (time) => `Yesterday ${time}`,
};
const DE_WORDS: RelativeWords = {
  justNow: "Gerade eben",
  minutesAgo: (n) => `vor ${n} Min.`,
  hoursAgo: (n) => `vor ${n} Std.`,
  yesterdayAt: (time) => `Gestern ${time}`,
};
const wordsOf = (locale: string) => (locale === "de" ? DE_WORDS : EN_WORDS);
const at = (iso: string, locale = "en", zone = BERLIN, now = NOW) => formatRelative(iso, now, locale, zone, wordsOf(locale)).text;

describe("formatRelative", () => {
  it("says just now under a minute, and starts counting minutes at 60 s", () => {
    expect(at("2026-12-12T13:59:30Z")).toBe("Just now");
    expect(at("2026-12-12T13:59:30Z", "de")).toBe("Gerade eben");
    expect(at("2026-12-12T13:59:01Z")).toBe("Just now");
    expect(at("2026-12-12T13:59:00Z")).toBe("1 min ago");
  });

  it("treats a time slightly in the future (clock skew) as just now", () => {
    expect(at("2026-12-12T14:00:20Z")).toBe("Just now");
  });

  it("counts minutes under an hour", () => {
    expect(at("2026-12-12T13:55:00Z")).toBe("5 min ago");
    expect(at("2026-12-12T13:55:00Z", "de")).toBe("vor 5 Min.");
  });

  it("counts hours for the rest of today", () => {
    expect(at("2026-12-12T12:00:00Z")).toBe("2 h ago");
    expect(at("2026-12-12T12:00:00Z", "de")).toBe("vor 2 Std.");
  });

  it("names yesterday with the time", () => {
    expect(at("2026-12-11T13:02:00Z")).toBe("Yesterday 14:02");
    expect(at("2026-12-11T13:02:00Z", "de")).toBe("Gestern 14:02");
  });

  it("shows day and month earlier this year", () => {
    expect(at("2026-11-28T08:15:00Z")).toBe("28 Nov, 09:15");
    expect(at("2026-11-28T08:15:00Z", "de")).toBe("28.11. 09:15");
  });

  it("adds the year when it is not this year", () => {
    expect(at("2025-12-30T15:20:00Z")).toBe("30 Dec 2025, 16:20");
    expect(at("2025-12-30T15:20:00Z", "de")).toBe("30.12.2025 16:20");
  });

  it("adds the year for an older date across New Year", () => {
    const text = at("2025-12-30T22:30:00Z", "en", BERLIN, new Date("2026-01-01T07:00:00Z"));
    expect(text).toContain("2025");
    expect(text).toBe("30 Dec 2025, 23:30");
  });

  it("keeps yesterday relative across New Year, without the year", () => {
    const now = new Date("2026-01-01T07:00:00Z"); // 08:00 in Berlin
    expect(at("2025-12-31T22:30:00Z", "en", BERLIN, now)).toBe("Yesterday 23:30");
    expect(at("2025-12-31T22:30:00Z", "de", BERLIN, now)).toBe("Gestern 23:30");
  });

  it("keeps a time at local midnight today in the today bucket", () => {
    expect(at("2026-12-11T23:00:00Z")).toBe("15 h ago");
  });

  it("puts the minute before local midnight into yesterday", () => {
    expect(at("2026-12-11T22:59:00Z")).toBe("Yesterday 23:59");
  });

  it("prefers minutes over yesterday when less than an hour has passed across midnight", () => {
    // Now 00:20 Berlin; the job ran at 23:50 the day before.
    expect(at("2026-12-11T22:50:00Z", "en", BERLIN, new Date("2026-12-11T23:20:00Z"))).toBe("30 min ago");
  });

  it("reads the day in the given time zone", () => {
    const iso = "2026-12-12T03:00:00Z"; // 04:00 in Berlin, 22:00 the day before in New York
    expect(at(iso, "en", BERLIN)).toBe("11 h ago");
    expect(at(iso, "en", "America/New_York")).toBe("Yesterday 22:00");
  });

  it("falls back to the browser time zone when the given one is unknown", () => {
    expect(formatRelative("2026-12-12T13:55:00Z", NOW, "en", "Not/AZone", EN_WORDS).text).toBe("5 min ago");
  });

  it("lays a date out in English order for a language it knows no layout for", () => {
    expect(at("2026-11-28T08:15:00Z", "fr")).toBe("28 Nov, 09:15");
  });

  it("returns the full local date and time for the tooltip", () => {
    const en = formatRelative("2026-12-11T13:02:00Z", NOW, "en", BERLIN, wordsOf("en")).full;
    expect(en).toContain("2026");
    expect(en).toContain("14:02");
    expect(en).toMatch(/Dec/);
    const de = formatRelative("2026-12-11T13:02:00Z", NOW, "de", BERLIN, wordsOf("de")).full;
    expect(de).toContain("14:02");
    expect(de).toMatch(/Dez/);
  });

  it("returns empty text for an invalid time", () => {
    expect(formatRelative("not a date", NOW, "en", BERLIN, wordsOf("en"))).toEqual({ text: "", full: "" });
    expect(formatRelative("", NOW, "en", BERLIN, wordsOf("en"))).toEqual({ text: "", full: "" });
  });
});
