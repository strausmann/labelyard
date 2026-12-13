// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useJob } from "../jobs/api";
import type { Printer } from "../printers/api";
import { useSheet } from "../sheets/api";
import type { InboxLine } from "./api";

/**
 * The page printer to preselect on `/inbox?sheet=<code>` (spec 12.4): the one that last printed onto that sheet, else the
 * one the selected lines were parked for (`intended_printer_id`), else the only usable page printer. `null` when none of
 * these names a usable page printer: the printer picker's own choice then stands.
 */
export function useLinkedSheetPrinter(code: string | undefined, pagePrinters: readonly Printer[], lines: readonly InboxLine[]): string | null {
  const sheet = useSheet(code ?? "");
  // The newest cell that a job wrote: its printer is the one that last printed onto the sheet.
  const newest = (sheet.data?.cells ?? [])
    .filter((c) => c.job_id !== null)
    .sort((a, b) => String(b.printed_at ?? b.updated_at ?? "").localeCompare(String(a.printed_at ?? a.updated_at ?? "")))[0];
  const job = useJob(newest?.job_id ?? "", !!code && !!newest?.job_id);
  if (!code) return null;
  const usable = new Set(pagePrinters.map((p) => p.id));
  const last = job.data?.printer_id;
  if (last && usable.has(last)) return last;
  const intended = lines.map((l) => l.intended_printer_id).find((id): id is string => id !== null && usable.has(id));
  if (intended) return intended;
  return pagePrinters.length === 1 ? pagePrinters[0]!.id : null;
}
