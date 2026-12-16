// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { baseUrlOf } from "./baseUrl";

describe("baseUrlOf", () => {
  it.each([
    ["snipeit", "https://assets.example.invalid/hardware/7", "https://assets.example.invalid"],
    ["snipeit", "https://assets.example.invalid/locations/17", "https://assets.example.invalid"],
    ["snipeit", "https://example.invalid/snipe/hardware/7", "https://example.invalid/snipe"],
    ["grocy", "http://192.0.2.5:9283/product/118", "http://192.0.2.5:9283"],
    ["spoolman", "https://spools.example.invalid/spool/show/5", "https://spools.example.invalid"],
    ["kept", "https://kept.example.invalid/l/7KQ4MZ", "https://kept.example.invalid"],
    ["kept", "https://example.invalid/kept/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10", "https://example.invalid/kept"],
    ["kept", "https://kept.example.invalid/p/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31", "https://kept.example.invalid"],
  ] as const)("%s %s", (app, link, want) => {
    expect(baseUrlOf(app, link)).toBe(want);
  });

  it.each([
    ["snipeit", "https://assets.example.invalid/snipeit/42"],
    ["grocy", "https://assets.example.invalid/hardware/7"],
    ["spoolman", "not a url"],
    ["kept", "https://kept.example.invalid/hardware/7"],
  ] as const)("%s %s has no known base", (app, link) => {
    expect(baseUrlOf(app, link)).toBeNull();
  });
});

describe("baseUrlOf scheme check", () => {
  it.each(["javascript:alert(1)//hardware/7", "data:text/html,x/hardware/7", "ftp://example.invalid/hardware/7"])("baseUrlOf refuses javascript and data URLs: %s", (link) => {
    expect(baseUrlOf("snipeit", link)).toBeNull();
  });
});
