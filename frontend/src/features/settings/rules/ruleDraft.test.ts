// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { draftFromRule, toBody } from "./ruleDraft";

const SOURCE = { key: "kept", properties: [], copies_from_source: true } as never;
const KEPT_STYLE = { kind: "kept_style", style: "classic", classic: { content_type: "qr_two_lines" } };
const rule = (layout: unknown) =>
  ({
    id: "r1",
    name: "Boxes",
    enabled: true,
    conditions: [],
    outcome: { kind: "print", decisions: [{ target: "inbox", printer: null, sheet_type: null, layout, cut: "printer_default", copies: 1 }] },
  }) as never;

describe("a rule whose layout is of a kind the editor has no control for", () => {
  it("opening and saving a migrated kept_style layout sends it back unchanged", () => {
    const body = toBody(draftFromRule(SOURCE, rule(KEPT_STYLE)), SOURCE, null);
    expect(body.outcome).toMatchObject({ kind: "print", decisions: [{ layout: KEPT_STYLE }] });
  });

  it("picking a content type replaces it", () => {
    const draft = draftFromRule(SOURCE, rule(KEPT_STYLE));
    if (draft.kind !== "print") throw new Error("print rule expected");
    draft.decisions[0]!.layout = "qr_only";
    expect(toBody(draft, SOURCE, null).outcome).toMatchObject({ decisions: [{ layout: { kind: "content_type", content_type: "qr_only" } }] });
  });

  it("a content type layout and no layout round-trip as before", () => {
    const plain = { kind: "content_type", content_type: "qr_three_lines" };
    expect(toBody(draftFromRule(SOURCE, rule(plain)), SOURCE, null).outcome).toMatchObject({ decisions: [{ layout: plain }] });
    expect(toBody(draftFromRule(SOURCE, rule(null)), SOURCE, null).outcome).toMatchObject({ decisions: [{ layout: null }] });
  });
});
