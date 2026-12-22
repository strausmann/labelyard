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
