// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useSheetTypes } from "../archive/api";
import { useSheets } from "../sheets/api";
import { freeOf } from "../sheets/print/plan";
import { capacityOf } from "./job";

type SheetType = NonNullable<ReturnType<typeof useSheetTypes>["data"]>[number];

/** `loading`: the list is on its way. `failed`: the request did not succeed. `none`: the hub answered and no type fits. */
export type SheetTypeStatus = "loading" | "failed" | "none" | "ready";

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
export function useAsnSheetTypes(choice: string | null): { offered: SheetType[]; type: SheetType | null; status: SheetTypeStatus; retry: () => void } {
  const types = useSheetTypes();
  // A sheet type that holds no label besides the sheet code (one cell) can print nothing.
  const offered = (types.data ?? []).filter((x) => x.allow_qr && x.geometry.shape !== "round" && !x.archived_at && capacityOf(x.geometry) >= 1);
  const started = (useSheets({ state: "active" }).data ?? []).filter((s) => s.asn && freeOf(s) > 0);
  const usedLast = [...started].sort((a, b) => (b.last_used_at ?? "").localeCompare(a.last_used_at ?? ""))[0]?.type_key;
  const type =
    offered.find((x) => x.key === choice) ?? offered.find((x) => x.key === usedLast) ?? offered.find((x) => x.key === rememberedType.get()) ?? offered[0] ?? null;
  // Three different answers that all leave the list empty: not read yet, could not be read, and really none.
  const status: SheetTypeStatus = types.data === undefined ? (types.isError ? "failed" : "loading") : offered.length === 0 ? "none" : "ready";
  return { offered, type, status, retry: () => void types.refetch() };
}
