// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { clockOf, dateTimeOf, minutesLeft } from "./keptTime";

describe("the countdown of the previous secret", () => {
  const until = Date.UTC(2026, 11, 15, 15, 41, 0) / 1000;
  it("rounds up, so a secret that still works never reads 0 min", () => {
    expect(minutesLeft(until, until * 1000 - 29 * 60_000)).toBe(29);
    expect(minutesLeft(until, until * 1000 - 29 * 60_000 - 1)).toBe(30);
    expect(minutesLeft(until, until * 1000 - 1)).toBe(1);
  });
  it("is 0 at the end and after it", () => {
    expect(minutesLeft(until, until * 1000)).toBe(0);
    expect(minutesLeft(until, until * 1000 + 5_000)).toBe(0);
  });
  it("names the clock time in the hub's zone and the active language", () => {
    expect(clockOf(until, "en", "Europe/Berlin")).toBe("16:41");
    expect(clockOf(until, "de", "UTC")).toBe("15:41");
    // An unknown zone name falls back to the browser's own instead of throwing.
    expect(clockOf(until, "en", "Nowhere/Land")).toMatch(/^\d\d:\d\d$/);
  });
  it("names the day and the time of a change in both languages", () => {
    expect(dateTimeOf(until, "en", "Europe/Berlin")).toMatch(/^Tue,? 15 Dec 2026,? 16:41$/);
    expect(dateTimeOf(until, "de", "UTC")).toMatch(/^Di\.?,? 15\. Dez\.? 2026,? 15:41$/);
  });
});
