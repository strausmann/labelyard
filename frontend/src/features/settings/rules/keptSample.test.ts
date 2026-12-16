// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { formOfSample, payloadOfForm } from "./keptSample";
import { KEPT_SAMPLES } from "./testkit";

describe("the Kept sample form", () => {
  it("every sample goes through the form and back unchanged", () => {
    for (const sample of KEPT_SAMPLES) expect(payloadOfForm(sample.payload, formOfSample(sample.payload))).toEqual(sample.payload);
  });

  it("reads what a delivery of an unexpected shape holds and never throws", () => {
    const form = formOfSample({ kind: 7, details: "x", location: null, params: { a: 1, b: "c" }, copies: 99, name: 5 });
    expect(form.values).toEqual({ kind: "", type: "", place_kind: "", location: "", tags: "", params: "b=c" });
    expect(form.copies).toBe(10);
    expect(form.name).toBe("");
    expect(formOfSample({ copies: 0 }).copies).toBe(1);
    expect(formOfSample({ copies: 1.5 }).copies).toBe(1);
  });

  it("builds tags and parameters from the text, leaving out what is empty or has no name", () => {
    const base = KEPT_SAMPLES[0]!.payload;
    const form = { ...formOfSample(base), values: { ...formOfSample(base).values, tags: " a , ,b ", params: "x=1; =2; broken; y = two=2 ", location: "" } };
    const payload = payloadOfForm(base, form) as { details: { tags: string[] }; params: Record<string, string>; location?: unknown };
    expect(payload.details.tags).toEqual(["a", "b"]);
    expect(payload.params).toEqual({ x: "1", y: "two=2" });
    // An emptied location leaves the whole object out when nothing else is in it … here its id stays.
    expect(payload.location).toEqual({ id: "0190f3a2-0000-7000-8000-000000000001" });
  });

  it("does not change the sample it was given", () => {
    const base = structuredClone(KEPT_SAMPLES[1]!.payload);
    payloadOfForm(base, { values: { kind: "place" }, copies: 5, name: "" });
    expect(base).toEqual(KEPT_SAMPLES[1]!.payload);
  });
});
