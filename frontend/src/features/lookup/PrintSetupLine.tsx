// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { LayoutPicker } from "../layout/LayoutPicker";
import { HINT } from "../settings/controls";
import { useContentTypeLabel } from "./apps";
import { ContentTypeSelect } from "./ContentTypeSelect";
import type { LookupApp } from "./cart";
import { PrinterPicker } from "./PrinterPicker";
import type { PrintSetup } from "./usePrintSetup";

const CHANGE =
  "press inline-flex h-9 shrink-0 items-center justify-center rounded-r2 border border-line-strong bg-surface px-3 text-small font-bold text-ink hover:bg-sunken data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/**
 * The printer, layout and tape controls of an item page, for a page that prints on its own: the same `PrinterPicker`, the
 * same layout choice, the same QL arrangement. Nothing here is a copy; the item page builds the same parts around the
 * Kept and sheet cases only it has.
 */
export function PrintControls({ app, setup }: { app: LookupApp; setup: PrintSetup }) {
  const { layout, tapeMm } = setup;
  return (
    <div className="flex flex-col gap-4">
      <PrinterPicker printers={setup.usable} value={setup.printer?.id ?? null} onChange={setup.choose} loading={setup.loading} statuses={setup.statuses} />
      {/* A page printer takes its layout from the sheet it prints on, in the print inbox. */}
      {setup.pagePrinter ? null : (
        <>
          <ContentTypeSelect app={app} medium={setup.medium} value={setup.contentType} onChange={setup.setContentType} dropped={setup.pickWasDropped} />
          {layout.active && (
            <LayoutPicker orientation={layout.choice.orientation} preset={layout.choice.preset} onOrientation={layout.setOrientation} onPreset={layout.setPreset} widthMm={tapeMm} />
          )}
        </>
      )}
    </div>
  );
}

/**
 * One line that says where and how the labels of the page print (printer, loaded tape or roll, layout), and the button
 * that opens the controls to change it. When printing is not possible the line says why and what still works instead.
 * It is one setting for "Print N labels" and "Print a label for this location".
 */
export function PrintSetupLine({ app, setup, readOnly }: { app: LookupApp; setup: PrintSetup; readOnly: boolean }) {
  const { t } = useLingui();
  const contentLabel = useContentTypeLabel();
  const name = setup.printer?.name ?? "";

  const reason = readOnly
    ? t`Printing needs a print or admin key.`
    : setup.block === "loading"
      ? t`Looking for the printer…`
      : setup.block === "no-printer"
        ? t`No printer is set up, so labels can only be added to the print inbox.`
        : setup.block === "page-printer"
          ? t`${name} is a page printer: it prints onto sheets from the print inbox. Use “Add to print inbox”.`
          : setup.block === "roll"
            ? t`The roll in ${name} cannot be printed on yet. Choose another printer with “Change”.`
            : null;

  const mm = setup.tapeMm;
  const tape = setup.statusKnown && mm > 0 ? (setup.printer?.backend === "brother_ql" ? t`${mm} mm roll` : t`${mm} mm tape`) : null;
  const head = t`Prints on ${name}`;
  const rest = [tape, contentLabel(setup.contentType)].filter((part) => part !== null).join(" · ");
  // Printer, tape and layout stay in the line; what the hub last read of the printer is added after them, and it says
  // "when last checked": the reading can be old, so it claims no more than that.
  const warning = reason === null && setup.unreachable ? t`Not reachable when last checked. A print may be refused.` : null;
  const canChange = !readOnly && setup.block !== "loading" && setup.block !== "no-printer";

  return (
    <div className="flex items-center gap-2 px-3 pt-1">
      {/* A phone has room for two lines: the printer on the first (only a very long name is cut), tape and layout on the
          second, in full. From `sm` on it is one line. A reason wraps wherever it needs to: the way out must be readable. */}
      <p data-testid="print-line" className={`m-0 min-w-0 flex-1 text-small text-ink-2 sm:text-right ${reason ? "[overflow-wrap:anywhere]" : "sm:truncate"}`}>
        {reason ?? (
          <>
            <span className="block truncate sm:inline">{head}</span>
            <span className="hidden sm:inline"> · </span>
            <span className="block [overflow-wrap:anywhere] sm:inline">{rest}</span>
            {warning ? <span className="block font-bold text-ink [overflow-wrap:anywhere]">{warning}</span> : null}
          </>
        )}
      </p>
      <DialogTrigger>
        <Button className={CHANGE} aria-label={t`Change printer and layout`} isDisabled={!canChange} onPress={setup.refresh}>
          {t`Change`}
        </Button>
        <Popover
          placement="bottom end"
          className="w-[min(24rem,calc(100vw-2rem))] max-h-[min(34rem,calc(100dvh-7rem))] overflow-y-auto rounded-r2 border border-line-strong bg-surface p-4 shadow-lg origin-(--trigger-anchor-point) data-[entering]:animate-[fadein_140ms_cubic-bezier(0.23,1,0.32,1)]"
        >
          <Dialog aria-label={t`Printer and layout`} className="flex flex-col gap-4 outline-none">
            <PrintControls app={app} setup={setup} />
            <p className={`${HINT} m-0`}>{t`This applies to the selected assets and to the label of the location.`}</p>
          </Dialog>
        </Popover>
      </DialogTrigger>
    </div>
  );
}
