// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { shownId } from "./shownId";

const UUID = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";

describe("shownId", () => {
  it("keeps a Kept database id from a person: a place's and a thing's without a short code", () => {
    expect(shownId("kept", `place:${UUID}`)).toBeNull();
    expect(shownId("kept", UUID.toUpperCase())).toBeNull();
  });

  it("shows every other id as it is", () => {
    expect(shownId("kept", "7KQ4MZ")).toBe("7KQ4MZ");
    expect(shownId("snipeit", "AT-0188")).toBe("AT-0188");
    // Another app may tag its items any way it likes, a uuid included.
    expect(shownId("snipeit", UUID)).toBe(UUID);
  });
});
