// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useCallback, useMemo, useState } from "react";

/** Which lines of the inbox this device has ticked. A per-browser convenience: storage may be missing or full. */
export const SELECTION_KEY = "lph.inbox.selection";

/** `null` when nothing usable is stored: the caller then selects everything. */
export function readSelection(): Set<string> | null {
  try {
    const raw = localStorage.getItem(SELECTION_KEY);
    if (raw === null) return null;
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.filter((v): v is string => typeof v === "string")) : null;
  } catch {
    return null;
  }
}

export function writeSelection(ids: Set<string>): void {
  try {
    localStorage.setItem(SELECTION_KEY, JSON.stringify([...ids]));
  } catch {
    /* the selection then lives in memory only */
  }
}

export const pruneSelection = (selected: ReadonlySet<string>, existingIds: ReadonlySet<string>): Set<string> =>
  new Set([...selected].filter((id) => existingIds.has(id)));

/**
 * The ticked lines. With nothing stored every line is ticked; lines that arrive later (another device, a webhook)
 * stay unticked until the user ticks them (B27), so a print never takes in something unseen.
 */
export function useSelection(lines: readonly { id: string }[]) {
  const [chosen, setChosen] = useState<Set<string> | null>(() => readSelection());
  // The lines present when the page first had any: those are "all selected by default".
  const [initial, setInitial] = useState<Set<string> | null>(null);
  if (initial === null && lines.length > 0) setInitial(new Set(lines.map((l) => l.id)));

  const selected = useMemo(() => {
    const existing = new Set(lines.map((l) => l.id));
    return chosen !== null ? pruneSelection(chosen, existing) : pruneSelection(initial ?? existing, existing);
  }, [chosen, initial, lines]);

  const set = useCallback((next: Set<string>) => {
    setChosen(next);
    writeSelection(next);
  }, []);
  const toggle = useCallback(
    (id: string) => {
      const next = new Set(selected);
      if (!next.delete(id)) next.add(id);
      set(next);
    },
    [selected, set],
  );
  return {
    selected,
    isSelected: (id: string) => selected.has(id),
    toggle,
    /** Takes these lines out of the selection (the lines a print took). */
    deselect: (ids: readonly string[]) => set(new Set([...selected].filter((id) => !ids.includes(id)))),
    selectAll: () => set(new Set(lines.map((l) => l.id))),
    selectNone: () => set(new Set()),
  };
}

/** What this device has selected, read from the stored selection and the inbox (null while the inbox is not loaded). */
export function selectedOf<T extends { id: string; kind: string; copies: number }>(items: readonly T[] | undefined): { lines: number; labels: number; allLines: number; allLabels: number } | null {
  if (items === undefined) return null;
  const labels = items.filter((l) => l.kind === "label");
  const stored = readSelection();
  const chosen = stored === null ? labels : labels.filter((l) => stored.has(l.id));
  return {
    lines: chosen.length,
    labels: chosen.reduce((sum, l) => sum + l.copies, 0),
    allLines: items.length,
    allLabels: items.reduce((sum, l) => sum + l.copies, 0),
  };
}
