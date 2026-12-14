// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { SHEET_TYPE } from "../test-api";
import { KEEP_LAYOUT, decisionOfDraft, defaultIssue, draftOfDefault, grocyConfigBlock, isLoopbackUrl, labelPrinterOptions, sameDraft } from "./grocyLabel";
import type { Decision } from "./rules/api";

describe("grocyConfigBlock", () => {
  it("gives the four lines of Grocy's config.php for the public URL, without its closing slash", () => {
    expect(grocyConfigBlock("https://hub.example.invalid/")).toBe(
      [
        "Setting('FEATURE_FLAG_LABEL_PRINTER', true);",
        "Setting('LABEL_PRINTER_WEBHOOK', 'https://hub.example.invalid/api/v1/webhook/grocy/label?token=<print-key>');",
        "Setting('LABEL_PRINTER_RUN_SERVER', true);",
        "Setting('LABEL_PRINTER_HOOK_JSON', true);",
      ].join("\n"),
    );
  });

  it("keeps a placeholder when no public URL is set", () => {
    expect(grocyConfigBlock("")).toContain("'<public-url>/api/v1/webhook/grocy/label?token=<print-key>'");
    expect(grocyConfigBlock("   ")).toContain("'<public-url>/api/v1/webhook/grocy/label?token=<print-key>'");
  });

  it("points at the label route with the key as a placeholder", () => {
    expect(grocyConfigBlock("https://hub.example.invalid")).toContain("/api/v1/webhook/grocy/label?token=<print-key>");
  });
});

describe("isLoopbackUrl (newcomer walkthrough: a localhost address Grocy cannot reach)", () => {
  it.each(["http://localhost:8000", "http://LOCALHOST/", "http://127.0.0.1:8000", "http://127.1.2.3", "http://[::1]:8000", "http://hub.localhost:8000"])("%s is on the hub's own machine", (url) => {
    expect(isLoopbackUrl(url)).toBe(true);
  });

  it.each(["https://hub.example.invalid", "http://192.0.2.10:8000", "http://localhost.example.invalid", "", "not a url"])("%s is not", (url) => {
    expect(isLoopbackUrl(url)).toBe(false);
  });
});

describe("labelPrinterOptions", () => {
  const printers = [
    { slug: "desk", name: "Desk", backend: "ptouch", enabled: true },
    { slug: "office", name: "Office laser", backend: "ipp", enabled: true },
    { slug: "spare", name: "Spare", backend: "ptouch", enabled: false },
  ];

  const groups = { tape: "Tape printers", page: "Page printers" };

  it("offers the empty choice, then the enabled tape and page printers in their groups", () => {
    expect(labelPrinterOptions(printers, "", "First enabled tape printer", (slug) => slug, groups)).toEqual([
      { id: "", label: "First enabled tape printer" },
      { id: "desk", label: "Desk", section: "Tape printers" },
      { id: "office", label: "Office laser", section: "Page printers" },
    ]);
  });

  it("shows a saved printer by its slug, not as unavailable, while the printers are not known", () => {
    expect(labelPrinterOptions(null, "desk", "Same as default", (slug) => `${slug} (not available)`, groups)).toEqual([
      { id: "", label: "Same as default" },
      { id: "desk", label: "desk" },
    ]);
    expect(labelPrinterOptions(null, "", "Same as default", (slug) => slug, groups)).toEqual([{ id: "", label: "Same as default" }]);
  });

  it("keeps a saved printer that cannot take labels now, marked as such", () => {
    expect(labelPrinterOptions(printers, "spare", "Same as default", (slug) => `${slug} (not available)`, groups)).toEqual([
      { id: "", label: "Same as default" },
      { id: "desk", label: "Desk", section: "Tape printers" },
      { id: "office", label: "Office laser", section: "Page printers" },
      { id: "spare", label: "spare (not available)" },
    ]);
  });
});

