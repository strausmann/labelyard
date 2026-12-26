// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { assetPlace, locationNumbers, pageWindow, splitByCode, splitLocationName } from "./locationFormat";

const fact = (key: string, value: string | null) => ({ key, label: key, value, kind: "text" as const, person: false });
const place = (name: string, facts: ReturnType<typeof fact>[] = []) => ({ id: "loc:7", name, kind: "location", image: false, facts });

describe("splitLocationName", () => {
  it("takes the code from the code fact and the rest as the title, whatever dash joins them", () => {
    for (const name of ["SH-A01-D03 - Desk drawer 3", "SH-A01-D03 — Desk drawer 3", "SH-A01-D03 – Desk drawer 3", "SH-A01-D03 Desk drawer 3"]) {
      expect(splitLocationName(place(name, [fact("code", "SH-A01-D03")]))).toEqual({ code: "SH-A01-D03", title: "Desk drawer 3" });
    }
  });

  it("a name that is only the code has no title", () => {
    expect(splitLocationName(place("SH-A01-D03", [fact("code", "SH-A01-D03")]))).toEqual({ code: "SH-A01-D03", title: null });
  });

  it("without a code fact, or when the name does not start with it, the whole name is the title", () => {
    expect(splitLocationName(place("Desk drawer 3"))).toEqual({ code: null, title: "Desk drawer 3" });
    expect(splitLocationName(place("Desk drawer 3", [fact("code", "SH-A01")]))).toEqual({ code: null, title: "Desk drawer 3" });
  });

  it("a code that only shares a prefix with the name is not cut out of a longer one", () => {
    expect(splitLocationName(place("SH-A010 Annex", [fact("code", "SH-A01")]))).toEqual({ code: null, title: "SH-A010 Annex" });
    expect(splitLocationName(place("SH-A01-D03 - Desk drawer 3", [fact("code", "SH-A01")]))).toEqual({ code: null, title: "SH-A01-D03 - Desk drawer 3" });
  });

  it("splitByCode reads the scanned code out of a candidate's name, in any case", () => {
    expect(splitByCode("sh-a01 - Shelf A01", "SH-A01")).toEqual({ code: "sh-a01", title: "Shelf A01" });
    expect(splitByCode("Shelf A01", "SH-A01")).toEqual({ code: null, title: "Shelf A01" });
    expect(splitByCode("Shelf A01", null)).toEqual({ code: null, title: "Shelf A01" });
  });
});

describe("locationNumbers", () => {
  it("reads the parent and the asset count from the facts, and drops what is missing or not a count", () => {
    expect(locationNumbers(place("x", [fact("parent", "Office"), fact("asset_count", "6")]))).toEqual({ parent: "Office", assets: 6 });
    expect(locationNumbers(place("x", [fact("asset_count", "many")]))).toEqual({ parent: null, assets: null });
    expect(locationNumbers(place("x"))).toEqual({ parent: null, assets: null });
  });
});

describe("assetPlace", () => {
  const here = place("SH-A01-D03 - Desk drawer 3", [fact("code", "SH-A01-D03")]);

  it("shows a place only for an asset that stands somewhere else than the location itself", () => {
    expect(assetPlace({ location: "SH-A01-D03-B" }, here)).toBe("SH-A01-D03-B");
    expect(assetPlace({ location: "SH-A01-D03" }, here)).toBeNull();
    expect(assetPlace({ location: "SH-A01-D03 - Desk drawer 3" }, here)).toBeNull();
    expect(assetPlace({ location: null }, here)).toBeNull();
    expect(assetPlace({}, here)).toBeNull();
  });
});

describe("pageWindow", () => {
  it("names the rows a page shows and how many pages there are", () => {
    expect(pageWindow(1, 50, 6)).toEqual({ from: 1, to: 6, pages: 1 });
    expect(pageWindow(1, 50, 120)).toEqual({ from: 1, to: 50, pages: 3 });
    expect(pageWindow(3, 50, 120)).toEqual({ from: 101, to: 120, pages: 3 });
    expect(pageWindow(1, 50, 0)).toEqual({ from: 0, to: 0, pages: 1 });
  });
});
