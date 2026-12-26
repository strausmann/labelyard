// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { cellsTaken, planChanged, queuedJobs } from "../../api/errorDetail";
import { useSession } from "../../app/session";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { useAppName, useContentTypeLabel, useIsLookupApp } from "../lookup/apps";
import type { ContentType } from "../lookup/cart";
import type { Printer } from "../printers/api";
import { usePrinterWaiting } from "../printers/flags";
import { describePrinter } from "../printers/model";
import { ReasonLine } from "../printers/PageStatus";
import { HINT } from "../settings/controls";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { usePrintDialogErrorText } from "../sheets/print/errors";
import { placementFor } from "../sheets/print/plan";
import { PrinterRow, printerWaits } from "../sheets/print/PrinterRow";
import { PrintResult } from "../sheets/print/PrintResult";
import { SheetChoiceFields, toggleCell, useSheetChoice } from "../sheets/print/SheetChoice";
import { SheetPreview, ZoomToggle } from "../sheets/print/SheetPreview";
import { useDebounced } from "../sheets/print/useDebounced";
import { ACTION_BAR_CLASS } from "./actionBar";
import { NO_SHEET_REQUEST, useInboxSheetPreview, usePrintInboxSheet, type InboxLine, type InboxSheetPrintResponse, type InboxSheetRequest } from "./api";
import { useIsWide } from "./useIsWide";
import { refOf } from "./refOf";
import { candidatesOf } from "../../api/errorDetail";
import { CandidateList } from "../lookup/CandidateList";

/** A worst-case preview takes seconds to render on the server, so it is asked for only once the choices have settled. */
const PREVIEW_DEBOUNCE_MS = 400;
/** The phone shows this many rows of the cell list until "Show all" is pressed. */
const PHONE_ROWS = 3;
/** The server's limit of lines in one request. */
export const MAX_SHEET_LINES = 500;

type Changed = { kind: "plan"; sheets: string[] } | { kind: "cells"; sheet: string };

export interface InboxSheetSectionProps {
  /** The selected label lines of this device, in the order of the list. */
  lines: readonly InboxLine[];
  /** The device's selection: how many lines are ticked, and a way to untick all (the phone's bar shows both). */
  selection: { count: number; clear: () => void };
  printer: Printer;
  /** A sheet code from `/inbox?sheet=<code>`. */
  preselectedSheet?: string | undefined;
  /** A tray key from `/inbox?tray=<key>`. */
  preselectedTray?: string | undefined;
  /** Called once the hub accepted (part of) a print: the inbox may be empty then, and the page keeps this section to show the result. */
  onPrinted?: () => void;
  /** Tells the page which sheet type this section works with (null: none known), for pictures that need one cell. */
  onSheetType?: (typeKey: string | null) => void;
  /** How many lines one request takes (the server's limit); a prop so a test can reach it with a handful of rows. */
  maxLines?: number;
}

/**
 * The sheet branch of the print inbox (a page printer): the selected lines placed onto one sheet, drawn by the hub. The
 * preview is rebuilt, debounced, when the selection or a line changes; the print sends back what the preview promised
 * (`expected_cells`), and a changed plan is shown again and confirmed again. Only what was printed leaves the inbox.
 */
