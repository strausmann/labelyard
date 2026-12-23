// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useSheetTypes } from "../archive/api";
import { useSheets } from "../sheets/api";
import { freeOf } from "../sheets/print/plan";

type SheetType = NonNullable<ReturnType<typeof useSheetTypes>["data"]>[number];

const TYPE_KEY = "lph.asn.type";

/** The sheet type chosen last, kept in this browser only. */
export const rememberedType = {
  get(): string | null {
    try {
      return localStorage.getItem(TYPE_KEY);
    } catch {
      return null;
    }
  },
  set(key: string): void {
    try {
      localStorage.setItem(TYPE_KEY, key);
    } catch {
      /* not remembered */
    }
  },
};

/**
 * The sheet types an ASN label can go on: their labels carry a QR code and are not round. An archived type takes no new sheet.
 * The default is the type of the ASN sheet used last that still has room, then the type chosen last time, then the first.
 */
export function useAsnSheetTypes(choice: string | null): { offered: SheetType[]; type: SheetType | null } {
  const types = useSheetTypes();
  const offered = (types.data ?? []).filter((x) => x.allow_qr && x.geometry.shape !== "round" && !x.archived_at);
  const started = (useSheets({ state: "active" }).data ?? []).filter((s) => s.asn && freeOf(s) > 0);
  const usedLast = [...started].sort((a, b) => (b.last_used_at ?? "").localeCompare(a.last_used_at ?? ""))[0]?.type_key;
  const type =
    offered.find((x) => x.key === choice) ?? offered.find((x) => x.key === usedLast) ?? offered.find((x) => x.key === rememberedType.get()) ?? offered[0] ?? null;
  return { offered, type };
}
