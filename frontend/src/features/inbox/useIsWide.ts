// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useSyncExternalStore } from "react";

/** The width at which the print inbox puts its Print panel beside the list (Tailwind's `xl`). */
export const WIDE_QUERY = "(min-width: 1280px)";

function subscribe(listener: () => void): () => void {
  const query = window.matchMedia?.(WIDE_QUERY);
  query?.addEventListener("change", listener);
  return () => query?.removeEventListener("change", listener);
}

/** A browser without matchMedia (and jsdom) counts as wide: the print button then sits in the panel. */
export function useIsWide(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia?.(WIDE_QUERY).matches ?? true, () => true);
}