export function InboxSheetSection({ lines, selection, printer, preselectedSheet, preselectedTray, onPrinted, onSheetType, maxLines = MAX_SHEET_LINES }: InboxSheetSectionProps) {
  const { t } = useLingui();
  const wide = useIsWide();
  const session = useSession();
  const print = usePrintInboxSheet(printer.id);
  // One request takes at most maxLines lines: the rest stays selected and waits for the next sheet.
  const sentLines = useMemo(() => lines.slice(0, maxLines), [lines, maxLines]);
  const needed = useMemo(() => sentLines.reduce((sum, l) => sum + l.copies, 0), [sentLines]);

  const [zoom, setZoom] = useState<1 | 2>(1);
  const [changed, setChanged] = useState<Changed | null>(null);
  const [result, setResult] = useState<InboxSheetPrintResponse | null>(null);
  const [partialJobs, setPartialJobs] = useState<string[] | null>(null);
  // The cell the page points at: pointer and focus on a list row or a cell (`active`, a hint only), a tap on a row or
  // focus or a tap on a cell (`pinned`, the current one; it ends with the plan it was made on).
  const [active, setActive] = useState<number | null>(null);
  const [pinned, setPinned] = useState<{ cell: number; key: string } | null>(null);
  const [expanded, setExpanded] = useState(false);

  const forget = () => {
    setChanged(null);
    setPartialJobs(null);
    print.reset();
  };
  const choice = useSheetChoice({ printer, needed, preselectedSheet, preselectedTray, onReset: forget });
  const { status, typeKey, typeName, target, sheetCode, fillMode, fill, chosen, skipped, setCellState, tray, chosenReady } = choice;
  useEffect(() => {
    onSheetType?.(typeKey);
  }, [onSheetType, typeKey]);

  // --- the request ---
  const request: InboxSheetRequest | null =
    !target || !typeKey || needed === 0 || !chosenReady
      ? null
      : {
          items: sentLines.map(({ id, version }) => ({ id, version })),
          placements: [placementFor(target, typeKey, fill)],
          tray: tray?.key ?? null,
          expected_cells: null,
        };
  const requestKey = JSON.stringify(request);
  const pinnedCell = pinned && pinned.key === requestKey ? pinned.cell : null;
  // A pinned cell stays ringed until it is dropped: Escape, or a press anywhere but on a row or a cell (those pin).
  useEffect(() => {
    if (pinnedCell === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPinned(null);
    };
    const onPress = (e: PointerEvent) => {
      if (!(e.target as Element | null)?.closest?.("[data-cell-row], [data-cell]")) setPinned(null);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPress);
    };
  }, [pinnedCell]);
  const settled = useDebounced(request, PREVIEW_DEBOUNCE_MS);
  const preview = useInboxSheetPreview(printer.id, settled.value ?? NO_SHEET_REQUEST, settled.value !== null);
  // What the print may rely on is only a preview of the very request that is current; what is shown may be the one before it, dimmed.
  const previewData = settled.value && !preview.isPlaceholderData ? preview.data : undefined;
  const shownData = settled.value ? preview.data : undefined;

  // --- words ---
  const appName = useAppName();
  const isLookupApp = useIsLookupApp();
  const layoutName = useContentTypeLabel();
  const byId = useMemo(() => new Map(lines.map((l) => [l.id, l])), [lines]);
  const capped = lines.length - sentLines.length;
  const nameOf = (line: InboxLine | undefined, source?: string, title?: string | null) => {
    const app = source ?? line?.source_app ?? "";
    const label = isLookupApp(app) ? appName(app) : app;
    const name = title ?? line?.title ?? line?.snapshot?.title ?? (line ? refOf(line) : null) ?? t`An item`;
    return label ? `${label} · ${name}` : name;
  };
  const itemName = (index: number) => {
    const entry = shownData?.item_map.find((e) => e.index === index);
    return nameOf(entry && byId.get(entry.inbox_item_id), entry?.source_app, entry?.title);
  };
  const errorText = usePrintDialogErrorText(itemName);
  const printErrorText = (error: unknown): string => {
    if (error instanceof ApiError) {
      if (error.code === "inbox_item_printing") return t`Another device is printing some of these lines right now. Wait a moment, then try again.`;
      if (error.code === "inbox_item_changed" || error.code === "inbox_changed") return t`Another device changed the print inbox first. It was reloaded; check the preview and try again.`;
      if (error.code === "inbox_item_not_found") return t`A line is no longer in the print inbox. It was reloaded; check the preview and try again.`;
      if (error.code === "nothing_printable") return t`None of the selected labels can be printed onto this sheet type. Choose another sheet type or other lines.`;
    }
    return errorText(error);
  };

  const waitingOf = usePrinterWaiting();
  const view = describePrinter(printer, status.data, false, waitingOf(printer.id, status.data));
  const waits = printerWaits(view.kind);

  const previewError = settled.pending ? null : preview.error;
  const previewWait = !previewError && preview.isFetching && preview.failureReason instanceof ApiError && preview.failureReason.code === "too-many-previews";

  function submit() {
    if (!settled.value || !previewData) return;
    const sent = settled.value;
    setResult(null);
    setPartialJobs(null);
    print.mutateAsync({ ...sent, expected_cells: previewData.expected_cells }).then(
      (response) => {
        // Not a per-call callback: those are dropped when the page is left while the request runs.
        setChanged(null);
        setResult(response);
        onPrinted?.();
      },
      (error: unknown) => {
        // Pages are queued in plan order: the pages that were queued print, and the hub took their lines out.
        const jobs = queuedJobs(error);
        if (jobs) {
          setPartialJobs(jobs);
          onPrinted?.();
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
  const handled = !!queuedJobs(printError) || !!planChanged(printError) || !!cellsTaken(printError);
  const showPrintError = print.isError && !partialJobs && !changed && !handled;
  const busy = print.isPending || preview.isFetching || settled.pending || preview.isPlaceholderData;
  // A read key sees the preview but may not print: say so before the press, not with a 403 after it.
  const readOnly = session.scope === "read";

  // --- what the plan says about the lines ---
  const placed = shownData?.placed ?? 0;
  const waiting = shownData?.remaining ?? 0;
  const notPrintable = shownData?.not_printable ?? [];
  const cannot = notPrintable.reduce((sum, n) => sum + (byId.get(n.inbox_item_id)?.copies ?? 1), 0);
  const fallbackIds = new Set((shownData?.data_sources ?? []).filter((d) => d.data_source === "snapshot_fallback").map((d) => d.item_id));
  const canPrint = !!previewData && !preview.isError && !busy && placed > 0 && !readOnly;
  const where = shownData?.pages[0]?.sheet_code ?? t`a new sheet`;
  // The button names the sheet in full; a phone shows the shorter count (the name stays whole for assistive technology).
  const counted = !changed && shownData && placed > 0;
  const printText = changed
    ? t`Print with the new plan`
    : counted
      ? plural(needed, { one: `Print ${placed} of # label onto ${where}`, other: `Print ${placed} of # labels onto ${where}` })
      : waits
        ? t`Add to print queue`
        : t`Print onto sheet`;
  const printShort = counted ? plural(needed, { one: `Print ${placed} of # label`, other: `Print ${placed} of # labels` }) : printText;
  const fitNote =
    shownData && (waiting > 0 || cannot > 0)
      ? [
          plural(needed, { one: `# label is selected. ${placed} fit on this sheet.`, other: `# labels are selected. ${placed} fit on this sheet.` }),
          waiting > 0 ? plural(waiting, { one: "# waits for the next sheet and stays selected.", other: "# wait for the next sheet and stay selected." }) : "",
          cannot > 0 ? plural(cannot, { one: "# cannot print on this sheet type.", other: "# cannot print on this sheet type." }) : "",
        ]
          .filter(Boolean)
          .join(" ")
      : null;
  const fallbackLabels = [...fallbackIds].reduce((sum, id) => sum + (byId.get(id)?.copies ?? 1), 0);
  const fallbackNote =
    fallbackLabels > 0
      ? plural(fallbackLabels, {
          one: "The source did not answer. # label prints from its stored data, marked “snapshot”.",
          other: "The source did not answer. # labels print from their stored data, marked “snapshot”.",
        })
      : null;
  const reasonText = (id: string, reason: string): string => {
    if (reason === "content_type_not_supported") {
      const stored = byId.get(id)?.layout;
      const layout = stored?.kind === "content_type" ? layoutName(stored.content_type as ContentType) : null;
      return layout ? t`The layout “${layout}” is not available on sheet type ${typeName}.` : t`This layout is not available on sheet type ${typeName}.`;
    }
    if (reason === "unavailable") return t`The app did not answer, so the current data could not be read.`;
    if (reason === "app-lookup-ambiguous") return t`Several entries in the app have this code. Rename one of them there.`;
    if (reason === "app-lookup-too-broad") return t`The code is too short for the app to tell its entries apart.`;
    if (reason === "image_print_not_available") return t`Images cannot be printed onto sheets yet.`;
    return t`This label cannot be printed here.`;
  };

  const printButton = (
    <Button className={`${PRIMARY_BUTTON} h-auto min-h-11 min-w-0 py-1.5 max-sm:flex-1`} isDisabled={!canPrint} onPress={submit} aria-label={printText}>
      <span className="max-sm:hidden">{printText}</span>
      <span aria-hidden="true" className="sm:hidden">{printShort}</span>
    </Button>
  );
  const clear =
    selection.count > 0 ? (
      <button type="button" className="min-h-11 px-1 text-small font-bold text-link underline underline-offset-2" onClick={selection.clear}>
        {t`Clear selection`}
      </button>
    ) : null;
  const showBar = !wide && !readOnly && needed > 0;

  /** Beside the picture: which cell holds which item, the lines of the next sheet and the ones that cannot print here. */
  const aside = (index: number): ReactNode => {
    if (index !== 0 || !shownData) return null;
    const page = shownData.pages[0];
    if (!page) return null;
    const fresh = page.cells.filter((c) => c.state === "new" && c.item_index !== null);
    const rows = fresh.map((c) => {
      const entry = shownData.item_map.find((e) => e.index === c.item_index);
      const line = entry ? byId.get(entry.inbox_item_id) : undefined;
      const total = line?.copies ?? 1;
      const copy = entry?.copy ?? 1;
      return { cell: c.cell, text: nameOf(line, entry?.source_app, entry?.title), copy: total > 1 ? `(${copy}/${total})` : null, snapshot: line ? fallbackIds.has(line.id) : false };
    });
    const folded = rows.length > PHONE_ROWS && !expanded;
    return (
      <div className="flex min-w-0 flex-col gap-5">
        <section aria-labelledby="inbox-cells-h" className="flex min-w-0 flex-col gap-2">
          <h4 id="inbox-cells-h" className="font-bold">{t`Cell → item`}</h4>
          <ul aria-label={t`Cell to item`} className="m-0 flex list-none flex-col gap-0.5 p-0">
            {rows.map((r, i) => (
              <li key={r.cell} className={folded && i >= PHONE_ROWS ? "max-sm:hidden" : undefined}>
                <button
                  type="button"
                  data-cell-row={r.cell}
                  aria-current={pinnedCell === r.cell ? "true" : undefined}
                  data-active={active === r.cell ? "true" : undefined}
                  className={`flex min-h-11 w-full min-w-0 items-baseline gap-2 rounded-r2 px-2 py-1 text-left [overflow-wrap:anywhere] transition-colors duration-150 focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-link ${pinnedCell === r.cell ? "bg-sunken outline outline-2 outline-link" : active === r.cell ? "bg-sunken outline-dashed outline-1 outline-link" : ""}`}
                  onPointerEnter={() => setActive(r.cell)}
                  onPointerLeave={() => setActive(null)}
                  onFocus={() => setActive(r.cell)}
                  onBlur={() => setActive(null)}
                  onClick={() => setPinned(pinnedCell === r.cell ? null : { cell: r.cell, key: requestKey })}
                >
                  <span className="shrink-0 font-bold tabular-nums text-cell-number">{t`Cell ${r.cell}`}</span>
                  <span aria-hidden="true">→</span>
                  <span className="min-w-0">
                    <b>{r.text}</b> {r.copy && <span className="text-ink-2">{r.copy}</span>}
                    {r.snapshot && <span className="ml-1 rounded-r2 border border-line px-1.5 text-small">{t`snapshot`}</span>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {rows.length > PHONE_ROWS && (
            <Button className={`${SECONDARY_BUTTON} sm:hidden`} onPress={() => setExpanded(!expanded)}>
              {expanded ? t`Show fewer cells` : plural(rows.length, { one: "Show all # cell", other: "Show all # cells" })}
            </Button>
          )}
        </section>
        {shownData.next_sheet.length > 0 && (
          <section aria-labelledby="inbox-next-h" className="flex min-w-0 flex-col gap-2">
            <h4 id="inbox-next-h" className="font-bold">{t`Next sheet`}</h4>
            <p className={`${HINT} m-0`}>{t`These stay in the print inbox and stay selected. The next sheet you scan prints them.`}</p>
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {shownData.next_sheet.map((n) => {
                const left = n.copies_total - n.copies_placed;
                const total = n.copies_total;
                return (
                  <li key={n.inbox_item_id} className="flex min-w-0 items-baseline justify-between gap-3">
                    <b className="min-w-0 [overflow-wrap:anywhere]">{nameOf(byId.get(n.inbox_item_id))}</b>
                    <span className="shrink-0 rounded-r2 border border-line px-1.5 text-small tabular-nums">
                      {n.copies_placed > 0 ? t`${left} of ${total} copies` : plural(left, { one: "# label", other: "# labels" })}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        {notPrintable.length > 0 && (
          <section aria-labelledby="inbox-np-h" className="flex min-w-0 flex-col gap-2">
            <h4 id="inbox-np-h" className="font-bold">{t`Not printable here`}</h4>
            <ul className="m-0 flex list-none flex-col gap-2 p-0">
              {notPrintable.map((n) => {
                const line = byId.get(n.inbox_item_id);
                return (
                  <li key={n.inbox_item_id} className="flex min-w-0 items-baseline justify-between gap-3">
                    <div className="min-w-0 [overflow-wrap:anywhere]">
                      <b>{nameOf(line)}</b>
                      <br />
                      <span className="text-small text-ink-2">{reasonText(n.inbox_item_id, n.reason)}</span>
                      {n.reason === "app-lookup-ambiguous" && (
                        <div className="mt-1 flex flex-col gap-1 text-small">
                          <CandidateList {...candidatesOf(n.detail)} />
                        </div>
                      )}
                    </div>
                    <span className="shrink-0 rounded-r2 border border-warn px-1.5 text-small tabular-nums">{plural(line?.copies ?? 1, { one: "# label", other: "# labels" })}</span>
                  </li>
                );
              })}
            </ul>
          </section>
        )}
      </div>
    );
  };

  const idleNote = needed === 0 && !result && !partialJobs ? t`Select the lines to print onto the sheet.` : null;
  const left = result ? result.next_sheet.reduce((sum, n) => sum + (n.copies_total - n.copies_placed), 0) : 0;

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

      {needed > 0 && <SheetChoiceFields choice={choice} needed={needed} />}
      {idleNote && <p className="text-ink-2">{idleNote}</p>}

      {request && (
        <section aria-labelledby="sheet-preview-h" className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="sheet-preview-h" className="font-bold">{t`Preview`}</h3>
            {shownData && <ZoomToggle zoom={zoom} onChange={setZoom} className={shownData.pages.length === 1 && sheetCode && fillMode === "first_free" ? "max-sm:hidden" : ""} />}
          </div>
          {previewError ? (
            <div className="flex flex-wrap items-center gap-3">
              <p role="alert" className="min-w-0 [overflow-wrap:anywhere]">{printErrorText(previewError)}</p>
              {previewError instanceof ApiError && previewError.code === "too-many-previews" && (
                <Button className={SECONDARY_BUTTON} onPress={() => void preview.refetch()}>
                  {t`Try again`}
                </Button>
              )}
            </div>
          ) : null}
          {capped > 0 && (
            <p role="status" className="font-bold [overflow-wrap:anywhere]">
              {t`Only the first ${maxLines} of the ${lines.length} selected lines are placed. The rest stays selected for the next sheet.`}
            </p>
          )}
          {fitNote && <p role="status" className="font-bold [overflow-wrap:anywhere]">{fitNote}</p>}
          {fallbackNote && <p role="status" className="[overflow-wrap:anywhere]">{fallbackNote}</p>}
          {busy && !previewError && (
            <p role="status" className="text-ink-2 [overflow-wrap:anywhere]">
              {previewWait ? t`Too many previews at once. The preview updates in a moment.` : shownData ? t`Updating the preview…` : t`Drawing the sheet…`}
            </p>
          )}
          {shownData && (
            <div aria-busy={busy} className={busy ? "opacity-60 transition-opacity duration-150" : "transition-opacity duration-150"}>
              <SheetPreview
                data={shownData}
                itemName={itemName}
                zoom={zoom}
                skipped={skipped}
                aside={(_page, index) => aside(index)}
                highlightCell={pinnedCell}
                hoverCell={active}
                onHoverCell={setActive}
                onInspectCell={(cell) => setPinned({ cell, key: requestKey })}
                onToggleSkip={sheetCode && fillMode === "first_free" ? (cell) => { setCellState({ sheet: sheetCode, chosen, skipped: toggleCell(skipped, cell) }); forget(); } : undefined}
              />
            </div>
          )}
        </section>
      )}

      {changeNote && <p role="alert" className="font-bold [overflow-wrap:anywhere]">{changeNote}</p>}
      {partialJobs && (
        <div role="alert" className="flex flex-col gap-2 rounded-r2 border border-warn bg-sunken p-4">
          <p className="m-0 font-bold">{t`Some pages were queued and will print. Their lines were taken out of the print inbox; the rest stays in it.`}</p>
          <ol className="m-0 flex list-none flex-wrap gap-x-4 p-0">
            {partialJobs.map((id, i) => {
              const number = i + 1;
              return (
                <li key={id}>
                  <Link to="/jobs/$jobId" params={{ jobId: id }} className="inline-flex min-h-11 items-center text-link underline underline-offset-2" aria-label={t`View job for page ${number}`}>
                    {t`View job`}
                  </Link>
                </li>
              );
            })}
          </ol>
        </div>
      )}
      {showPrintError && <p role="alert" className="[overflow-wrap:anywhere]">{printErrorText(printError)}</p>}
      {result && <PrintResult pages={result.pages} printerId={printer.id} />}
      {result && left > 0 && (
        <p role="status" className="font-bold">
          {plural(left, { one: "# label did not fit on the sheet and stays in the print inbox for the next sheet.", other: "# labels did not fit on the sheet and stay in the print inbox for the next sheet." })}
        </p>
      )}
      {result && result.kept_changed.length > 0 && (
        <p role="status" className="m-0 font-bold">
          {plural(result.kept_changed.length, { one: "# line stayed in the print inbox because it changed while printing.", other: "# lines stayed in the print inbox because they changed while printing." })}
        </p>
      )}
      {result && (result.unsettled?.length ?? 0) > 0 && (
        <p role="alert" className="m-0 font-bold text-bad">
          {plural(result.unsettled?.length ?? 0, { one: "# printed line could not be taken out of the print inbox. Remove it by hand.", other: "# printed lines could not be taken out of the print inbox. Remove them by hand." })}
        </p>
      )}

      {needed > 0 && !showBar && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-3">
            {printButton}
            {clear}
          </div>
          {readOnly && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
        </div>
      )}
      {needed > 0 && showBar && (
        <div className={ACTION_BAR_CLASS} role="region" aria-label={t`Print`}>
          <span className="shrink-0 text-small font-bold">{t`${selection.count} selected`}</span>
          {clear}
          <span className="grow" />
          {printButton}
        </div>
      )}
    </section>
  );
}
