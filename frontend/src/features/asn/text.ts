// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { msg, plural } from "@lingui/core/macro";
import type { components } from "../../api/schema.gen";

type Schemas = components["schemas"];

/**
 * The text of an ASN label and of its numbers, built from the typed fields of the API. The hub sends numbers, runs,
 * a head and a padding, never a sentence: the language of the person is the page's business (spec 10.5).
 */

/** What precedes the number on a label: the prefix of the connection, then `-MARKER-` for a series with a marker. */
export const labelHead = (prefix: string, marker: string): string => (marker ? `${prefix}-${marker}-` : prefix);

/** The number zero-padded to the width of the series; a wider number is not cut. */
export const padded = (value: number, padding: number): string => String(value).padStart(padding, "0");

/** The whole label text: `ASN-GEM-20107`. */
export const labelText = (head: string, padding: number, value: number): string => `${head}${padded(value, padding)}`;

/** The words a composed list needs; the language is the caller's. */
export interface NumberWords {
  /** Before the open end: "then from" (preview) or "and everything from" (the free numbers). */
  then: string;
  /** The open end with no gap before it: "everything from" (the free numbers). Defaults to `then`. */
  alone?: string;
  /** What stands before the open end: ", " by default. */
  lead?: string;
  /** What a list shortened to its first groups says for the rest. */
  more: (groups: number) => string;
}

/** One piece of the written list: what it says and what kind of number it names (the page marks the gaps). */
export interface Segment {
  kind: "gap" | "tail" | "then";
  text: string;
  /** What stands before it when it is not the first piece; the open end of the free numbers has no comma in German. */
  lead?: string;
  /** Only for `then`: the words ("then from") and the number they lead to, so the page can set the number like the others. */
  word?: string;
  value?: string;
}

/** A list longer than this many groups is cut and says how many groups are left out. */
export const MAX_GROUPS = 40;

type Run = Schemas["NumberRun"];

/** A run of three or more neighbours is written as a range, two as two numbers, one as one. */
function runText(run: Run, width: number, head: string): string {
  const first = head + padded(run.first, width);
  if (run.last === run.first) return first;
  if (run.last === run.first + 1) return `${first}, ${padded(run.last, width)}`;
  return `${first}–${padded(run.last, width)}`;
}

/**
 * The numbers of a job as pieces: `ASN00107`, `00112`, `00118–00121`, `then from 00461`. The first number carries the
 * head, the others only their digits. A list that only continues after the highest number is one range
 * (`ASN00461–00510`), because there is no gap to name.
 */
export function numberSegments(
  preview: Pick<Schemas["AsnPreview"], "free" | "head" | "padding" | "ends_at" | "count">,
  words: NumberWords,
): Segment[] {
  const { runs, open_from: openFrom } = preview.free;
  const width = preview.padding;
  const out: Segment[] = [];
  const shown = runs.slice(0, MAX_GROUPS);
  shown.forEach((run, i) => {
    out.push({ kind: "gap", text: runText(run, width, i === 0 ? preview.head : "") });
  });
  if (runs.length > shown.length) out.push({ kind: "gap", text: words.more(runs.length - shown.length) });
  if (openFrom !== null) {
    if (runs.length === 0) {
      const only = preview.count === 1 || preview.ends_at === null || preview.ends_at === openFrom;
      out.push({ kind: "tail", text: only ? labelText(preview.head, width, openFrom) : `${labelText(preview.head, width, openFrom)}–${padded(preview.ends_at!, width)}` });
    } else {
      out.push({ kind: "then", text: `${words.then} ${padded(openFrom, width)}`, word: words.then, value: padded(openFrom, width), ...(words.lead === undefined ? {} : { lead: words.lead }) });
    }
  }
  return out;
}

/** The list as one text (the accessible name, the tests, a copy). */
export const joinSegments = (segments: readonly Segment[]): string => segments.map((s, i) => (i === 0 ? "" : (s.lead ?? ", ")) + s.text).join("");

/** The free numbers of a series, bare: `107, 112, 118–121, and everything from 461`. */
export function freeSegments(free: Schemas["FreeNumbers"], padding: number, words: NumberWords): Segment[] {
  const bare = numberSegments({ free, head: "", padding, ends_at: null, count: 0 }, words);
  // Without a gap the open end stands alone: "everything from 461", not a range with no end.
  if (free.runs.length === 0 && free.open_from !== null) {
    return [{ kind: "then", text: `${words.alone ?? words.then} ${padded(free.open_from, padding)}`, word: words.alone ?? words.then, value: padded(free.open_from, padding) }];
  }
  return bare;
}

/** The words of the active language, from the Lingui catalogue. */
export function previewWords(): NumberWords {
  return {
    then: i18n._(msg`then from`),
    more: moreGroups,
  };
}

/** "… and 1 more group", "… and 7 more groups": one word per count, in the language of the page. */
const moreGroups = (groups: number): string => plural(groups, { one: "… and # more group", other: "… and # more groups" });

export function freeWords(): NumberWords {
  return {
    then: i18n._(msg`and everything from`),
    alone: i18n._(msg`everything from`),
    // "107, 112 und alles ab 461": German sets no comma before "und".
    lead: i18n.locale.startsWith("de") ? " " : ", ",
    more: moreGroups,
  };
}
