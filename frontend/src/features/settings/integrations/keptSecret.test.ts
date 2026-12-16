// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { afterEach, describe, expect, it, vi } from "vitest";
import { generateWebhookSecret } from "./keptSecret";

afterEach(() => vi.restoreAllMocks());

describe("the Kept webhook secret generator (1.9.0 P5a, #489)", () => {
  it("generateWebhookSecret returns 64 hex characters and never repeats", () => {
    const seen = new Set<string>();
    for (let i = 0; i < 50; i++) {
      const secret = generateWebhookSecret();
      expect(secret).toMatch(/^[0-9a-f]{64}$/);
      seen.add(secret);
    }
    expect(seen.size).toBe(50);
  });

  it("generateWebhookSecret uses getRandomValues and not Math.random", () => {
    const random = vi.spyOn(Math, "random");
    const fill = vi.spyOn(crypto, "getRandomValues");
    const secret = generateWebhookSecret();
    expect(fill).toHaveBeenCalledTimes(1);
    expect(fill.mock.calls[0]![0]).toHaveLength(32);
    expect(random).not.toHaveBeenCalled();
    // The output is exactly what getRandomValues produced.
    const bytes = fill.mock.calls[0]![0] as Uint8Array;
    expect(secret).toBe(Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(""));
  });
});
