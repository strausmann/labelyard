// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { afterEach, describe, expect, it, vi } from "vitest";
import { randomHex, randomUuid } from "./randomId";

afterEach(() => vi.unstubAllGlobals());

describe("randomId", () => {
  it("randomHex is twice as long as its bytes and differs per call", () => {
    expect(randomHex(24)).toMatch(/^[0-9a-f]{48}$/);
    expect(randomHex(24)).not.toBe(randomHex(24));
  });

  it("randomUuid builds a v4 UUID when randomUUID is missing (plain HTTP)", () => {
    vi.stubGlobal("crypto", { getRandomValues: globalThis.crypto.getRandomValues.bind(globalThis.crypto) });
    const a = randomUuid();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(randomUuid()).not.toBe(a);
  });
});