describe("the default decision", () => {
  const printers = [
    { slug: "desk", name: "Desk", backend: "ptouch", enabled: true },
    { slug: "office", name: "Office laser", backend: "ipp", enabled: true },
  ];
  const archived = { ...SHEET_TYPE, key: "OLD", archived_at: "2026-11-02T08:00:00Z" };
  const types = [SHEET_TYPE, archived];
  const stored: Decision = { target: "inbox", printer: null, sheet_type: null, layout: { kind: "content_type", content_type: "qr_two_lines" }, cut: "half", copies: 1 };

  it("reads a stored decision into the form and writes it back, keeping what the form does not show", () => {
    const draft = draftOfDefault(stored);
    expect(draft).toEqual({ target: "inbox", printer: "", sheetType: "", layout: "qr_two_lines", copies: 1 });
    expect(decisionOfDraft(draft, stored, printers)).toEqual(stored);
  });

  it("keeps a stored layout of another kind until the form picks one", () => {
    const other = { ...stored, layout: { kind: "template", name: "tray" } } as unknown as Decision;
    const draft = draftOfDefault(other);
    expect(draft.layout).toBe(KEEP_LAYOUT);
    // Saving without touching the layout writes the stored one back.
    expect(decisionOfDraft({ ...draft, copies: 3 }, other, printers)).toMatchObject({ layout: { kind: "template", name: "tray" }, copies: 3 });
    // Picking a content type replaces it.
    expect(decisionOfDraft({ ...draft, layout: "qr_only" }, other, printers).layout).toEqual({ kind: "content_type", content_type: "qr_only" });
    // Choosing the hub's own choice from a stored layout of another kind clears it (it never stays).
    expect(decisionOfDraft({ ...draft, layout: "" }, other, printers).layout).toBeNull();
    // Choosing the hub's own choice from a stored content type clears it.
    expect(decisionOfDraft({ ...draftOfDefault(stored), layout: "" }, stored, printers).layout).toBeNull();
  });

  it("an inbox default names no printer and no sheet type, whatever the form still holds", () => {
    const draft = { ...draftOfDefault(stored), printer: "office", sheetType: SHEET_TYPE.key };
    expect(decisionOfDraft(draft, stored, printers)).toMatchObject({ target: "inbox", printer: null, sheet_type: null });
  });

  it("print now on a page printer carries the sheet type, on a tape printer it does not", () => {
    const page = { target: "print_now", printer: "office", sheetType: SHEET_TYPE.key, layout: "", copies: 2 } as const;
    expect(decisionOfDraft(page, stored, printers)).toMatchObject({ target: "print_now", printer: "office", sheet_type: SHEET_TYPE.key, layout: null, copies: 2 });
    expect(decisionOfDraft({ ...page, printer: "desk" }, stored, printers)).toMatchObject({ printer: "desk", sheet_type: null });
    expect(decisionOfDraft({ ...page, printer: "" }, stored, printers)).toMatchObject({ printer: null, sheet_type: null });
  });

  it("needs a sheet type for a page printer and flags an archived or unknown one", () => {
    const page = { target: "print_now", printer: "office", sheetType: "", layout: "", copies: 1 } as const;
    expect(defaultIssue(page, printers, types)).toBe("sheet_type_required");
    expect(defaultIssue({ ...page, sheetType: "OLD" }, printers, types)).toBe("sheet_type_unavailable");
    expect(defaultIssue({ ...page, sheetType: "GONE" }, printers, types)).toBe("sheet_type_unavailable");
    expect(defaultIssue({ ...page, sheetType: SHEET_TYPE.key }, printers, types)).toBeUndefined();
  });

  it("has nothing to say about a tape printer, the inbox, or sheet types that are not known yet", () => {
    expect(defaultIssue({ target: "print_now", printer: "desk", sheetType: "", layout: "", copies: 1 }, printers, types)).toBeUndefined();
    expect(defaultIssue({ target: "inbox", printer: "office", sheetType: "", layout: "", copies: 1 }, printers, types)).toBeUndefined();
    expect(defaultIssue({ target: "print_now", printer: "office", sheetType: "OLD", layout: "", copies: 1 }, printers, null)).toBeUndefined();
  });

  it("compares drafts field by field", () => {
    const draft = draftOfDefault(stored);
    expect(sameDraft(draft, { ...draft })).toBe(true);
    expect(sameDraft(draft, { ...draft, copies: 2 })).toBe(false);
  });
});
