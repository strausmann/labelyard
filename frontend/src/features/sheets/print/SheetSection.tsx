// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { useSession } from "../../../app/session";
import { cellsTaken, insufficientCells, planChanged, queuedJobs } from "../../../api/errorDetail";
import { FIELD, PRIMARY_BUTTON } from "../../../shell/SignIn";
import { useInboxErrorText } from "../../inbox/errors";
import { clampCopies, MAX_COPIES, useCart, type CartItem } from "../../lookup/cart";
import { ApiError } from "../../../api/client";
import { type Printer } from "../../printers/api";
import { usePrinterWaiting } from "../../printers/flags";
import { describePrinter } from "../../printers/model";
import { ReasonLine } from "../../printers/PageStatus";
import { HINT } from "../../settings/controls";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../../ui";
import { usePrintSheets, useSheetPreview, type SheetPrintRequest, type SheetPrintResponse } from "../api";
import { CapacityAlert } from "./CapacityAlert";
import { plannedCellsText } from "./plannedCells";
import { usePrintDialogErrorText } from "./errors";
import {
  expandItems,
  cartLink,
  MAX_ITEMS,
  isCartLine,
  placementFor,
  type PrintLine,
  type PlacementIn,
} from "./plan";
import { lastType } from "./lastType";
import { PartialResult, PrintResult } from "./PrintResult";
import { PrinterRow, printerWaits } from "./PrinterRow";
import { SheetChoiceFields, toggleCell, useSheetChoice } from "./SheetChoice";
import { SheetPreview, ZoomToggle } from "./SheetPreview";
import { useDebounced } from "./useDebounced";

export interface SheetSectionProps {
  /** The cart lines (or the one item of an item view, or a cell printed again); every copy becomes a label. */
  items: readonly PrintLine[];
  printer: Printer;
  /** A sheet code from `/inbox?sheet=<code>` (`/cart` redirects there). */
  preselectedSheet?: string | undefined;
  /** A tray key from `/inbox?tray=<key>`; used while the printer has that tray and nothing else was chosen. */
  preselectedTray?: string | undefined;
  /** The item view: offers "Add to print inbox" beside the print button, to collect the item for one sheet run. */
  addToCart?: boolean;
  /**
   * Called once the hub accepted the print (202), with the lines this print took (a snapshot from the press,
   * including lines whose pages an earlier partial print already queued). The caller removes exactly those.
   */
  onAccepted?: (submitted: CartItem[]) => void;
  /**
   * Called when only some pages were queued (`502 print_interrupted`), with the copies those pages took: one entry
   * per line that lost copies, `copies` being the number queued. The caller takes exactly those out of the cart, so
   * the cart itself is what is left. Without it (the item view has no cart) the section keeps the rest by index.
   */
  onQueued?: (queued: CartItem[]) => void;
  /**
   * The item view: the number of labels of its one item, shown and edited in this section. The caller owns the number
   * (its Copies field is the same state); only when both `count` and `onCountChange` are given does the field appear.
   * The cart, whose lines carry their own copies, passes neither.
   */
  count?: number;
  onCountChange?: (n: number) => void;
}

/** A worst-case preview takes seconds to render on the server, so it is asked for only once the choices have settled. */
const PREVIEW_DEBOUNCE_MS = 400;

/** Stands in for the request while there is none: the query is off then and never sends it. */
const NO_REQUEST: SheetPrintRequest = { items: [], placements: [] };

type PrintedPages = SheetPrintResponse["pages"];

type Changed = { kind: "plan"; sheets: string[] } | { kind: "cells"; sheet: string };

/**
 * The sheet branch of the print dialog (a page printer): which sheet, which cells, what the page
 * will look like, and the print. The preview is the server's: the print sends back what the preview
 * promised (`expected_cells`), and a changed plan is shown again and confirmed again.
 */
