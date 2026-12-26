// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { addressMoved, slugOf } from "./connectionDraft";

describe("the identifier of a new connection", () => {
  it("is made from the name: lower case, letters and digits, hyphens between", () => {
    expect(slugOf("Business Paperless", [])).toBe("business-paperless");
    expect(slugOf("  Family   archive 2 ", [])).toBe("family-archive-2");
    expect(slugOf("Büro & Söhne", [])).toBe("buro-sohne");
  });

  it("starts with a letter and holds at most 32 characters, never ending in a hyphen", () => {
    expect(slugOf("2024 invoices", [])).toBe("paperless-2024-invoices");
    const long = slugOf("A very long name for a connection that goes on and on and on", []);
    expect(long.length).toBeLessThanOrEqual(32);
    expect(long).toMatch(/^[a-z][a-z0-9-]*[a-z0-9]$/);
  });

  it("is never default, and never one a connection has", () => {
    expect(slugOf("Default", [])).toBe("default-2");
    expect(slugOf("Business", ["default", "business"])).toBe("business-2");
    expect(slugOf("Business", ["business", "business-2"])).toBe("business-3");
    expect(slugOf("A very long name for a connection that goes on and on", ["a-very-long-name-for-a-connection"])).toMatch(/^[a-z][a-z0-9-]{0,31}$/);
  });

  it("falls back to a plain word for a name without a letter or digit of ours", () => {
    expect(slugOf("日本語", [])).toBe("paperless");
    expect(slugOf("日本語", ["paperless"])).toBe("paperless-2");
  });
});

describe("a moved address", () => {
  it("is any change that is more than a space or a closing slash", () => {
    expect(addressMoved("https://p.example.invalid", "https://p.example.invalid")).toBe(false);
    expect(addressMoved("https://p.example.invalid/ ", "https://p.example.invalid")).toBe(false);
    expect(addressMoved("https://p.example.invalid//", "https://p.example.invalid")).toBe(false);
    expect(addressMoved("https://q.example.invalid", "https://p.example.invalid")).toBe(true);
    expect(addressMoved("http://p.example.invalid", "https://p.example.invalid")).toBe(true);
    expect(addressMoved("https://p.example.invalid:8000", "https://p.example.invalid")).toBe(true);
    expect(addressMoved("https://p.example.invalid/sub", "https://p.example.invalid")).toBe(true);
  });
});
