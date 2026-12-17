// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, it } from "vitest";
import { CLASSIC_CONTENT_TYPES, CLASSIC_PRESETS } from "./keptStyle";

// The types of these constants come from the generated schema (an exhaustive `Record`), so a value the hub adds fails the
// type check; this pins the order the non-admin fallback starts from (the first entry is the default of a new Classic choice).
it("the Classic fallback lists the hub's values, the first being the default", () => {
  expect(CLASSIC_CONTENT_TYPES).toEqual(["qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only"]);
  expect(CLASSIC_PRESETS).toEqual(["compact", "small_qr", "standard"]);
});
