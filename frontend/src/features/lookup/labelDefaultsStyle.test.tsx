// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { labelDefaultsOf, type LookupResult } from "./api";

const item = (over: Record<string, unknown> = {}): LookupResult =>
  ({
    app: "kept",
    id: "7KQ4MZ",
    name: "Box",
    url: null,
    extra: { label_defaults: { style: "tower", orientation: "auto", classic_content_type: "qr_three_lines", classic_layout_preset: "compact", copies: 2, kind: "container", has_facts: true, sources: [], ...over } },
  }) as unknown as LookupResult;

describe("labelDefaultsOf reads the style and the direction", () => {
  it("accepts every style the hub names and returns it", () => {
    for (const style of ["kept", "name_first", "headline", "kind_bar", "tower", "classic"]) expect(labelDefaultsOf(item({ style }))?.style).toBe(style);
  });

  it("rejects a style this build does not know, as the whole set", () => {
    expect(labelDefaultsOf(item({ style: "fancy" }))).toBeNull();
    expect(labelDefaultsOf(item({ style: undefined }))).toBeNull();
  });

  it("`auto` is no direction; across and along are kept; anything else is refused", () => {
    expect(labelDefaultsOf(item({ orientation: "auto" }))?.orientation).toBeNull();
    expect(labelDefaultsOf(item({ orientation: "along" }))?.orientation).toBe("along");
    expect(labelDefaultsOf(item({ orientation: "sideways" }))).toBeNull();
  });
});
