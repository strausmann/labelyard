// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** The editor's draft of one rule: what the fields hold, how it becomes the API body, and what is wrong with it. */

import { isPagePrinter, type LabelPrinter } from "../grocyLabel";
import type { Condition, Decision, IntegrationRules, NewRule, Outcome, PropertyRead, RuleRead } from "./api";

/** The API's limits (backend `rules.py`), mirrored so a field says what is wrong before the server does. */
export const MAX_DECISIONS = 4;
export const MAX_CONDITIONS = 8;
export const MAX_VALUES = 50;
export const MAX_TEXT = 120;
export const MAX_COPIES = 10;

export interface ConditionDraft {
  id: number;
  property: string;
  op: string;
  /** A text or number value (one value), or the lines of a list. */
  text: string;
  /** Enum choices: one for a single-value operator, several for a list. */
  choices: string[];
  /** A bool value. */
  bool: boolean | null;
}

export interface DecisionDraft {
  id: number;
  target: "print_now" | "inbox";
  /** A printer slug; `""` is the integration's default. */
  printer: string;
  sheetType: string;
  /** A content type; `""` is the integration's default. */
  layout: string;
  /**
   * The layout of a source of styles (Kept: a `kept_style` layout, or one this editor does not know), or of any layout
   * kind this editor has no content-type control for. It is the stored object itself until a person chooses something:
   * it is sent back as it is while `layout` is `""`, so opening and saving a rule never rewrites it. `undefined` names
   * no layout (the kind's style prints).
   */
  keptLayout?: Record<string, unknown>;
  copies: number;
}

export interface RuleDraft {
  name: string;
  enabled: boolean;
  conditions: ConditionDraft[];
  kind: "print" | "skip";
  decisions: DecisionDraft[];
}

let nextId = 1;
export const freshId = () => nextId++;

export const operatorShape = (property: PropertyRead | undefined, op: string) => property?.operators.find((o) => o.name === op)?.value ?? "one";

export function newCondition(source: IntegrationRules): ConditionDraft {
  const property = source.properties[0];
  return { id: freshId(), property: property?.name ?? "", op: property?.operators[0]?.name ?? "is", text: "", choices: [], bool: null };
}

export const newDecision = (): DecisionDraft => ({ id: freshId(), target: "inbox", printer: "", sheetType: "", layout: "", copies: 1 });

export const emptyDraft = (): RuleDraft => ({ name: "", enabled: true, conditions: [], kind: "print", decisions: [newDecision()] });

function conditionDraft(source: IntegrationRules, c: Condition): ConditionDraft {
  const property = source.properties.find((p) => p.name === c.property);
  const draft: ConditionDraft = { id: freshId(), property: c.property, op: c.op, text: "", choices: [], bool: null };
  const value = c.value;
  if (property?.type === "bool") draft.bool = typeof value === "boolean" ? value : null;
  else if (property?.type === "enum") draft.choices = Array.isArray(value) ? value.map(String) : typeof value === "string" ? [value] : [];
  else if (Array.isArray(value)) draft.text = value.map(String).join("\n");
  else if (value !== null && value !== undefined) draft.text = String(value);
  return draft;
}

const decisionDraft = (d: Decision, styles: boolean): DecisionDraft => {
  const layout = d.layout as Record<string, unknown> | null | undefined;
  // A source of styles keeps whatever layout is stored, an old content type included: it has no content-type control.
  const foreign = layout && (styles || layout.kind !== "content_type") ? layout : undefined;
  return {
    id: freshId(),
    target: d.target,
    printer: d.printer ?? "",
    sheetType: d.sheet_type ?? "",
    layout: typeof layout?.content_type === "string" && !foreign ? layout.content_type : "",
    ...(foreign ? { keptLayout: foreign } : {}),
    copies: d.copies,
  };
};

export function draftFromRule(source: IntegrationRules, rule: RuleRead): RuleDraft {
  return {
    name: rule.name ?? "",
    enabled: rule.enabled,
    conditions: rule.conditions.map((c) => conditionDraft(source, c)),
    kind: rule.outcome.kind,
    decisions: rule.outcome.kind === "print" ? rule.outcome.decisions.map((d) => decisionDraft(d, source.layout_kind === "kept_style")) : [newDecision()],
  };
}

/** What the draft says apart from the ids React uses as keys: two drafts with the same fingerprint are the same rule. */
export const fingerprint = (draft: RuleDraft): string =>
  JSON.stringify([
    draft.name,
    draft.enabled,
    draft.kind,
    draft.conditions.map((c) => [c.property, c.op, c.text, c.choices, c.bool]),
    draft.kind === "skip" ? [] : draft.decisions.map((d) => [d.target, d.printer, d.sheetType, d.layout, d.keptLayout ?? null, d.copies]),
  ]);

export type ValueError = "choose_one" | "choose_some" | "enter_text" | "enter_number" | "enter_lines" | "enter_numbers" | "too_long" | "too_many" | "choose_yes_no";

const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter((l) => l !== "");
const asNumber = (text: string): number | null => (text.trim() !== "" && Number.isFinite(Number(text)) ? Number(text) : null);

