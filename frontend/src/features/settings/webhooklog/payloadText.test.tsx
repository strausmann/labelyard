// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { mockApi } from "../../test-api";
import { CALL_IDS, detail } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

// The call log keeps a payload as the sender wrote it; the viewer shows control, bidi and invisible characters as `\uXXXX` text.
// Every name below is invented.

const RLO = "‮";
const BEL = "\u0007";
const CSI = "\u009b";
const ZWSP = "​";
const TAG = "\u{e0041}";

const KEPT = {
  event: "label.print",
  kind: "place",
  short_code: "P2D2QX",
  name: `Shelf${RLO}ok${BEL}${CSI}${ZWSP}${TAG}`,
  copies: 1,
};
const GROCY = { grocycode: "grcy:p:12", product: `Oat milk${RLO}${ZWSP}${BEL}` };

const open = async (payload: unknown) => {
  const call = detail(CALL_IDS.unavailable, { payload: payload as never });
  mockApi({ [`GET /api/v1/admin/webhook-calls/${call.id}`]: call });
  await renderApp({ path: `/settings/webhook-log/${call.id}` });
  return await screen.findByLabelText("Payload");
};

describe("the payload box of a recorded call", () => {
  it.each([
    ["Kept", KEPT, "Shelf\\u202eok\\u0007\\u009b\\u200b\\udb40\\udc41"],
    ["Grocy", GROCY, "Oat milk\\u202e\\u200b\\u0007"],
  ])("shows the hidden characters of a %s payload as text", async (_source, payload, shown) => {
    const box = await open(payload);
    expect(box.textContent).toContain(shown);
    // None of the characters themselves is on the page.
    // eslint-disable-next-line no-control-regex, no-irregular-whitespace -- the characters to find are the point
    expect(box.textContent).not.toMatch(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩﻿]|\u{e0041}/u);
  });

  it("leaves ordinary text alone: umlauts, a ZWJ emoji sequence and a ZWNJ word", async () => {
    // U+200D joins the emoji, U+200C is part of the Persian word: both are meant, so neither is escaped.
    const name = "ä ö ü ß \u{1F468}\u200D\u{1F469}\u200D\u{1F467} \u0645\u06CC\u200C\u062E\u0648\u0627\u0647\u0645";
    const box = await open({ name });
    expect(box.textContent).toBe(JSON.stringify({ name }, null, 2));
    expect(box.textContent).toContain("\u200D");
    expect(box.textContent).toContain("\u200C");
  });

  it("keeps the layout of the JSON", async () => {
    const box = await open({ a: 1, b: { c: "x" } });
    expect(box.textContent).toBe('{\n  "a": 1,\n  "b": {\n    "c": "x"\n  }\n}');
  });
});
