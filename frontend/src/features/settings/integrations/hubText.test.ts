// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { hubText } from "./hubText";

/** Characters that cannot be seen in a source file are written by their code point. */
const at = (...codes: number[]) => String.fromCodePoint(...codes);
const ZERO_WIDTH_SPACE = at(0x200b);
const LINE_SEPARATOR = at(0x2028);
const RIGHT_TO_LEFT_OVERRIDE = at(0x202e);
const ISOLATE = at(0x2066);
const TAG_A = at(0xe0041);
const BELL = at(0x07);
const COMBINING_ACUTE = at(0x0301);

// The cases are the ones of `sanitise_text` in `backend/app/sheets/text.py`, the rule the hub applies to every name it stores.
describe("hubText: a name the way the hub keeps it", () => {
  it("drops the blanks at both ends", () => {
    expect(hubText("  Archive \n")).toBe("Archive");
  });

  it("turns a run of blanks that holds a tab or a line break into one space, and keeps a run of plain spaces", () => {
    expect(hubText("Archive\t\t2")).toBe("Archive 2");
    expect(hubText("Archive \n 2")).toBe("Archive 2");
    expect(hubText("Archive  2")).toBe("Archive  2");
  });

  it("removes zero-width and bidi characters before it looks at the blanks", () => {
    expect(hubText(`Archive${ZERO_WIDTH_SPACE}2`)).toBe("Archive2");
    expect(hubText(`Archive ${ZERO_WIDTH_SPACE} 2`)).toBe("Archive  2");
    expect(hubText(`${RIGHT_TO_LEFT_OVERRIDE}Archive${ISOLATE}`)).toBe("Archive");
    expect(hubText(`Ar${TAG_A}chive`)).toBe("Archive");
  });

  it("removes control characters and turns the line separators into a break that becomes a space", () => {
    expect(hubText(`Ar${BELL}chive`)).toBe("Archive");
    expect(hubText(`Archive${LINE_SEPARATOR}2`)).toBe("Archive 2");
  });

  it("composes accents last (NFC)", () => {
    expect(hubText(`Cafe${COMBINING_ACUTE}`)).toBe(at(0x43, 0x61, 0x66, 0xe9));
    expect(hubText(`Cafe${ZERO_WIDTH_SPACE}${COMBINING_ACUTE}`)).toBe(at(0x43, 0x61, 0x66, 0xe9));
  });
});
