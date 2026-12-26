// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { initI18n } from "../../i18n";
import { free, preview } from "./testkit";
import { freeSegments, freeWords, joinSegments, labelHead, labelText, MAX_GROUPS, numberSegments, padded, previewWords } from "./text";

const written = (over: Parameters<typeof preview>[0] = {}) => joinSegments(numberSegments(preview(over), previewWords()));

describe("the text of a label", () => {
  it("is the prefix, a marker between hyphens, and the number padded to the series' width", () => {
    expect(labelHead("ASN", "")).toBe("ASN");
    expect(labelHead("ASN", "GEM")).toBe("ASN-GEM-");
    expect(labelText("ASN-GEM-", 5, 20107)).toBe("ASN-GEM-20107");
    expect(padded(7, 3)).toBe("007");
  });

  it("does not cut a number wider than its padding", () => {
    expect(padded(4294967295, 5)).toBe("4294967295");
    expect(labelText("ASN", 10, 4294967295)).toBe("ASN4294967295");
  });
});

describe("the preview names the numbers and where the job ends", () => {
  it("English: ASN00107, 00112, 00118–00121, then from 00461", async () => {
    await initI18n("en");
    expect(written()).toBe("ASN00107, 00112, 00118–00121, then from 00461");
  });

  it("German: ASN00107, 00112, 00118–00121, dann ab 00461", async () => {
    await initI18n("de");
    expect(written()).toBe("ASN00107, 00112, 00118–00121, dann ab 00461");
  });

  it("a run of three or more neighbours is a range, two are two numbers, one is one number", async () => {
    await initI18n("en");
    expect(written({ free: free([[5, 5], [9, 10], [20, 22]], 100) })).toBe("ASN00005, 00009, 00010, 00020–00022, then from 00100");
  });

  it("a list that only continues is one range, and one label is one number", async () => {
    await initI18n("en");
    expect(written({ free: free([], 461), count: 50, ends_at: 510 })).toBe("ASN00461–00510");
    expect(written({ free: free([], 461), count: 1, ends_at: 461 })).toBe("ASN00461");
  });

  it("carries the marker, the width and a ten-digit number of the series", async () => {
    await initI18n("en");
    expect(written({ head: "ASN-GEM-", padding: 10, free: free([[4294967290, 4294967292]], null), count: 3, ends_at: 4294967292 })).toBe("ASN-GEM-4294967290–4294967292");
  });

  it("a very long list is cut and says how many groups are left out", async () => {
    await initI18n("en");
    const many = Array.from({ length: MAX_GROUPS + 5 }, (_, i): [number, number] => [i * 3 + 1, i * 3 + 1]);
    const text = written({ free: free(many, null), count: many.length });
    expect(text).toContain("… and 5 more groups");
    expect(text.split(",").length).toBe(MAX_GROUPS + 1 + 0);
  });

  it("the free numbers are bare, with the open end said in the language of the page", async () => {
    await initI18n("en");
    expect(joinSegments(freeSegments(free([[107, 107], [112, 112], [118, 121]], 461), 5, freeWords()))).toBe("00107, 00112, 00118–00121, and everything from 00461");
    expect(joinSegments(freeSegments(free([], 461), 5, freeWords()))).toBe("everything from 00461");
    await initI18n("de");
    expect(joinSegments(freeSegments(free([[107, 107]], 461), 5, freeWords()))).toBe("00107 und alles ab 00461");
    expect(joinSegments(freeSegments(free([], 461), 5, freeWords()))).toBe("alles ab 00461");
  });
});
