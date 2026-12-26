// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { i18n, initI18n, type Lang } from "../../i18n";
import keys from "../../test-fixtures/fact-keys.json";
import { useFactLabel, useFactValue } from "./factLabels";

async function values(lang: Lang) {
  await initI18n(lang);
  const wrapper = ({ children }: { children: ReactNode }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>;
  const value = renderHook(() => useFactValue(), { wrapper }).result.current;
  return (key: string, sent: string, kind: "text" | "quantity" = "text") => value({ key, label: key, value: sent, kind, person: false }, lang);
}

describe("useFactValue (1.9.0 P4)", () => {
  it("words the days a Grocy product keeps, which the hub sends as a number", async () => {
    const de = await values("de");
    expect([de("best_before_default", "30", "quantity"), de("best_before_default", "1", "quantity"), de("best_before_default", "-1", "quantity")]).toEqual(["30 Tage", "1 Tag", "Verdirbt nicht"]);
    const en = await values("en");
    expect([en("best_before_default", "30", "quantity"), en("best_before_default", "1", "quantity"), en("best_before_default", "-1", "quantity")]).toEqual(["30 days", "1 day", "Does not spoil"]);
  });

  it("words Kept's built-in kinds of a place and leaves a kind the account made as it wrote it", async () => {
    const de = await values("de");
    const sent = ["floor", "room", "zone", "closet", "furniture", "cube", "shelf", "drawer", "Vitrine", "constructor"];
    expect(sent.map((kind) => de("place_kind", kind))).toEqual(["Etage", "Raum", "Zone", "Schrank", "Möbelstück", "Würfelfach", "Regal", "Schublade", "Vitrine", "constructor"]);
  });

  it("leaves every other value to its kind", async () => {
    const de = await values("de");
    expect([de("asset_count", "1234", "quantity"), de("stock", "2 Packs", "quantity"), de("model", "shelf")]).toEqual(["1.234", "2 Packs", "shelf"]);
  });
});

describe("useFactValue: Kept's state (1.9.0)", () => {
  const CODES = ["in_use", "archived", "sold", "given_away", "lost", "disposed", "stolen", "destroyed", "returned_to_owner"];

  it("words the codes Kept sends, in both languages", async () => {
    const en = await values("en");
    expect(CODES.map((code) => en("lifecycle", code))).toEqual(["In use", "Archived", "Sold", "Given away", "Lost", "Thrown away", "Stolen", "Destroyed", "Returned to its owner"]);
    const de = await values("de");
    expect(CODES.map((code) => de("lifecycle", code))).toEqual(["In Gebrauch", "Archiviert", "Verkauft", "Verschenkt", "Verloren", "Weggeworfen", "Gestohlen", "Zerstört", "An den Besitzer zurückgegeben"]);
  });

  it("leaves a state it does not know as sent, and another app's status as the app wrote it", async () => {
    const de = await values("de");
    expect([de("lifecycle", "recycled"), de("lifecycle", "constructor"), de("status", "in_use"), de("status", "Ready to deploy")]).toEqual(["recycled", "constructor", "in_use", "Ready to deploy"]);
  });
});

async function labels(lang: Lang) {
  await initI18n(lang);
  const wrapper = ({ children }: { children: ReactNode }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>;
  return renderHook(() => useFactLabel(), { wrapper }).result.current;
}

describe("useFactLabel (1.9.0 P4)", () => {
  it("knows a label for every fact key the integrations send (the backend test keeps the list complete)", async () => {
    const label = await labels("en");
    const unknown = keys.filter((key) => label(key, "FALLBACK") === "FALLBACK");
    expect(unknown).toEqual([]);
  });

  it("says the label in German for every key that is not the same word in both languages", async () => {
    const en = await labels("en");
    const names = keys.map((key) => [key, en(key, "?")] as const);
    const de = await labels("de");
    // words that are the same in German: these keep their spelling
    const same = new Set(["Name", "Status", "Code", "Filament", "Material", "Tags", "Barcodes", "Assets"]);
    const english = names.filter(([key, name]) => de(key, "?") === name && !same.has(name));
    expect(english).toEqual([]);
  });

  it("uses the label the integration sent for a key it does not know", async () => {
    const label = await labels("de");
    expect(label("some_new_key", "Their word")).toBe("Their word");
  });

  it("labels assigned_to by app: an asset is checked out (German), a chore is assigned", async () => {
    const en = await labels("en");
    expect([en("assigned_to", "x", "snipeit"), en("assigned_to", "x", "grocy"), en("assigned_to", "x")]).toEqual(["Assigned to", "Assigned to", "Assigned to"]);
    const de = await labels("de");
    expect([de("assigned_to", "x", "snipeit"), de("assigned_to", "x", "grocy"), de("assigned_to", "x")]).toEqual(["Ausgegeben an", "Zugewiesen an", "Ausgegeben an"]);
  });

  it("translates a few labels exactly", async () => {
    const label = await labels("de");
    expect([label("tag", "x"), label("assigned_to", "x"), label("purchase_cost", "x"), label("checked_out", "x")]).toEqual([
      "Inventarnummer",
      "Ausgegeben an",
      "Kaufpreis",
      "Ausgegeben am",
    ]);
  });
});
