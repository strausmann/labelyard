// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { NEW_SERIES, parseWhole, seriesBody, seriesChanged, seriesDraftOf, seriesPatch, shapeChanged, validateMarker } from "./seriesDraft";
import { seriesRow } from "./testkit";

describe("validateMarker", () => {
  it("seriesDraft: a marker with a digit is flagged", () => {
    expect(validateMarker("G3M")).toBe("digit");
    expect(validateMarker("3")).toBe("digit");
    expect(validateMarker("GEM9")).toBe("digit");
  });

  it("seriesDraft: letters-only markers pass", () => {
    expect(validateMarker("")).toBeNull();
    expect(validateMarker("GEM")).toBeNull();
    // The hub stores upper case and takes any case: the form does not refuse what the hub takes.
    expect(validateMarker("gem")).toBeNull();
    expect(validateMarker("Arc")).toBeNull();
  });

  it("a character that is no letter A to Z is flagged apart from a digit", () => {
    expect(validateMarker("GE-M")).toBe("not_letter");
    expect(validateMarker("G M")).toBe("not_letter");
    expect(validateMarker("ß")).toBe("not_letter");
    expect(validateMarker("É")).toBe("not_letter");
    // A digit wins over another character: it is the one Paperless would read into the number.
    expect(validateMarker("G-3")).toBe("digit");
  });

  it("does not judge the length: the hub's refusal names it", () => {
    expect(validateMarker("ABCDEFGHIJKL")).toBeNull();
  });
});

describe("the draft of a series", () => {
  it("starts empty with the padding of the mockup and is not changed", () => {
    expect(NEW_SERIES).toEqual({ name: "", marker: "", rangeFrom: "", rangeTo: "", padding: "5" });
    expect(seriesChanged(NEW_SERIES, NEW_SERIES)).toBe(false);
  });

  it("is taken from a row as text, and a change is seen", () => {
    const initial = seriesDraftOf(seriesRow({ name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999, padding: 5 }));
    expect(initial).toEqual({ name: "Shared", marker: "GEM", rangeFrom: "20000", rangeTo: "29999", padding: "5" });
    expect(seriesChanged(initial, initial)).toBe(false);
    expect(seriesChanged({ ...initial, rangeTo: "29998" }, initial)).toBe(true);
  });

  it("reads whole numbers only", () => {
    expect(parseWhole("20000")).toBe(20000);
    expect(parseWhole(" 5 ")).toBe(5);
    expect(parseWhole("")).toBeNull();
    expect(parseWhole("2.5")).toBeNull();
    expect(parseWhole("1,000")).toBeNull();
    expect(parseWhole("-3")).toBeNull();
    expect(parseWhole("abc")).toBeNull();
    // Beyond what a number can hold exactly it is no whole number to send.
    expect(parseWhole("99999999999999999999")).toBeNull();
  });

  it("builds the body of a new series, or nothing while a number is not a whole number", () => {
    expect(seriesBody({ name: " Archive ", marker: "arc", rangeFrom: "30000", rangeTo: "30099", padding: "5" })).toEqual({
      name: "Archive",
      marker: "arc",
      range_from: 30000,
      range_to: 30099,
      padding: 5,
    });
    expect(seriesBody({ ...NEW_SERIES, name: "A", rangeFrom: "1", rangeTo: "" })).toBeNull();
    expect(seriesBody({ ...NEW_SERIES, name: "  ", rangeFrom: "1", rangeTo: "9" })).toBeNull();
  });

  it("sends only what changed", () => {
    const initial = seriesDraftOf(seriesRow({ name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999, padding: 5 }));
    expect(seriesPatch({ ...initial, rangeTo: "30500" }, initial)).toEqual({ range_to: 30500 });
    expect(seriesPatch({ ...initial, name: "Gem", marker: "" }, initial)).toEqual({ name: "Gem", marker: "" });
    expect(seriesPatch(initial, initial)).toEqual({});
  });

  it("knows when the text of a label changes: marker or digits, not name or range", () => {
    const initial = seriesDraftOf(seriesRow({ marker: "GEM", padding: 5 }));
    expect(shapeChanged({ ...initial, marker: "ARC" }, initial)).toBe(true);
    expect(shapeChanged({ ...initial, marker: "gem" }, initial)).toBe(false);
    expect(shapeChanged({ ...initial, padding: "6" }, initial)).toBe(true);
    expect(shapeChanged({ ...initial, name: "Other", rangeTo: "1" }, initial)).toBe(false);
  });
});
