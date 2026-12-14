// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useJob } from "../jobs/api";
import type { Printer } from "../printers/api";
import { useSheet } from "../sheets/api";
import type { InboxLine } from "./api";

/** When a cell was written, as a number: a time zone offset in the text or a missing time must not decide the order. */
const writtenAt = (cell: { printed_at?: string | null; updated_at?: string | null }): number => {
  const at = Date.parse(cell.printed_at ?? cell.updated_at ?? "");
  return Number.isNaN(at) ? 0 : at;
};

/** The cell that was written last; `undefined` for none. Cells are compared by time, not by their text. */
export const newestWrittenCell = <T extends { job_id?: string | null; printed_at?: string | null; updated_at?: string | null }>(cells: readonly T[]): T | undefined =>
  cells.filter((c) => c.job_id !== null && c.job_id !== undefined).sort((a, b) => writtenAt(b) - writtenAt(a))[0];

/**
 * The page printer to preselect on `/inbox?sheet=<code>` (spec 12.4): the one that last printed onto that sheet, else the
 * one the selected lines were parked for (`intended_printer_id`), else the only usable page printer. `null` when none of
 * these names a usable page printer: the printer picker's own choice then stands.
 */
export function useLinkedSheetPrinter(code: string | undefined, pagePrinters: readonly Printer[], lines: readonly InboxLine[]): string | null {
  const sheet = useSheet(code ?? "");
  // The newest cell that a job wrote: its printer is the one that last printed onto the sheet.
  const newest = newestWrittenCell(sheet.data?.cells ?? []);
  const job = useJob(newest?.job_id ?? "", !!code && !!newest?.job_id);
  if (!code) return null;
  const usable = new Set(pagePrinters.map((p) => p.id));
  const last = job.data?.printer_id;
  if (last && usable.has(last)) return last;
  const intended = lines.map((l) => l.intended_printer_id).find((id): id is string => id !== null && usable.has(id));
  if (intended) return intended;
  return pagePrinters.length === 1 ? pagePrinters[0]!.id : null;
}
