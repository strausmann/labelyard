// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { looksLikeId } from "./idShape";

describe("looksLikeId", () => {
  it("knows an id with the # a list writes before it, so Enter opens the item instead of searching", () => {
    for (const typed of ["#12", "#AT-0188", "#7KQ-4MZ", "#loc:12", "id:42", "ID:42"]) expect(looksLikeId(typed), typed).toBe(true);
  });

  it("a name stays a name, with or without #", () => {
    for (const typed of ["Dell", "#Dell", "#", "##12", "id:Dell"]) expect(looksLikeId(typed), typed).toBe(false);
  });
});
