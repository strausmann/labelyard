// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { ApiError } from "../../api/client";
import { useArchiveErrorText } from "../archive/errors";
import { useSheetLimitText } from "./limitText";

/**
 * The words for a failed sheet request. The archive's table covers the type errors and the plain
 * ones; the sheet cases come first. Anything unknown ends in the fallback, never in a status code.
 */
export function useSheetErrorText(): (error: unknown, fallback?: string) => string {
  const { t } = useLingui();
  const archiveText = useArchiveErrorText();
  const limitText = useSheetLimitText();
  return (error, fallback) => {
    if (error instanceof ApiError) {
      const limit = error.code ? limitText(error.code, error.errorDetail) : null;
      if (limit !== null) return limit;
      switch (error.code) {
        // 1.9.0 P4 (#151): the hub was told to stop and refuses every print from then on. The sheet
        // and ASN routes answer it in the envelope (`hub_stopping`), the retry of a job as a
        // problem type (`hub-stopping`): one text for both, the same words as the tape prints.
        case "hub_stopping":
        case "hub-stopping":
          return t`The hub is restarting and takes no new print. Nothing was printed. Try again in a minute.`;
        case "sheet_busy":
          return t`A running job still uses this sheet. Try again when it has finished.`;
        case "sheet_not_found":
          return t`That sheet does not exist.`;
        case "sheet_discarded":
          return t`This sheet is discarded.`;
        case "sheet_reserved_for_asn":
          return t`This sheet is reserved for ASN labels and takes no other label.`;
        case "asn_label_qr_too_small":
          return t`This label's text is too long for a QR code the cell can hold at a size a scanner reads. Shorten the prefix or the marker, or choose a sheet type with larger cells.`;
        case "asn_label_text_too_long":
          return t`This label's text is too long to fit the cell in full. Shorten the prefix or the marker, or choose a sheet type with larger cells.`;
        // The ASN job (1.9.0 P4): the job checks everything before it reserves, so each of these
        // leaves no cell, no sheet and no number behind.
        // The retry of a failed ASN page (`POST /jobs/{id}/retry`): it asks Paperless about the
        // page's own numbers and holds them again with the cells, or leaves nothing behind.
        case "asn_number_taken":
          return t`A number of this page is held or assigned now, so the page cannot be printed again. Nothing was reserved.`;
        case "asn_series_changed":
          return t`The connection or the series of these labels was changed or removed after they were made, so the same labels cannot be printed again. Print a new page.`;
        case "asn_preview_stale":
          return t`This list is out of date: a number is taken, or the cells of the sheet changed since you looked. Look at the new list and print again.`;
        case "asn_previewed_invalid":
          return t`The list of numbers is not valid. Ask for a new preview.`;
        case "asn_reading":
          return t`The numbers of this series are still being read from Paperless. Try again in a moment.`;
        // The advice differs by what the job asked for: `mode` is the way of numbering, `fill`
        // the kind of job (`count`: a new sheet with a count, `complete`: a whole new sheet,
        // `use_up`: a started sheet). A job without a count is never told to print fewer labels.
        case "asn_series_exhausted":
          if (error.errorDetail?.mode === "continue") {
            return t`Nothing is left above the highest number of this series. If gaps are left below it, fill them instead. Otherwise widen the range of the series or use another series.`;
          }
          return t`This series has no free numbers left. Widen the range of the series or use another series.`;
        case "asn_series_short":
          if (error.errorDetail?.fill === "use_up") {
            return t`This series has fewer free numbers left than this sheet has free cells. Choose a sheet with fewer free cells, prepare a new sheet with a count, or widen the range of the series.`;
          }
          if (error.errorDetail?.fill === "complete") {
            return t`This series has fewer free numbers left than a whole sheet takes. Prepare a sheet with a count instead, or widen the range of the series.`;
          }
          return t`This series has fewer free numbers left than this job needs. Ask for fewer labels or widen the range of the series.`;
        case "asn_count_above_room": {
          const room = error.errorDetail?.room;
          if (room === 0) {
            return t`A sheet of this type has no free cell for a label. Choose a sheet type with more cells.`;
          }
          if (typeof room === "number") {
            return t`This sheet cannot take that many labels. Choose a smaller number (${room} at most) or a sheet type with more cells.`;
          }
          return t`This sheet cannot take that many labels. Choose a smaller number or a sheet type with more cells.`;
        }
        case "asn_sheet_full":
          return t`This sheet has no free cell left. Choose another sheet or prepare a new one. If you pressed twice, the first request is printing.`;
        case "asn_sheet_not_usable":
          return t`This sheet cannot take ASN labels. Choose an active ASN sheet of the chosen sheet type.`;
        case "printer_not_found":
          return t`That printer does not exist.`;
        case "printer_disabled":
          return t`This printer is switched off.`;
        case "printer-unavailable":
          return t`The print queue does not know this printer yet. Try again in a moment.`;
        // Held after a device swap: the sheet routes send it as the envelope, the calibration page as a problem type.
        case "printer-identity-mismatch":
          return t`This printer may be a different device now. An admin has to confirm it on the printer's page first.`;
        case "tray_unknown":
          return t`The printer does not report that tray.`;
        case "cells_taken":
          return t`One of those cells is already in use. The sheet shows the current state.`;
        case "cells_not_marked_by_hand":
          return t`Only cells that were marked by hand can be un-marked.`;
        case "cells_not_unconfirmed":
          return t`Those cells are no longer waiting for confirmation.`;
        case "unconfirmed_count_changed":
          return t`The unconfirmed cells changed. Check the list and try again.`;
        case "no_unconfirmed_cells":
          return t`No cell is waiting for confirmation any more.`;
        case "cell_out_of_range":
          return t`A marked cell is outside the sheet.`;
        case "id_placement_mismatch":
          return t`The sheet code cannot be printed this way right now. The sheet shows the current state.`;
        case "margin_id_does_not_fit":
          return t`The sheet code does not fit the margin of this sheet on this printer.`;
        case "ipp_unreachable":
          return t`The printer could not be reached.`;
        case "ipp_rejected":
        case "ipp_bad_response":
          return t`The printer did not accept the ID label.`;
      }
    }
    return archiveText(error, fallback);
  };
}
