// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The sentence a rule says: "Grocy · label type is stock entry → Print now on Office laser, sheet type L4736, layout 3 lines".
 *
 * The words come from `useRuleWords` (translated); this file only puts them in order. Values are marked with
 * `em()` markers instead of markup, so a name or a value from the data is only ever text (React escapes it).
 */

import type { LabelPrinter } from "../grocyLabel";
import type { Condition, Decision, IntegrationRules, Outcome } from "./api";

const START = "\u0001";
const END = "\u0002";

/** Marks `text` as a value of the sentence (rendered emphasised). Marker characters in the data are dropped. */
export const em = (text: string): string => `${START}${text.replaceAll(START, "").replaceAll(END, "")}${END}`;

export interface Segment {
  text: string;
  strong: boolean;
}

/** The marked sentence as plain segments for rendering. */
export function segments(sentence: string): Segment[] {
  const out: Segment[] = [];
  let strong = false;
  let buffer = "";
  for (const ch of sentence) {
    if (ch === START || ch === END) {
      if (buffer) out.push({ text: buffer, strong });
      buffer = "";
      strong = ch === START;
    } else buffer += ch;
  }
  if (buffer) out.push({ text: buffer, strong });
  return out;
}

export const plainText = (sentence: string): string => segments(sentence).map((s) => s.text).join("");

/** Every phrase of a sentence, already translated; marked values use `em()` inside them. */
export interface Words {
  anyLabel: string;
  and: string;
  otherwise: string;
  skip: string;
  yes: string;
  no: string;
  /** The property as it reads inside a sentence ("label type"). */
  property(name: string, fallback: string): string;
  op(op: string): string;
  choice(value: string): string;
  layout(contentType: string): string;
  sheetType(key: string): string;
  condition(property: string, op: string, value: string | null): string;
  printNow(printer: string): string;
  printNowDefault: string;
  inInbox: string;
  withSheetType(sheetType: string): string;
  withLayout(layout: string): string;
  copies(count: number): string;
}

export interface RuleLike {
  conditions: Condition[];
  outcome: Outcome;
}

type PrinterRef = Pick<LabelPrinter, "slug" | "name" | "enabled">;

function valueText(source: IntegrationRules, c: Condition, words: Words): string | null {
  const property = source.properties.find((p) => p.name === c.property);
  const shape = property?.operators.find((o) => o.name === c.op)?.value ?? "one";
  if (shape === "none") return null;
  const items = Array.isArray(c.value) ? c.value : [c.value];
  const shown = items
    .filter((v) => v !== null && v !== undefined && v !== "")
    .map((v) => {
      if (typeof v === "boolean") return v ? words.yes : words.no;
      if (property?.type === "enum") return words.choice(String(v));
      return String(v);
    });
  return shown.length === 0 ? "…" : shown.join(", ");
}

export function conditionText(source: IntegrationRules, c: Condition, words: Words): string {
  const label = source.properties.find((p) => p.name === c.property)?.label ?? c.property;
  return words.condition(words.property(c.property, label), words.op(c.op), valueText(source, c, words));
}

export function decisionText(d: Decision, printers: readonly PrinterRef[] | null, words: Words): string {
  const head = d.target === "print_now" ? (d.printer ? words.printNow(printers?.find((p) => p.slug === d.printer)?.name ?? d.printer) : words.printNowDefault) : words.inInbox;
  const parts = [head];
  if (d.target === "print_now" && d.sheet_type) parts.push(words.withSheetType(words.sheetType(d.sheet_type)));
  const layout = typeof d.layout?.content_type === "string" ? d.layout.content_type : null;
  if (layout) parts.push(words.withLayout(words.layout(layout)));
  if (d.copies > 1) parts.push(words.copies(d.copies));
  return parts.join(", ");
}

function outcomeText(outcome: Outcome, printers: readonly PrinterRef[] | null, words: Words): string {
  return outcome.kind === "skip" ? em(words.skip) : outcome.decisions.map((d) => decisionText(d, printers, words)).join(words.and);
}

/** "Grocy · label type is stock entry and name contains milk → Print now on Office laser, layout 3 lines". */
export function ruleSummary(rule: RuleLike, source: IntegrationRules, printers: readonly PrinterRef[] | null, words: Words): string {
  const when = rule.conditions.length === 0 ? words.anyLabel : rule.conditions.map((c) => conditionText(source, c, words)).join(words.and);
  return `${source.display_name} · ${when} → ${outcomeText(rule.outcome, printers, words)}`;
}

/** "Otherwise → Print in the inbox, layout 2 lines": what happens when no rule fits. */
export function defaultSummary(decision: Decision, printers: readonly PrinterRef[] | null, words: Words): string {
  return `${words.otherwise} → ${decisionText(decision, printers, words)}`;
}

/** The printers a rule names that are not there or switched off; `null` printers (not loaded yet) say nothing. */
export function unavailablePrinters(decisions: readonly Decision[], printers: readonly PrinterRef[] | null): string[] {
  if (printers === null) return [];
  const slugs = decisions.flatMap((d) => (d.target === "print_now" && d.printer ? [d.printer] : []));
  return [...new Set(slugs)].filter((slug) => !printers.some((p) => p.slug === slug && p.enabled));
}
