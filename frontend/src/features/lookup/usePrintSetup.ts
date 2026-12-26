// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useState } from "react";
import { tapeMmOfStatus, useLabelLayout } from "../layout/ql";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { unsupportedRoll } from "../printers/roll";
import { contentTypesFor, defaultContentTypeFor } from "./apps";
import type { ContentType, LookupApp } from "./cart";
import { usePrinterChoice } from "./PrinterPicker";

/** Why this page cannot print on its own (the labels can still be added to the print inbox). */
export type PrintBlock = "loading" | "no-printer" | "page-printer" | "roll";

/**
 * Where and how a list page prints, as an item page decides it: the printer chosen last time (a per-browser convenience,
 * else the first enabled one), the layout that item page would start with for it, and a person's own pick of either. One
 * setting for every label of the page, so it lives above the list and survives a change of page or switch.
 *
 * A page printer prints onto sheets from the print inbox, so a list page does not print there; a roll the hub cannot
 * print on is passed over like on the item page. `block` says which of these applies.
 */
export function usePrintSetup(app: LookupApp) {
  const printers = usePrinters();
  const enabled = (printers.data ?? []).filter((p) => p.enabled);
  const statuses = usePrinterStatuses(enabled);
  const { usable, selected, choose } = usePrinterChoice(printers.data, statuses);
  const pagePrinter = selected?.backend === "ipp";
  // Read again whenever the window is entered (the item page gets the same through the event stream): a tape or a printer
  // that changed while the page was open must not stay on the line.
  const status = usePrinterStatus(selected?.id ?? "", !!selected && !pagePrinter, { staleTime: 0 });
  const unreachable = !!selected && !pagePrinter && (status.isError || status.data?.online === false);
  const tapeMm = tapeMmOfStatus(selected ? status.data : null);
  const layout = useLabelLayout(selected, tapeMm);
  const medium = { backend: selected?.backend, tapeMm, hasSwatch: false };
  // The user's own pick stays; a pick the tape does not carry falls back to the start layout, and the control says so (#493).
  const [picked, setPicked] = useState<ContentType | null>(null);
  const pickWasDropped = picked !== null && !contentTypesFor(app, medium).includes(picked);
  const contentType: ContentType = picked !== null && !pickWasDropped ? picked : defaultContentTypeFor(app, medium);
  const block: PrintBlock | null = printers.isPending
    ? "loading"
    : !selected
      ? "no-printer"
      : pagePrinter
        ? "page-printer"
        : unsupportedRoll(status.data) !== null
          ? "roll"
          : null;
  return {
    loading: printers.isPending,
    usable,
    statuses,
    printer: selected,
    choose,
    block,
    unreachable,
    // Not a second read while one is under way: opening and closing Change quickly must not restart it each time.
    refresh: () => void status.refetch({ cancelRefetch: false }),
    /** The tape comes from a reading of the printer; without one the line does not name a tape. */
    statusKnown: status.data !== undefined,
    pagePrinter,
    medium,
    tapeMm,
    contentType,
    setContentType: setPicked,
    pickWasDropped,
    layout,
  };
}

export type PrintSetup = ReturnType<typeof usePrintSetup>;