export function SheetSection({ items, printer, preselectedSheet, preselectedTray, addToCart, onAccepted, onQueued, count, onCountChange }: SheetSectionProps) {
  const { t } = useLingui();
  const print = usePrintSheets(printer.id);
  const cart = useCart();

  // After a partial print only the items whose pages were not queued are previewed and printed. With a cart the
  // queued copies leave the cart, so the cart is the rest and nothing else is remembered; only the item view,
  // which has no cart, keeps the indices of the rest.
  const allItems = expandItems(items);
  const itemsKey = JSON.stringify(items.map((i) => [isCartLine(i) ? i.app : "raw", i.id, i.content_type, i.copies]));
  const [leftover, setLeftover] = useState<{ key: string; indices: number[] } | null>(null);
  const activeIdx = leftover && leftover.key === itemsKey ? leftover.indices : allItems.map((_, i) => i);
  // #277: one run prints one sheet, so the cart is not limited: the first `MAX_ITEMS` labels go in the request,
  // the server takes as many as the sheet holds, and everything else stays for the next run.
  const sentIdx = activeIdx.slice(0, MAX_ITEMS);
  const needed = activeIdx.length;
  const choice = useSheetChoice({ printer, needed, preselectedSheet, preselectedTray, onReset: () => forget() });
  const { status, typeKey, usable, target, sheetCode, fillMode, fill, chosen, skipped, setCellState, trays, tray, chosenReady } = choice;

  // The sheet and type the item was added to the cart for; the status line holds only while they are still the choice.
  const [addedFor, setAddedFor] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const inboxErrorText = useInboxErrorText();
  const [override, setOverride] = useState<{ key: string; placements: PlacementIn[] } | null>(null);
  const [zoom, setZoom] = useState<1 | 2>(1);
  const [changed, setChanged] = useState<Changed | null>(null);
  const [result, setResult] = useState<PrintedPages | null>(null);
  // Labels the last printed sheet did not take (#277): they stay for the next run.
  const [rest, setRest] = useState<number | null>(null);
  const [partial, setPartial] = useState<{ jobIds: string[]; queued: number; left: number; words: string | null } | null>(null);

  // --- the request ---
  const planKey = JSON.stringify([target, typeKey, fill, needed]);
  const activeOverride = override && override.key === planKey ? override : null;
  const request: SheetPrintRequest | null =
    !target || !typeKey || needed === 0 || !chosenReady
      ? null
      : {
          items: sentIdx.map((i) => allItems[i]!),
          placements: activeOverride?.placements ?? [placementFor(target, typeKey, fill)],
          ...(tray ? { tray: tray.key } : {}),
        };
  const settled = useDebounced(request, PREVIEW_DEBOUNCE_MS);
  const preview = useSheetPreview(printer.id, settled.value ?? NO_REQUEST, settled.value !== null);
  // What the print may rely on is only a preview of the very request that is current; what is shown may be the one before it, dimmed.
  const previewData = settled.value && !preview.isPlaceholderData ? preview.data : undefined;
  const shownData = settled.value ? preview.data : undefined;

  // --- words ---
  const lineOf = (index: number): PrintLine | undefined => {
    let rest = activeIdx[index] ?? index;
    for (const line of items) {
      if (rest < line.copies) return line;
      rest -= line.copies;
    }
    return undefined;
  };
  const itemName = (index: number) => lineOf(index)?.name ?? t`An item`;
  const errorText = usePrintDialogErrorText(itemName);
  const session = useSession();
  const waitingOf = usePrinterWaiting();
  const view = describePrinter(printer, status.data, false, waitingOf(printer.id, status.data));
  const waits = printerWaits(view.kind);

  // --- reactions ---
  const forget = () => {
    setChanged(null);
    setOverride(null);
    // An error or a partial result belongs to the choices that were made; the result of a finished print stays.
    print.reset();
  };
  const addKey = JSON.stringify([target, typeKey]);
  const added = addedFor === addKey;
  const addItemsToCart = () => {
    // A raw label (a cell printed again) never goes into the cart: the cart holds integration items only.
    setAddError(null);
    setAddedFor(null);
    void Promise.allSettled(items.filter(isCartLine).map((item) => cart.add(item))).then((results) => {
      const failed = results.find((r): r is PromiseRejectedResult => r.status === "rejected");
      // Lines that were stored are in the inbox for this sheet type, whatever happened to the others.
      if (typeKey && results.some((r) => r.status === "fulfilled")) lastType.set(printer.id, typeKey);
      if (failed) {
        setAddError(inboxErrorText(failed.reason));
        return;
      }
      setAddedFor(addKey);
    });
  };

  // A refusal answers the request it was asked for. While the debounce still holds the request before (a sheet was just
  // picked), the refusal on screen is about the sheet before: shown under the new sheet's name it offered that sheet's
  // alternatives, and a press on one was lost when the new request replaced the alert under it. Shown again once asked.
  const previewError = settled.pending ? null : preview.error;
  // #339: one preview per key at a time. The query asks again on its own (`previewRetry`); until then the wait is said in words.
  const previewWait = !previewError && preview.isFetching && preview.failureReason instanceof ApiError && preview.failureReason.code === "too-many-previews";
  const insufficient = insufficientCells(previewError);
  const otherSheets = usable.filter((s) => s.code !== sheetCode);

  function submit() {
    if (!settled.value || !previewData) return;
    const sent = settled.value;
    const planned = previewData;
    // The lines of this press: items another tab adds while the request runs are not among them.
    const submitted = [...items];
    setResult(null);
    setRest(null);
    setPartial(null);
    // Per line: how many of its expanded items are in `done` (a line is `copies` consecutive items).
    const linesOf = (done: ReadonlySet<number>): CartItem[] => {
      const lines: CartItem[] = [];
      let offset = 0;
      for (const line of submitted) {
        let count = 0;
        for (let k = offset; k < offset + line.copies; k++) if (done.has(k)) count++;
        // Only cart lines leave the cart; a raw line (a cell printed again) was never in it.
        if (count > 0 && isCartLine(line)) lines.push({ ...line, copies: count });
        offset += line.copies;
      }
      return lines;
    };
    print.mutateAsync({ ...sent, expected_cells: planned.expected_cells }).then(
      (response) => {
        // Not a per-call callback: those are dropped when the page is left while the request runs.
        setChanged(null);
        setResult(response.pages);
        const left = activeIdx.length - response.placed;
        setRest(left > 0 ? left : null);
        if (left <= 0) {
          onAccepted?.(submitted.filter(isCartLine));
          return;
        }
        // #277: the sheet took the first `placed` labels; only those leave the cart, the rest is the next run.
        const placed = new Set(activeIdx.slice(0, response.placed));
        if (onQueued) onQueued(linesOf(placed));
        else setLeftover({ key: itemsKey, indices: activeIdx.filter((i) => !placed.has(i)) });
      },
      (error: unknown) => {
        // Pages are queued in plan order: the first k pages are the ones that will print.
        const jobs = queuedJobs(error);
        if (jobs) {
          const done = new Set(
            planned.pages
              .slice(0, jobs.length)
              .flatMap((page) => page.cells.filter((c) => c.state === "new" && c.item_index !== null).map((c) => activeIdx[c.item_index!]!)),
          );
          const rest = activeIdx.filter((i) => !done.has(i));
          if (onQueued) {
            onQueued(linesOf(done));
          } else {
            setLeftover({ key: itemsKey, indices: rest });
          }
          setPartial({ jobIds: jobs, queued: done.size, left: rest.length, words: error instanceof ApiError && error.code !== "print_interrupted" ? errorText(error) : null });
          return;
        }
        // The plan moved under us: the preview is asked again (the print invalidates it) and the next press is the second confirmation.
        const plan = planChanged(error);
        if (plan) setChanged({ kind: "plan", sheets: [...new Set(plan.plan.map((p) => p.sheet))] });
        else if (cellsTaken(error)) setChanged({ kind: "cells", sheet: sheetCode ?? "" });
      },
    );
  }

  const printError = print.error;
  const changedSheet = changed?.kind === "cells" ? changed.sheet : "";
  const changedSheets = changed?.kind === "plan" ? changed.sheets.map((c) => (c === "new" ? t`a new sheet` : c)).join(", ") : "";
  const changeNote = !changed
    ? null
    : changed.kind === "cells"
      ? changedSheet
        ? t`Another computer used cells on ${changedSheet} while you were looking. Check the new plan, then confirm.`
        : t`Another computer used some of the cells while you were looking. Check the new plan, then confirm.`
      : t`Another computer changed ${changedSheets} while you were looking. Check the new plan, then confirm.`;
  // The states below are set a moment after the error arrives; their errors are never shown as plain words in between.
  const handled = !!queuedJobs(printError) || !!planChanged(printError) || !!cellsTaken(printError);
  const showPrintError = print.isError && !partial && !changed && !handled;
  const busy = print.isPending || preview.isFetching || settled.pending || preview.isPlaceholderData;
  // A read key sees the preview but may not print: say so before the press, not with a 403 after it.
  const readOnly = session.scope === "read";
  const canPrint = !!previewData && !preview.isError && !busy && needed > 0 && !readOnly;
  // #277: the sheet takes the first labels; the rest stays (in the cart, or for the next run of the item view).
  const fitPlaced = shownData?.placed ?? 0;
  const inCart = onAccepted !== undefined;
  const fitNote =
    shownData && !insufficient && fitPlaced < needed
      ? inCart
        ? t`${fitPlaced} of ${needed} labels fit on this sheet. The rest stays in the print inbox.`
        : t`${fitPlaced} of ${needed} labels fit on this sheet. The rest can go onto the next sheet.`
      : null;
  const restNote =
    rest === null
      ? null
      : inCart
        ? plural(rest, { one: "# label did not fit on the sheet and stays in the print inbox for the next sheet.", other: "# labels did not fit on the sheet and stay in the print inbox for the next sheet." })
        : plural(rest, { one: "# label did not fit on the sheet. The preview below plans it on the next one.", other: "# labels did not fit on the sheet. The preview below plans them on the next one." });
  const buttonText = changed ? t`Print with the new plan` : waits ? t`Add to print queue` : t`Print onto sheet`;

  // Where the labels go, in words: "5 labels → cells 2–6 on L4736-0001" (one line per sheet).
  const planned =
    onCountChange && count !== undefined && shownData && !insufficient
      ? shownData.pages
          .map((p) => ({ sheet: p.sheet_code ?? t`a new sheet`, cells: p.cells.filter((c) => c.state === "new").map((c) => c.cell) }))
          .filter((p) => p.cells.length > 0)
      : [];
  const plannedTexts = plannedCellsText(planned);

  const idleNote = needed === 0 && !result && !partial ? t`There is nothing to print yet.` : null;

  return (
    <section aria-labelledby="sheet-section-h" className={`${PANEL} flex min-w-0 flex-col gap-5`}>
      <h2 id="sheet-section-h" className={SECTION_HEADING}>{t`Print onto a sheet`}</h2>

      <PrinterRow printer={printer} status={status.data} />
      {waits && (
        <div role="alert" className="flex flex-col gap-1 rounded-r2 border border-warn bg-sunken p-3">
          <span>{t`The printer is not ready. The pages go into the print queue and print when it is ready again.`}</span>
          <ReasonLine reasons={view.reasons} />
        </div>
      )}

      {needed > 0 && (
        <>
          {onCountChange && count !== undefined && (
            <div className="flex flex-col gap-1.5">
              <label className="flex flex-col gap-1.5">
                <span className="font-bold">{t`Number of labels`}</span>
                <input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={MAX_COPIES}
                  value={count}
                  className={`${FIELD} code w-24 scroll-mb-24`}
                  onChange={(e) => onCountChange(clampCopies(Number(e.target.value)))}
                />
              </label>
              {planned.map((p, i) => {
                const cells = plannedTexts[i]!.cells;
                const sheet = p.sheet;
                return (
                  <p key={`${i}-${sheet}`} role="status" className="m-0 text-ink-2 tabular-nums [overflow-wrap:anywhere]">
                    {plural(p.cells.length, { one: `# label → cells ${cells} on ${sheet}`, other: `# labels → cells ${cells} on ${sheet}` })}
                  </p>
                );
              })}
            </div>
          )}
          <SheetChoiceFields choice={choice} needed={needed} />
        </>
      )}

      {idleNote && <p className="text-ink-2">{idleNote}</p>}

      {request && (
        <section aria-labelledby="sheet-preview-h" className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="sheet-preview-h" className="font-bold">{t`Preview`}</h3>
            {/* On a phone the skip view of one page already is the tap-size view: a 200 % switch would promise more than it does. */}
            {shownData && <ZoomToggle zoom={zoom} onChange={setZoom} className={shownData.pages.length === 1 && sheetCode && fillMode === "first_free" && !activeOverride ? "max-sm:hidden" : ""} />}
          </div>
          {insufficient && target && typeKey ? (
            <CapacityAlert
              needed={needed}
              capacity={insufficient.capacity}
              target={target}
              typeKey={typeKey}
              fill={fill}
              others={otherSheets}
              onChoose={(picked) => {
                // A sheet with room replaces the target (one sheet per run, #277).
                if (picked.target) choice.chooseTarget(picked.target);
                else setOverride({ key: planKey, placements: picked.placements });
              }}
            />
          ) : previewError ? (
            <div className="flex flex-wrap items-center gap-3">
              <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">{errorText(previewError)}</p>
              {previewError instanceof ApiError && previewError.code === "too-many-previews" && (
                <Button className={SECONDARY_BUTTON} aria-label={t`Try again: preview`} onPress={() => void preview.refetch()}>
                  {t`Try again`}
                </Button>
              )}
            </div>
          ) : null}
          {fitNote && <p role="status" className="font-bold [overflow-wrap:anywhere]">{fitNote}</p>}
          {busy && !previewError && (
            <p role="status" className="text-ink-2 [overflow-wrap:anywhere]">
              {previewWait ? t`Too many previews at once. The preview updates in a moment.` : shownData ? t`Updating the preview…` : t`Drawing the sheet…`}
            </p>
          )}
          {shownData && !insufficient && (
            <div aria-busy={busy} className={busy ? "opacity-60 transition-opacity duration-150" : "transition-opacity duration-150"}>
              <SheetPreview
                data={shownData}
                itemName={itemName}
                zoom={zoom}
                skipped={skipped}
                onToggleSkip={sheetCode && fillMode === "first_free" && !activeOverride ? (cell) => { setCellState({ sheet: sheetCode, chosen, skipped: toggleCell(skipped, cell) }); forget(); } : undefined}
              />
            </div>
          )}
        </section>
      )}

      {changeNote && <p role="alert" className="font-bold [overflow-wrap:anywhere]">{changeNote}</p>}
      {partial && <PartialResult jobIds={partial.jobIds} queued={partial.queued} left={partial.left} inCart={onAccepted !== undefined} words={partial.words} />}
      {showPrintError && <p role="alert" className="[overflow-wrap:anywhere]">{errorText(printError)}</p>}
      {result && <PrintResult pages={result} printerId={printer.id} />}
      {result && restNote && <p role="status" className="font-bold">{restNote}</p>}

      {needed > 0 && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            <Button className={`${PRIMARY_BUTTON} max-sm:w-full`} isDisabled={!canPrint} onPress={submit}>
              {buttonText}
            </Button>
            {addToCart && (
              <Button className={`${SECONDARY_BUTTON} max-sm:w-full`} aria-describedby="sheet-section-h" isDisabled={!target} onPress={addItemsToCart}>
                {t`Add to print inbox`}
              </Button>
            )}
          </div>
          {addToCart && addError !== null && <p role="alert" className="m-0 font-bold text-bad">{addError}</p>}
          {addToCart && added && (
            <p role="status" className="m-0">
              {t`Added to the print inbox.`}{" "}
              <Link {...cartLink(target, tray?.key ?? null, trays.length)} className="text-link underline underline-offset-2">
                {t`Open print inbox`}
              </Link>
            </p>
          )}
          {readOnly && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
        </div>
      )}
    </section>
  );
}
