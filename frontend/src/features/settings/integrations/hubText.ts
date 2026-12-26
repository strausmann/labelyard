// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Bidi controls and invisible format characters the hub removes (`_DROPPED` in `backend/app/sheets/text.py`). */
const dropped = (code: number): boolean =>
  code === 0x061c ||
  code === 0x200e ||
  code === 0x200f ||
  (code >= 0x202a && code <= 0x202e) ||
  (code >= 0x2066 && code <= 0x2069) ||
  code === 0x200b ||
  code === 0x2060 ||
  code === 0xfeff ||
  (code >= 0xe0000 && code <= 0xe007f);

/** The two Unicode line separators, which the hub turns into a break (written by code point: they would end a line of this file). */
const LINE_SEPARATORS = new RegExp(`[${String.fromCharCode(0x2028)}${String.fromCharCode(0x2029)}]`, "g");

/**
 * A name the way the hub stores it (`sanitise_text`, one line): line separators become breaks, the invisible characters go first,
 * a run of blanks that holds a tab or a break becomes one space (a run of plain spaces stays), control characters go, both ends are
 * trimmed, and the accents are composed. A form compares what it typed with what the hub stored through this, so a name the hub
 * cleaned is not taken for a name the hub did not save.
 */
export function hubText(value: string): string {
  const breaks = value.replace(LINE_SEPARATORS, "\n").replace(/\r\n?/g, "\n");
  const visible = [...breaks].filter((ch) => !dropped(ch.codePointAt(0)!)).join("");
  const collapsed = visible.replace(/[ \t\n]+/g, (run) => (/[\t\n]/.test(run) ? " " : run));
  const clean = [...collapsed].filter((ch) => !/\p{Cc}/u.test(ch)).join("").trim();
  return clean.normalize("NFC");
}
