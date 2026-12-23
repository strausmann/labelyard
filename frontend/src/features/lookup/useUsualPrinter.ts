// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { tapeMmOfStatus, useLabelLayout } from "../layout/ql";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { unsupportedRoll } from "../printers/roll";
import { defaultContentTypeFor } from "./apps";
import type { ContentType, LookupApp } from "./cart";
import { usePrinterChoice } from "./PrinterPicker";

/** Why this page cannot print on its own (the labels can still be added to the print inbox). */
export type PrintBlock = "loading" | "no-printer" | "page-printer" | "roll";

/**
 * The printer a page without a picker prints on: the one chosen last time on an item page (else the first enabled one),
 * with the layout that item page would start with for it. A page printer prints onto sheets from the print inbox, so a
 * list page does not print there; a roll the hub cannot print on is passed over like on the item page.
 */
export function useUsualPrinter(app: LookupApp) {
  const printers = usePrinters();
  const enabled = (printers.data ?? []).filter((p) => p.enabled);
  const statuses = usePrinterStatuses(enabled);
  const { selected } = usePrinterChoice(printers.data, statuses);
  const pagePrinter = selected?.backend === "ipp";
  const status = usePrinterStatus(selected?.id ?? "", !!selected && !pagePrinter);
  const tapeMm = tapeMmOfStatus(selected ? status.data : null);
  const layout = useLabelLayout(selected, tapeMm);
  const contentType: ContentType = defaultContentTypeFor(app, { backend: selected?.backend, tapeMm, hasSwatch: false });
  const block: PrintBlock | null = printers.isPending
    ? "loading"
    : !selected
      ? "no-printer"
      : pagePrinter
        ? "page-printer"
        : unsupportedRoll(status.data) !== null
          ? "roll"
          : null;
  return { printer: selected, block, contentType, layout: layout.options };
}
