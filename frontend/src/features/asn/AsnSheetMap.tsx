// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useMemo } from "react";
import type { GeometryMm, GridCell } from "../sheets/cellState";
import { SheetGrid } from "../sheets/SheetGrid";

/** The cells of the map: which are taken, which this job fills, and which one holds the sheet code. */
export interface MapState {
  total: number;
  /** Cells that are taken already (labels printed before, marked by hand, reserved by another job). */
  used: readonly number[];
  /** The cells this job fills. */
  fresh: readonly number[];
  /** The cell of the sheet code, drawn as a used cell with its ID. */
  idCell: number | null;
}

/**
 * Which cells a job fills. A new sheet takes its code in a cell (the type's preferred ID cell, else the first), and the labels
 * go into the first free cells after it. A started sheet takes the first free cells it has. `used` are the cells already taken.
 */
export function planCells(total: number, used: readonly number[], count: number, idCell: number | null): MapState {
  const taken = new Set(used);
  if (idCell !== null) taken.add(idCell);
  const fresh: number[] = [];
  for (let cell = 1; cell <= total && fresh.length < count; cell++) if (!taken.has(cell)) fresh.push(cell);
  return { total, used: [...used], fresh, idCell };
}

/**
 * The sheet as a 7 x 27 map (or whatever the sheet type's grid is): used cells hatched, the cells of this job filled, free
 * cells open, and the first cell of the job outlined. It is the sheet grid of the archive, so both read alike.
 */
export function AsnSheetMap({ geometry, state, label, caption }: { geometry: GeometryMm; state: MapState; label: string; caption?: string }) {
  const { t } = useLingui();
  const cells = useMemo<GridCell[]>(() => {
    const used = new Set(state.used);
    const fresh = new Set(state.fresh);
    return Array.from({ length: state.total }, (_, i): GridCell => {
      const cell = i + 1;
      if (cell === state.idCell) return { cell, state: "used", isId: true };
      return { cell, state: fresh.has(cell) ? "new" : used.has(cell) ? "used" : "free" };
    });
  }, [state]);
  const usedCount = state.used.length + (state.idCell === null || state.used.includes(state.idCell) ? 0 : 1);
  const jobCount = state.fresh.length;
  const free = state.total - usedCount - jobCount;
  const first = state.fresh[0] ?? null;
  return (
    <figure className="m-0 flex min-w-0 flex-col gap-2" aria-label={label}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-small">
        <span className="font-bold">{caption ?? label}</span>
        <span className="text-ink-2">{t`${geometry.cols} × ${geometry.rows} cells`}</span>
      </div>
      <SheetGrid geometry={geometry} cells={cells} mode="view" label={label} highlightCell={first} />
      <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-small">
        <li data-legend="used">
          <span className="mr-1 inline-block size-3 rounded-sm border border-ink-3 bg-sunken align-[-1px]" aria-hidden="true" />
          {t`Used`} <b className="tabular-nums">{usedCount}</b>
        </li>
        <li data-legend="job">
          <span className="mr-1 inline-block size-3 rounded-sm border border-accent-ink bg-accent align-[-1px]" aria-hidden="true" />
          {t`This job`} <b className="tabular-nums">{jobCount}</b>
        </li>
        <li data-legend="free">
          <span className="mr-1 inline-block size-3 rounded-sm border border-dashed border-line-strong align-[-1px]" aria-hidden="true" />
          {t`Free`} <b className="tabular-nums">{free}</b>
        </li>
      </ul>
    </figure>
  );
}