/** The value of a condition as the API wants it, and what is wrong with it (the value is `…`-less: callers decide). */
export function conditionValue(property: PropertyRead | undefined, c: ConditionDraft): { value: unknown; error: ValueError | null } {
  const shape = operatorShape(property, c.op);
  if (shape === "none") return { value: null, error: null };
  const list = shape === "list";
  switch (property?.type) {
    case "enum":
      if (c.choices.length === 0) return { value: list ? [] : null, error: list ? "choose_some" : "choose_one" };
      return { value: list ? c.choices : c.choices[0], error: null };
    case "bool":
      return c.bool === null ? { value: null, error: "choose_yes_no" } : { value: c.bool, error: null };
    case "number": {
      const items = list ? lines(c.text) : [c.text];
      const numbers = items.map(asNumber);
      if (list && items.length === 0) return { value: [], error: "enter_numbers" };
      if (numbers.some((n) => n === null)) return { value: null, error: list ? "enter_numbers" : "enter_number" };
      if (list && items.length > MAX_VALUES) return { value: numbers, error: "too_many" };
      return { value: list ? numbers : numbers[0], error: null };
    }
    default: {
      const items = list ? lines(c.text) : [c.text];
      if (list && items.length === 0) return { value: [], error: "enter_lines" };
      if (!list && c.text === "") return { value: "", error: "enter_text" };
      if (list && items.length > MAX_VALUES) return { value: items, error: "too_many" };
      if (items.some((i) => i.length > MAX_TEXT)) return { value: list ? items : c.text, error: "too_long" };
      return { value: list ? items : c.text, error: null };
    }
  }
}

export interface DraftProblems {
  conditions: Map<number, ValueError>;
  /** Decisions that print now on a page printer without a sheet type, with that printer's slug. */
  sheetTypes: Map<number, string>;
  count: number;
}

/** A decision names a printer of its own, and it is a page printer: this is where a sheet type is needed. */
export const needsSheetType = (d: DecisionDraft, printers: readonly LabelPrinter[] | null): boolean =>
  d.target === "print_now" && d.printer !== "" && isPagePrinter(printers?.find((p) => p.slug === d.printer));

export function problems(draft: RuleDraft, source: IntegrationRules, printers: readonly LabelPrinter[] | null): DraftProblems {
  const conditions = new Map<number, ValueError>();
  for (const c of draft.conditions) {
    const { error } = conditionValue(source.properties.find((p) => p.name === c.property), c);
    if (error) conditions.set(c.id, error);
  }
  const sheetTypes = new Map<number, string>();
  if (draft.kind === "print") for (const d of draft.decisions) if (needsSheetType(d, printers) && d.sheetType === "") sheetTypes.set(d.id, d.printer);
  return { conditions, sheetTypes, count: conditions.size + sheetTypes.size };
}

export function toBody(draft: RuleDraft, source: IntegrationRules, printers: readonly LabelPrinter[] | null): NewRule {
  const conditions: Condition[] = draft.conditions.map((c) => {
    const property = source.properties.find((p) => p.name === c.property);
    const { value } = conditionValue(property, c);
    return { property: c.property, op: c.op, value };
  });
  const outcome: Outcome =
    draft.kind === "skip"
      ? { kind: "skip" }
      : {
          kind: "print",
          decisions: draft.decisions.map((d) => ({
            target: d.target,
            printer: d.target === "print_now" && d.printer !== "" ? d.printer : null,
            sheet_type: needsSheetType(d, printers) && d.sheetType !== "" ? d.sheetType : null,
            layout: d.layout !== "" ? { kind: "content_type", content_type: d.layout } : (d.keptLayout ?? null),
            cut: "printer_default",
            // A source that lets its sender choose the copies (Kept) gets one: the number is not the rule's to set.
            copies: source.copies_from_source ? 1 : d.copies,
          })),
        };
  return { name: draft.name.trim() === "" ? null : draft.name.trim(), enabled: draft.enabled, conditions, outcome };
}

export interface ServerProblems {
  conditions: Map<number, string>;
  decisions: Map<number, Map<string, string>>;
  name: string | null;
  /** The server named a field this editor cannot place. */
  elsewhere: boolean;
}

/** Puts the field paths of a refused write (`rule.conditions.1`, `rule.outcome.decisions.0.printer`) on the draft's fields. */
export function placeServerFields(fields: string[], code: string | null, draft: RuleDraft): ServerProblems {
  const out: ServerProblems = { conditions: new Map(), decisions: new Map(), name: null, elsewhere: false };
  const reason = code ?? "invalid_request";
  for (const path of fields) {
    const condition = /^rule\.conditions\.(\d+)/.exec(path);
    const decision = /^rule\.outcome\.decisions\.(\d+)(?:\.(\w+))?/.exec(path);
    if (condition && draft.conditions[Number(condition[1])]) out.conditions.set(draft.conditions[Number(condition[1])]!.id, reason);
    else if (decision && draft.decisions[Number(decision[1])]) {
      const id = draft.decisions[Number(decision[1])]!.id;
      const map = out.decisions.get(id) ?? new Map<string, string>();
      map.set(decision[2] ?? "decision", reason);
      out.decisions.set(id, map);
    } else if (path === "rule.name") out.name = reason;
    else out.elsewhere = true;
  }
  return out;
}
