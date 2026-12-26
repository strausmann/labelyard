// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useMemo } from "react";
import type { Fact } from "./details";
import { formatFact } from "./detailsFormat";

const DAYS = /^(-1|\d+)$/;

/**
 * A fact's value as the viewer reads it. Most values are the integration's own data and only formatted by their kind. Three
 * are stable codes that the catalogues word: Grocy's days a product keeps (-1: it does not spoil), the kind of a Kept place
 * (Kept's built-in kinds; a kind the account made itself is shown as it was written) and the state of a Kept thing, in
 * Kept's own words. A code this build does not know stays as sent.
 */
export function useFactValue(): (fact: Fact, locale: string) => string {
  const { t } = useLingui();
  return useMemo(() => {
    const placeKinds = new Map<string, string>([
      ["floor", t`Floor`],
      ["room", t`Room`],
      ["zone", t`Zone`],
      ["closet", t`Closet`],
      ["furniture", t`Furniture`],
      ["cube", t`Cube compartment`],
      ["shelf", t`Shelf`],
      ["drawer", t`Drawer`],
    ]);
    const states = new Map<string, string>([
      ["in_use", t({ message: "In use", context: "Kept state" })],
      ["archived", t({ message: "Archived", context: "Kept state" })],
      ["sold", t({ message: "Sold", context: "Kept state" })],
      ["given_away", t({ message: "Given away", context: "Kept state" })],
      ["lost", t({ message: "Lost", context: "Kept state" })],
      ["disposed", t({ message: "Thrown away", context: "Kept state" })],
      ["stolen", t({ message: "Stolen", context: "Kept state" })],
      ["destroyed", t({ message: "Destroyed", context: "Kept state" })],
      ["returned_to_owner", t({ message: "Returned to its owner", context: "Kept state" })],
    ]);
    return (fact, locale) => {
      const value = fact.value ?? "";
      if (fact.key === "place_kind") return placeKinds.get(value) ?? value;
      if (fact.key === "lifecycle") return states.get(value) ?? value;
      if (fact.key === "best_before_default" && DAYS.test(value)) {
        const days = Number(value);
        return days === -1 ? t`Does not spoil` : plural(days, { one: "# day", other: "# days" });
      }
      return formatFact(fact, locale);
    };
  }, [t]);
}

/**
 * The label of a fact in the viewer's language, from the fact's stable `key`. `fact.label` is the integration's own
 * English word and only the fallback for a key this build does not know. Every key the integrations send is listed in
 * `src/test-fixtures/fact-keys.json`; a backend test keeps that list complete and a frontend test keeps this map complete.
 */
export function useFactLabel(): (key: string, fallback: string, app?: string) => string {
  const { t } = useLingui();
  return useMemo(() => {
    const known: Record<string, string> = {
      // Snipe-IT assets and locations
      tag: t`Asset tag`,
      name: t`Name`,
      model: t`Model`,
      manufacturer: t`Manufacturer`,
      serial: t`Serial`,
      category: t`Category`,
      status: t`Status`,
      assigned_to: t`Assigned to`,
      checked_out: t`Checked out`,
      location: t`Location`,
      default_location: t`Default location`,
      company: t`Company`,
      supplier: t`Supplier`,
      purchase_date: t`Purchase date`,
      purchase_cost: t`Purchase cost`,
      last_audit: t`Last audit`,
      next_audit: t`Next audit`,
      code: t`Code`,
      parent: t`Parent`,
      address: t`Address`,
      asset_count: t`Assets`,
      // Grocy
      product_group: t`Product group`,
      stock: t`Stock`,
      best_before_default: t`Default best before`,
      barcodes: t`Barcodes`,
      // Spoolman
      vendor: t`Vendor`,
      filament: t`Filament`,
      material: t`Material`,
      colour: t`Colour`,
      remaining: t`Remaining`,
      lot_number: t`Lot number`,
      // Kept
      short_code: t`Short ID`,
      place_kind: t`Kind`,
      place_path: t`Where`,
      things_count: t`Things`,
      places_count: t`Places`,
      contents_count: t`Contents`,
      brand: t`Brand`,
      tags: t`Tags`,
      lifecycle: t`State`,
    };
    // The same key can mean another thing in another app: a Snipe-IT asset is checked out to a user (German
    // "Ausgegeben an"), a Grocy chore is assigned to one ("Zugewiesen an"). The label is chosen by (app, key).
    const byApp: Record<string, Record<string, string>> = {
      grocy: { assigned_to: t({ message: "Assigned to", context: "chore" }) },
    };
    return (key, fallback, app) => (app ? byApp[app]?.[key] : undefined) ?? known[key] ?? fallback;
  }, [t]);
}
