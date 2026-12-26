// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Fact } from "./details";

/** The `Intl` locale for a UI language: order and separators the way the language writes them (same choice as `relativeTime`). */
const intlLocale = (language: string): string => (language.toLowerCase().startsWith("de") ? "de-DE" : "en-GB");

const blank = (value: string | null | undefined): boolean => value === null || value === undefined || value.trim() === "";
const NUMBER = /^-?\d+(\.\d+)?$/;
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

function formatMoney(value: string, currency: string | null | undefined, locale: string): string {
  if (!NUMBER.test(value.trim())) return value;
  const amount = Number(value);
  if (currency) {
    try {
      return new Intl.NumberFormat(intlLocale(locale), { style: "currency", currency, currencyDisplay: "code" }).format(amount);
    } catch {
      // not an ISO 4217 code: the amount alone still says what the integration sent
    }
  }
  return new Intl.NumberFormat(intlLocale(locale), { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(amount);
}

function formatDate(value: string, locale: string): string {
  const dateOnly = DATE_ONLY.test(value);
  // "2025-03-14" is a calendar day, not an instant: read in UTC and shown in UTC, so no zone moves it by a day.
  const date = new Date(dateOnly ? `${value}T00:00:00Z` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(intlLocale(locale), { dateStyle: "medium", ...(dateOnly ? { timeZone: "UTC" } : {}) }).format(date);
}

/** A fact's value as the viewer reads it: money, dates and numbers from the typed value in the viewer's language. */
export function formatFact(fact: Fact, locale: string): string {
  const value = fact.value ?? "";
  if (fact.kind === "money") return formatMoney(value, fact.currency, locale);
  if (fact.kind === "date") return formatDate(value, locale);
  if (fact.kind === "quantity" && NUMBER.test(value.trim())) return new Intl.NumberFormat(intlLocale(locale), { maximumFractionDigits: 20 }).format(Number(value));
  return value;
}

export interface FactRow {
  fact: Fact;
  /** The value is not shown: the fact names a person and the hub left it out (or its key is listed as restricted). */
  masked: boolean;
}

/**
 * The rows to draw. A fact without a value is left out, never shown as "None". A person fact the hub masked stays as a
 * masked row, and a restricted key is masked whatever came with it: the frontend never shows a restricted value.
 */
export function visibleFacts(fields: readonly Fact[], restricted: readonly string[]): FactRow[] {
  const rows: FactRow[] = [];
  for (const fact of fields) {
    const masked = restricted.includes(fact.key) || (fact.person && blank(fact.value));
    if (masked || !blank(fact.value)) rows.push({ fact, masked });
  }
  return rows;
}

/** "Just now" read in a sentence after a comma: "Fresh from X, just now". Dates and numbers are left as they are. */
export function lowerFirst(text: string, locale: string): string {
  return text.charAt(0).toLocaleLowerCase(locale) + text.slice(1);
}

export interface DisplayRow {
  /** Key of the first fact of the row. */
  key: string;
  /**
   * `single`: one fact. The others join two typed facts into one line: the person and the day they got the item
   * (`assigned`), the place and the default place (`location`), the purchase date and cost (`purchase`).
   */
  kind: "single" | "assigned" | "location" | "purchase";
  masked: boolean;
  main: Fact;
  /** The second fact of a joined row; `null` for a single one. */
  extra: Fact | null;
}

/**
 * Joins what reads as one line (the facts stay separate and typed in the API; only the page joins them). A joined row
 * needs both facts; one alone is shown as its own row with its own label. The checkout day is never shown beside a
 * masked person.
 */
export function groupRows(rows: readonly FactRow[]): DisplayRow[] {
  const byKey = new Map(rows.map((r) => [r.fact.key, r]));
  const joins: Record<string, { kind: DisplayRow["kind"]; first: string; second: string }> = {
    assigned_to: { kind: "assigned", first: "assigned_to", second: "checked_out" },
    location: { kind: "location", first: "location", second: "default_location" },
    purchase_date: { kind: "purchase", first: "purchase_date", second: "purchase_cost" },
  };
  // First pass: the second fact of every pair whose first fact is present belongs to that pair, wherever it sits in
  // the list. The row of a pair is drawn at the place of its first fact.
  const taken = new Set<string>();
  for (const join of Object.values(joins)) if (byKey.has(join.first) && byKey.has(join.second)) taken.add(join.second);
  const out: DisplayRow[] = [];
  for (const row of rows) {
    if (taken.has(row.fact.key)) continue;
    const join = joins[row.fact.key];
    const second = join ? byKey.get(join.second) : undefined;
    if (join && second) {
      // beside a masked person the day is dropped, not shown on its own
      out.push({ key: row.fact.key, kind: join.kind, masked: row.masked, main: row.fact, extra: row.masked ? null : second.fact });
      if (row.masked) out[out.length - 1]!.kind = "single";
    } else {
      out.push({ key: row.fact.key, kind: "single", masked: row.masked, main: row.fact, extra: null });
    }
  }
  return out;
}
