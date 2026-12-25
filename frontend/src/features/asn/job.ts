// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { GeometryMm } from "../sheets/cellState";
import type { AsnJobIn, AsnPreview, AsnPreviewIn } from "./api";

/** What the person chose on the job page; the request is built from it and from nothing else. */
export interface JobDraft {
  connection: string;
  series: string;
  sheetType: string;
  printerId: string;
  mode: "new" | "use_up";
  numberMode: "fill_gaps" | "continue";
  complete: boolean;
  /** The labels of a partly printed new sheet; `null` while the field does not hold a whole number in range. */
  count: number | null;
  sheetId: string | null;
}

/**
 * How many labels a new ASN sheet holds: every cell but one. An ASN sheet always carries its code in a cell (a 25.4 x 10 mm
 * sheet has no margin band), so a type of 189 cells takes 188 labels.
 */
export const capacityOf = (geometry: Pick<GeometryMm, "cols" | "rows">): number => Math.max(0, geometry.cols * geometry.rows - 1);

/** The preview request, or `null` while a choice is missing or the count is not a whole number in range. */
export function previewRequest(d: JobDraft | null): AsnPreviewIn | null {
  if (d === null) return null;
  if (d.mode === "use_up" && d.sheetId === null) return null;
  if (d.mode === "new" && !d.complete && d.count === null) return null;
  return {
    connection: d.connection,
    series: d.series,
    sheet_type: d.sheetType,
    printer_id: d.printerId,
    mode: d.mode,
    number_mode: d.numberMode,
    complete: d.mode === "new" && d.complete,
    count: d.mode === "new" && !d.complete ? d.count : null,
    sheet_id: d.mode === "use_up" ? d.sheetId : null,
  };
}

/** The job's request: exactly the preview's, plus the numbers the person saw, in the order of the cells. */
export const jobRequest = (preview: AsnPreviewIn, shown: Pick<AsnPreview, "numbers">): AsnJobIn => ({ ...preview, previewed: [...shown.numbers] });

/** A whole number from a text field: digits only, nothing else counts. */
export function wholeNumber(text: string): number | null {
  return /^\d{1,6}$/.test(text.trim()) ? Number(text.trim()) : null;
}
