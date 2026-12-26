// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { lookupIdFromQrPath, parseLabelUrl, resolveInput } from "./labelUrl";

describe("parseLabelUrl", () => {
  it.each([
    ["https://hub.example.invalid/asset/42", { app: "snipeit", id: "42" }],
    ["https://hub.example.invalid/loc/17", { app: "snipeit", id: "loc:17" }],
    ["https://hub.example.invalid/spool/5", { app: "spoolman", id: "5" }],
    ["https://hub.example.invalid/product/9", { app: "grocy", id: "9" }],
    ["http://192.0.2.7:8000/asset/HH-0042/", { app: "snipeit", id: "HH-0042" }],
    ["https://hub.example.invalid/hub/asset/42?x=1#top", { app: "snipeit", id: "42" }],
    ["/asset/42", { app: "snipeit", id: "42" }],
    ["  https://hub.example.invalid/asset/A%2F1  ", { app: "snipeit", id: "A/1" }],
    // Kept's own links open the Kept item from any host (the hub has no landing route for them).
    ["https://kept.example.invalid/l/7KQ-4MZ", { app: "kept", id: "7KQ-4MZ" }],
    ["http://192.0.2.9:3000/sub/l/7kq4mz/", { app: "kept", id: "7kq4mz" }],
    ["https://kept.example.invalid/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10", { app: "kept", id: "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10" }],
    ["/p/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31", { app: "kept", id: "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31" }],
  ])("%s", (raw, want) => {
    expect(parseLabelUrl(raw)).toEqual(want);
  });

  it.each(["", "42", "HH-0042", "loc:17", "asset/42", "https://hub.example.invalid/", "https://hub.example.invalid/asset/", "https://hub.example.invalid/assets/42", "https://hub.example.invalid/asset/42/extra", "javascript:alert(1)//asset/1", "ftp://hub.example.invalid/asset/42", "https://hub.example.invalid/asset/%E0%A4%A", "https://kept.example.invalid/l/", "https://kept.example.invalid/l/a/b", "https://kept.example.invalid/x/7KQ4MZ", "7KQ-4MZ", "https://www.instagram.example.invalid/p/AbC123/", "https://kept.example.invalid/l/7KQ4MU", "https://kept.example.invalid/l/7KQ4M", "https://kept.example.invalid/t/42", "https://kept.example.invalid/t/not-a-uuid", "https://kept.example.invalid/p/7KQ4MZ"])(
    "%j is not a label link",
    (raw) => {
      expect(parseLabelUrl(raw)).toBeNull();
    },
  );
});

describe("resolveInput", () => {
  it("a plain value stays in the app of the page", () => {
    expect(resolveInput("grocy", "  4001234567890 ")).toEqual({ app: "grocy", id: "4001234567890" });
  });
  it("a label link goes to the app printed on it, whatever page it was pasted on", () => {
    expect(resolveInput("grocy", "https://hub.example.invalid/spool/5")).toEqual({ app: "spoolman", id: "5" });
  });
  it("loc: is lower-cased so the server sees one spelling", () => {
    expect(resolveInput("snipeit", "LOC:17")).toEqual({ app: "snipeit", id: "loc:17" });
    expect(resolveInput("snipeit", "ID:42")).toEqual({ app: "snipeit", id: "id:42" });
  });
  it("a pasted Kept label link opens the Kept item, whatever page it was pasted on", () => {
    expect(resolveInput("snipeit", "https://kept.example.invalid/l/7KQ-4MZ")).toEqual({ app: "kept", id: "7KQ-4MZ" });
  });
  it("a bare short ID stays in the app of the page", () => {
    expect(resolveInput("kept", "7KQ-4MZ")).toEqual({ app: "kept", id: "7KQ-4MZ" });
  });
  it("a number typed as a label or a list writes it (#12) is that number, in every app", () => {
    for (const app of ["spoolman", "grocy", "snipeit", "kept"] as const) expect(resolveInput(app, " #12 ")).toEqual({ app, id: "12" });
  });
  it("the # a list writes before an id that is no number goes too: no app's id has one", () => {
    expect(resolveInput("kept", "#7KQ4MZ")).toEqual({ app: "kept", id: "7KQ4MZ" });
    expect(resolveInput("snipeit", " #AT-0188 ")).toEqual({ app: "snipeit", id: "AT-0188" });
    expect(resolveInput("snipeit", "#loc:12")).toEqual({ app: "snipeit", id: "loc:12" });
    // One #, and only before something: the rest stays as typed.
    for (const typed of ["AB#12", "##12", "# 12", "#"]) expect(resolveInput("grocy", typed)).toEqual({ app: "grocy", id: typed });
  });
  it("nothing to look up for blank input", () => {
    expect(resolveInput("snipeit", "   ")).toBeNull();
  });
});

describe("lookupIdFromQrPath", () => {
  it("only the /loc path carries the loc: prefix", () => {
    expect(lookupIdFromQrPath("loc", "5")).toBe("loc:5");
    expect(lookupIdFromQrPath("asset", "5")).toBe("5");
    expect(lookupIdFromQrPath("spool", "5")).toBe("5");
    expect(lookupIdFromQrPath("product", "5")).toBe("5");
  });
  it("a Kept place keeps its kind, a thing id and a code are taken as they are", () => {
    expect(lookupIdFromQrPath("p", "abc")).toBe("place:abc");
    expect(lookupIdFromQrPath("t", "abc")).toBe("abc");
    expect(lookupIdFromQrPath("l", "7KQ4MZ")).toBe("7KQ4MZ");
  });
});
