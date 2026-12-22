// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { i18n, initI18n, type Lang } from "../../i18n";
import keys from "../../test-fixtures/fact-keys.json";
import { useFactLabel } from "./factLabels";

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
