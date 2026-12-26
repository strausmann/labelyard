// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { getRouteApi, Link, useRouter } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { useSession } from "../../app/session";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { LayoutPicker } from "../layout/LayoutPicker";
import { tapeMmOfStatus, useLabelLayout, type LayoutOptions } from "../layout/ql";
import { LabelPreview } from "../lookup/LabelPreview";
import { PrinterPicker, usePrinterChoice } from "../lookup/PrinterPicker";
import { cartContentTypesFor, DEFAULT_CONTENT_TYPE, isSpoolLabel, useAppName, useContentTypeLabel, useIsLookupApp } from "../lookup/apps";
import { type ContentType } from "../lookup/cart";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { notePrintError } from "../printers/coverRefusals";
import { usePrintErrorText } from "../printers/printErrorText";
import { unsupportedRoll } from "../printers/roll";
import { HINT } from "../settings/controls";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { INBOX_KEY, lineToCartItem, useInbox, useInboxMutations, usePrintInbox, type InboxLine, type InboxRead } from "./api";
import { ACTION_BAR_CLASS } from "./actionBar";
import { InboxSheetSection } from "./InboxSheetSection";
import { useLinkedSheetPrinter } from "./linkedSheetPrinter";
import { useRefreshFlow, type RenderTarget } from "./refresh/api";
import { useFocusAfterDecision } from "./refresh/focusAfterDecision";
import { DiffView } from "./refresh/DiffView";
import { RefreshBar, RefreshButton } from "./refresh/RefreshBar";
import { distinctPreviews } from "./cartPreviews";
import { keptChoiceOf, useDrawnAs, useDrawnSize, type KeptStyleLayout } from "../lookup/keptStyle";
import { useInboxErrorText } from "./errors";
import { InboxLineView } from "./InboxLine";
import { refOf } from "./refOf";
import { migrateOnFirstLoad } from "./migrate";
import { ExpiryNotes } from "./ExpiryNotes";
import { MigrationNote } from "./MigrationNote";
import { useSelection } from "./selection";
import { useInboxCheck, type InboxCheckResult } from "./useInboxCheck";
import { useInboxPreview } from "./useInboxPreview";
import { useIsWide } from "./useIsWide";

const inboxApi = getRouteApi("/inbox");

/** The most labels one print takes (copies counted); the hub refuses more with `selection_too_large`. */
export const MAX_LABELS_PER_PRINT = 500;

/** The layout a line prints with; a line stored without one prints as the default layout. */
const contentTypeOf = (line: InboxLine): ContentType => (line.layout?.kind === "content_type" ? (line.layout.content_type as ContentType) : DEFAULT_CONTENT_TYPE);

type PreviewLine = { line: InboxLine; name: string; content_type: ContentType; /** The resolved look of a Kept line (style, direction, Classic values): such lines of one content type still differ. */ look?: string };

/** The look a Kept line's layout names, as one key; `null` for every other line. */
function keptLook(line: InboxLine): string | null {
  const choice = keptChoiceOf(line.layout);
  return choice ? `kept:${choice.style}:${choice.direction}:${choice.classic?.content_type ?? ""}:${choice.classic?.layout_preset ?? ""}` : null;
}

function LinePreview({ entry, printerKey, layout, tape }: { entry: PreviewLine; printerKey: string; layout: LayoutOptions | undefined; tape: string | number | null }) {
  const { t } = useLingui();
  const contentLabel = useContentTypeLabel();
  // The spool label is one fixed layout: no direction or arrangement ever travels with it (#346).
  // The hub ignores the page's layout and direction for a Kept line: it draws the line's own style.
  const choice = keptChoiceOf(entry.line.layout);
  const preview = useInboxPreview(entry.line, printerKey, isSpoolLabel(entry.content_type) || choice ? undefined : layout, tape);
  const name = entry.name;
  const drawnAs = useDrawnAs(preview.variant, choice?.style ?? "kept", choice?.direction ?? "auto");
  const size = useDrawnSize(preview.variant);
  const kind = choice ? (size ? `${drawnAs} · ${size}` : drawnAs) : contentLabel(entry.content_type);
  return (
    <section aria-label={t`Preview of ${name}`} className="flex flex-col gap-2">
      <LabelPreview preview={preview} layout={layout} />
      <p className="text-small text-ink-2 [overflow-wrap:anywhere]">{t`${kind}, for example ${name}.`}</p>
    </section>
  );
}

/** One preview per layout: the labels of one layout look alike, so the selection is shown by its different layouts. */
function InboxPreviews({ entries, printerKey, layout, tape }: { entries: PreviewLine[]; printerKey: string; layout: LayoutOptions | undefined; tape: string | number | null }) {
  const { t } = useLingui();
  const { shown, hiddenTypes } = distinctPreviews(entries);
  return (
    <div className="flex flex-col gap-4">
      <h3 className="font-bold">{t`Preview`}</h3>
      {shown.map((entry) => (
        <LinePreview key={entry.look ?? entry.content_type} entry={entry} printerKey={printerKey} layout={layout} tape={tape} />
      ))}
      {hiddenTypes > 0 && <p className="text-small text-ink-2">{plural(hiddenTypes, { one: "# more layout is not shown.", other: "# more layouts are not shown." })}</p>}
    </div>
  );
}

/** What is wrong with one line, in words; the server's English sentence is only the last resort. */
function useFlagText(): (result: InboxCheckResult) => string {
  const { t } = useLingui();
  return (result) => {
    switch (result.error_code) {
      case "qr_payload_too_long": {
        const length = Number(result.error_detail?.length);
        const max = Number(result.error_detail?.max_bytes);
        return Number.isFinite(length) && Number.isFinite(max)
          ? t`The QR code does not fit this tape: ${length} of at most ${max} bytes.`
          : t`The QR code does not fit this tape.`;
      }
      case "content_type_data_mismatch":
        return t`This item has no data for this layout.`;
      case "web_address_required":
        return t`Its QR code needs the public web address of the app. Set it under Settings › Integrations.`;
      case "unsupported_tape": {
        // #346: a DK width only the spool label has; the other layouts follow with #258.
        const tapeMm = Number(result.error_detail?.tape_mm);
        if (result.error_detail?.spool_label_only === true && Number.isFinite(tapeMm)) {
          if (tapeMm === 29) {
            return t`Only the spool label and the Kept label print on ${tapeMm} mm tape. Remove this label or load 62 mm tape.`;
          }
          return t`Only the spool label prints on ${tapeMm} mm tape. Remove this label or load 62 mm tape.`;
        }
        return result.error_message ?? t`This label cannot be drawn.`;
      }
      case "render_failed":
        return t`The label could not be drawn for this tape.`;
      case "image_lines_not_printable":
        return t`Images cannot be printed yet.`;
      case "inbox_item_not_found":
        return t`This line is no longer in the print inbox.`;
      default:
        return result.error_message ?? t`This label cannot be drawn.`;
    }
  };
}

type Outcome = { kind: "sent"; labels: number; printer: string; keptChanged: number; unsettled: number } | { kind: "failed"; error: unknown };

/** The codes of a print the inbox's own words say better than the printer's. */
const INBOX_PRINT_CODES = new Set(["inbox_item_changed", "inbox_changed", "selection_too_large", "image_lines_not_printable", "media_kind_mismatch"]);

/** The print inbox: everything collected from item views, apps and webhooks, printed as ONE batch (ADR 0046). */
/** The primary button, but free to grow with its label: a long German label ("3 von 3 Etiketten drucken") wrapped to three lines inside the fixed 44 px height and spilled out. */
export const PRINT_BUTTON_CLASS = `${PRIMARY_BUTTON.replace(" h-11 ", " min-h-11 py-2 ")} min-w-0 flex-auto text-center leading-tight`;

export function InboxPage() {
  const { t } = useLingui();
  const client = useQueryClient();
  const errorText = usePrintErrorText();
  const inboxErrorText = useInboxErrorText();
  const flagText = useFlagText();
  const wide = useIsWide();
  // A read key fills the inbox and selects, but may not print or change it: say so before the press, not with a 403 after it.
  const readOnly = useSession().scope === "read";
  const inbox = useInbox();
  const appName = useAppName();
  const isLookupApp = useIsLookupApp();
  const refreshFlow = useRefreshFlow();
  const mutations = useInboxMutations();
  const printInbox = usePrintInbox();
  const lines = useMemo(() => inbox.data?.items ?? [], [inbox.data]);
  // Image lines are listed but cannot be selected (no print path yet).
  const labelLines = useMemo(() => lines.filter((l) => l.kind === "label"), [lines]);
  const selection = useSelection(labelLines);
  const selectedLines = labelLines.filter((l) => selection.isSelected(l.id));
  const selectedLabels = selectedLines.reduce((sum, l) => sum + l.copies, 0);
  const totalLabels = inbox.data?.summary.labels ?? 0;
  const maxLabels = inbox.data?.limits.max_items ?? MAX_LABELS_PER_PRINT;
  const full = inbox.data !== undefined && totalLabels >= maxLabels;

  // The first page that is opened moves a browser's old local cart into the inbox (once per page load).
  useEffect(() => {
    migrateOnFirstLoad(client);
  }, [client]);

  // A change of the inbox that the hub refused, in words; the page shows the real state again after the reload.
  const [actionError, setActionError] = useState<string | null>(null);
  const act = (work: Promise<void>) => {
    setActionError(null);
    work.catch((failure: unknown) => setActionError(inboxErrorText(failure)));
  };
  // The layouts of Kept lines are saved one after the other, each against the version the previous save left: a style and
  // then a direction chosen in a hurry are two requests, and the second must not name the version the first replaced.
  const saveChain = useRef<Promise<unknown>>(Promise.resolve());
  const saveKeptLayout = (line: InboxLine, layout: KeptStyleLayout): Promise<boolean> => {
    setActionError(null);
    const saved = saveChain.current.then(async () => {
      const version = client.getQueryData<InboxRead>(INBOX_KEY)?.items.find((l) => l.id === line.id)?.version ?? line.version;
      await mutations.setLayout({ id: line.id, version }, layout);
      return true;
    });
    const outcome = saved.catch((failure: unknown) => {
      setActionError(inboxErrorText(failure));
      return false;
    });
    saveChain.current = outcome;
    return outcome;
  };

  const printers = usePrinters();
  const enabled = (printers.data ?? []).filter((x) => x.enabled);
  const statuses = usePrinterStatuses(enabled);
  const { usable, selected: remembered, choose: rememberChoice } = usePrinterChoice(printers.data, statuses);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // `/inbox?sheet=<code>` (the link from a sheet's page) preselects that sheet in the sheet section.
  const { sheet: linkedSheet, tray: linkedTray, diff: diffId } = inboxApi.useSearch();
  const navigate = inboxApi.useNavigate();
  // The inbox empties when the hub accepts a sheet print, or queues all of it before a partial failure; the section
  // stays to show where the labels went (the result, or the partial-result note with the links to the queued jobs).
  const [sheetPrinted, setSheetPrinted] = useState(false);
  // A link from a sheet's page (`?sheet=`) names the page printer to start with, until the user picks one here.
  const [pickedHere, setPickedHere] = useState(false);
  const linkedPrinter = useLinkedSheetPrinter(linkedSheet, usable.filter((p) => p.backend === "ipp"), selectedLines);
  const selected = !pickedHere && linkedPrinter ? (usable.find((p) => p.id === linkedPrinter) ?? remembered) : remembered;
  const choose = (id: string) => {
    setPickedHere(true);
    rememberChoice(id);
  };
  const pagePrinter = selected?.backend === "ipp";
  const status = usePrinterStatus(selected?.id ?? "", !!selected && !pagePrinter);
  const tapeMm = tapeMmOfStatus(selected ? status.data : null);
  const rollBlocked = !pagePrinter && unsupportedRoll(selected ? status.data : undefined) !== null;
  const layout = useLabelLayout(selected, tapeMm);
  const layoutOptions = layout.active ? layout.options : undefined;
  // A selection of spool labels only has nothing to turn or arrange (#346).
  const allSpoolLabels = selectedLines.length > 0 && selectedLines.every((l) => isSpoolLabel(contentTypeOf(l)));
  const sentLayout = allSpoolLabels ? undefined : layoutOptions;
  // The layouts each line offers follow the chosen printer and its tape (#503); unknown while no tape is reported.
  const medium = { backend: selected?.backend, tapeMm: selected && (pagePrinter || typeof status.data?.tape_width_mm === "number") ? tapeMm : undefined };
  // A check needs a tape the printer reported; the 12 mm fallback of `tapeMmOfStatus` would flag lines against a guess.
  const tapeKnown = !!selected && !pagePrinter && (typeof status.data?.tape_width_mm === "number" || !!status.data?.tape_loaded);
  // The tape the printer reports now: every picture and verdict is drawn for it, so it belongs in their query keys.
  const loadedTape = status.data?.tape_width_mm ?? status.data?.tape_loaded ?? null;
  const check = useInboxCheck(tapeKnown ? labelLines : [], tapeKnown ? (selected?.id ?? null) : null, layoutOptions, loadedTape);
  const failing = selectedLines.filter((l) => check.flags.get(l.id)?.ok === false);
  const claimedIds = useMemo(() => {
    const ids = outcome?.kind === "failed" && outcome.error instanceof ApiError ? outcome.error.errorDetail?.item_ids : undefined;
    return new Set(Array.isArray(ids) ? ids.filter((i): i is string => typeof i === "string") : []);
  }, [outcome]);
  const claimed = outcome?.kind === "failed" && outcome.error instanceof ApiError && outcome.error.code === "inbox_item_printing";

  const previewEntries: PreviewLine[] = selectedLines.map((line) => ({ line, name: line.title ?? line.snapshot?.title ?? refOf(line) ?? "", content_type: contentTypeOf(line), look: keptLook(line) ?? undefined }));
  const tooMany = selectedLabels > MAX_LABELS_PER_PRINT;
  const canPrint = !!selected && !readOnly && !rollBlocked && !busy && selectedLines.length > 0 && !tooMany;

  const send = async () => {
    if (!selected || selectedLines.length === 0) return;
    const sentLines = selectedLines;
    const count = selectedLabels;
    setBusy(true);
    setOutcome(null);
    try {
      const accepted = await printInbox(selected.id, sentLines, sentLayout);
      selection.deselect(sentLines.map((l) => l.id));
      setOutcome({ kind: "sent", labels: count, printer: selected.name, keptChanged: accepted.kept_changed.length, unsettled: accepted.unsettled?.length ?? 0 });
    } catch (error) {
      // A refusal on the open cover makes the cover a problem at once (#376); one line names its label.
      notePrintError(selected.id, sentLines.length === 1 ? (sentLines[0]?.title ?? "") : "", error);
      setOutcome({ kind: "failed", error });
    } finally {
      setBusy(false);
    }
  };

  // Roving focus (one tab stop for the whole list): arrow keys move between the rows' boxes, Space ticks the focused one.
  const [activeId, setActiveId] = useState<string | null>(null);
  const firstEnabled = labelLines[0]?.id ?? null;
  const tabStop = activeId !== null && labelLines.some((l) => l.id === activeId) ? activeId : firstEnabled;
  const listRef = useRef<HTMLUListElement>(null);
  const onListKey = (e: KeyboardEvent<HTMLUListElement>) => {
    const target = e.target as HTMLElement;
    if (!target.matches("input[data-row-check]") || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    const boxes = [...(listRef.current?.querySelectorAll<HTMLInputElement>("input[data-row-check]:not(:disabled)") ?? [])];
    const at = boxes.indexOf(target as HTMLInputElement);
    const next = e.key === "Home" ? 0 : e.key === "End" ? boxes.length - 1 : Math.min(boxes.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)));
    e.preventDefault();
    boxes[next]?.focus();
  };

  // The header box is the tri-state of the selection: all, some (mixed) or none.
  const allSelected = labelLines.length > 0 && selection.selected.size === labelLines.length;
  const someSelected = selection.selected.size > 0 && !allSelected;
  const headerRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (headerRef.current) headerRef.current.indeterminate = someSelected;
  }, [someSelected, lines.length]);

  // The changes of one line, opened from its badge; they close by themselves once the line is decided.
  // The open detail is the `diff` parameter of the URL: opening is a normal navigation (Back closes it). The other ways
  // of closing (Escape, a decision) take the entry that opening pushed off the history again, so Back does not land on the
  // same inbox twice; a detail that was not opened here (a link, a reload) has no such entry and is replaced instead.
  // A value that names no pending line shows nothing.
  const diffItem = diffId === undefined ? undefined : refreshFlow.pending.find((i) => i.item_id === diffId);
  const router = useRouter();
  const pushedDiff = useRef<string | null>(null);
  // The detail being closed: a second close (Accept, then the line leaving the pending list) must not leave twice.
  const closingDiff = useRef<string | null>(null);
  useEffect(() => {
    if (diffId !== closingDiff.current) closingDiff.current = null;
    if (diffId === undefined) pushedDiff.current = null;
  }, [diffId]);
  const closeDiffFor = useCallback(
    (id: string) => {
      if (closingDiff.current === id) return;
      closingDiff.current = id;
      if (pushedDiff.current === id) {
        router.history.back();
        return;
      }
      void navigate({ to: "/inbox", search: (prev) => ({ ...prev, diff: undefined }), replace: true });
    },
    [router, navigate],
  );
  const closeDiff = () => {
    if (diffId !== undefined) closeDiffFor(diffId);
  };
  // A line decided in the sheet (accepted or kept) is no longer pending: the sheet closes by replacing its entry.
  const refreshed = refreshFlow.result !== null && !refreshFlow.busy;
  useEffect(() => {
    if (diffId !== undefined && diffItem === undefined && refreshed) closeDiffFor(diffId);
  }, [diffId, diffItem, refreshed, closeDiffFor]);
  const diffLine = diffItem === undefined ? undefined : lines.find((l) => l.id === diffItem.item_id);
  // The two pictures are drawn for a tape: the chosen one, else any other tape printer (a sheet's cell needs a sheet type).
  // A page printer draws one cell of the sheet type of the sheet section below; without a type there is nothing to draw.
  const [sheetType, setSheetType] = useState<string | null>(null);
  const renderTarget: RenderTarget | null =
    selected && !pagePrinter
      ? { printer: selected.id, sheetType: null, tape: loadedTape }
      : selected && pagePrinter && sheetType !== null
        ? { printer: selected.id, sheetType, tape: null }
        : null;
  // The editor of a Kept line draws for the chosen tape printer once its tape is known, or for a page printer's sheet type.
  const keptPreviewPrinter = selected ? (pagePrinter ? (sheetType !== null ? selected.id : null) : tapeKnown ? selected.id : null) : null;
  const pendingIds = useMemo(() => refreshFlow.pending.map((i) => i.item_id), [refreshFlow.pending]);
  const lineIds = useMemo(() => lines.map((l) => l.id), [lines]);
  useFocusAfterDecision(diffItem?.item_id ?? null, pendingIds, lineIds);

  const sent = outcome?.kind === "sent" ? outcome : null;
  const sentLabels = sent?.labels ?? 0;
  const failedText = outcome?.kind === "failed" && !claimed ? (outcome.error instanceof ApiError && outcome.error.code !== null && INBOX_PRINT_CODES.has(outcome.error.code) ? inboxErrorText(outcome.error) : errorText(outcome.error)) : null;
  const printLabel = plural(totalLabels, { one: `Print ${selectedLabels} of # label`, other: `Print ${selectedLabels} of # labels` });
  const printButton = (
    <Button className={PRINT_BUTTON_CLASS} isDisabled={!canPrint} aria-describedby={tooMany ? "inbox-too-many" : undefined} onPress={() => void send()}>
      {printLabel}
    </Button>
  );
  // The phone's bottom bar carries the count, "Clear selection" and the print button; where it is absent (a read key, a
  // page printer, a wide screen) the header carries "Clear selection" instead, so it is always one tap away (M4).
  const showBar = !wide && lines.length > 0 && !readOnly && !pagePrinter;
  // A page printer's phone bar belongs to the sheet section (it carries the sheet's own print button).
  const sheetBar = !wide && pagePrinter && !readOnly && selectedLines.length > 0;
  const clearSelection = selection.selected.size > 0 && (
    <button type="button" className="min-h-11 px-1 text-small font-bold text-link underline underline-offset-2" onClick={selection.selectNone}>
      {t`Clear selection`}
    </button>
  );
  const freshnessNote =
    inbox.data?.freshness === "snapshot"
      ? t`Labels print from the data stored with each line.`
      : inbox.data?.freshness === "fresh"
        ? t`Labels print with current data from the source. If the source does not answer, nothing is printed.`
        : t`Labels print with current data from the source, or with the stored data if the source does not answer.`;

  return (
    <div className={`flex flex-col gap-6 ${showBar || sheetBar ? "pb-56 lg:pb-28" : ""}`}>
      <div className="flex flex-col gap-1">
        <h1 className="text-title font-bold">{t`Print inbox`}</h1>
        <p className="m-0 text-ink-2">{t`Every device sees the same list, and other apps can add to it.`}</p>
      </div>

      <MigrationNote />

      {inbox.data && <ExpiryNotes summary={inbox.data.summary} limits={inbox.data.limits} />}

      {full && (
        <p role="status" className={`${PANEL} m-0`}>
          <strong>{t`The print inbox is full: ${totalLabels} of ${maxLabels} labels.`}</strong> {t`Print or remove some labels before adding more.`}
        </p>
      )}

      {sent && (
        <p role="status" className={PANEL}>
          {plural(sentLabels, { one: "# label sent to", other: "# labels sent to" })} {sent.printer}.{" "}
          <Link to="/jobs" className="text-link underline underline-offset-2">
            {t`See the jobs`}
          </Link>
        </p>
      )}
      {sent && sent.keptChanged > 0 && (
        <p role="status" className={`${PANEL} m-0`}>
          {plural(sent.keptChanged, { one: "# line stayed in the print inbox because it changed while printing.", other: "# lines stayed in the print inbox because they changed while printing." })}
        </p>
      )}
      {sent && sent.unsettled > 0 && (
        <p role="alert" className={`${PANEL} m-0 font-bold text-bad`}>
          {plural(sent.unsettled, { one: "# printed line could not be taken out of the print inbox. Remove it by hand.", other: "# printed lines could not be taken out of the print inbox. Remove them by hand." })}
        </p>
      )}
      {actionError !== null && (
        <p role="alert" className={`${PANEL} m-0 font-bold text-bad`}>
          {actionError}
        </p>
      )}
      {claimed && (
        <div role="alert" className="flex flex-col items-start gap-2 rounded-r3 border border-warn bg-accent-soft p-4">
          <p className="m-0 font-bold">{t`Another device is printing these lines.`}</p>
          <p className="m-0 text-small">{t`Nothing was sent from here. Try again in a moment. A print that does not finish releases its lines after 5 minutes.`}</p>
          <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={() => void send()}>
            {t`Try again`}
          </Button>
        </div>
      )}

      {lines.length > 0 && <RefreshBar flow={refreshFlow} freshness={inbox.data?.freshness ?? ""} readOnly={readOnly} />}

      {lines.length === 0 && (!sheetPrinted || !pagePrinter) && inbox.data !== undefined && (
        <div className={`${PANEL} flex max-w-2xl flex-col gap-3 p-6`}>
          <h2 className="m-0 text-section font-bold">{t`The print inbox is empty.`}</h2>
          <p className="m-0 text-ink-2">{t`Nothing waits to be printed. Labels get here in three ways:`}</p>
          <ul className="m-0 flex list-disc flex-col gap-1 pl-5">
            <li>
              <strong>{t`From an item.`}</strong> {t`Open an item and choose “Add to print inbox”.`}
            </li>
            <li>
              <strong>{t`From another app.`}</strong> {t`Let Grocy send its labels to the inbox in Settings › Integrations › Grocy › Labels.`}
            </li>
            <li>
              <strong>{t`From a sheet.`}</strong> {t`Scan a sheet and print what you collected onto it.`}
            </li>
          </ul>
          {linkedSheet && <p className="m-0 text-ink-2">{t`Add items to print onto ${linkedSheet}.`}</p>}
          <div className="flex flex-wrap gap-2">
            <Link to="/scan" className={`${PRIMARY_BUTTON} no-underline`}>
              {t`Scan an item`}
            </Link>
          </div>
        </div>
      )}

      {(lines.length > 0 || sheetPrinted) && (
        <div className="flex flex-col gap-6">
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_28rem] xl:items-start">
            {/* Phone: the printer comes first, then the list (the panel is first in the page, last in the wide grid). */}
            <section aria-labelledby="inbox-print-h" className={`${PANEL} flex flex-col gap-4 xl:order-2`}>
              <h2 id="inbox-print-h" className="text-section font-bold">
                {t`Print`}
              </h2>
              <PrinterPicker printers={usable} value={selected?.id ?? null} onChange={choose} loading={printers.isPending} statuses={statuses} />
              {layout.active && !allSpoolLabels && (
                <LayoutPicker
                  orientation={layout.choice.orientation}
                  preset={layout.choice.preset}
                  onOrientation={layout.setOrientation}
                  onPreset={layout.setPreset}
                  widthMm={tapeMm}
                />
              )}
              {selected && tapeKnown && previewEntries.length > 0 && <InboxPreviews entries={previewEntries} printerKey={selected.id} layout={layoutOptions} tape={loadedTape} />}
              {failing.length > 0 && (
                <p role="status" className="m-0 font-bold text-bad">
                  {plural(failing.length, { one: "# item will not print.", other: "# items will not print." })}
                </p>
              )}
              {check.isError && <p className={`${HINT} m-0`}>{t`Could not check the items; the print still checks them.`}</p>}
              <p className={`${HINT} m-0`}>{freshnessNote}</p>
              {readOnly && !pagePrinter && lines.length > 0 && <p className={`${HINT} m-0`}>{t`Printing needs a print key.`}</p>}
              {tooMany && (
                <p id="inbox-too-many" className="m-0 font-bold text-bad">
                  {t`At most 500 labels per print`}
                </p>
              )}
              {outcome?.kind === "failed" && failedText !== null && (
                <p role="alert" className="m-0 text-bad">
                  {failedText}
                </p>
              )}
              {/* A page printer prints through the sheet section below; a read key has nothing to press. */}
              {wide && !readOnly && (
                <div className="flex flex-wrap gap-2">
                  {!pagePrinter && lines.length > 0 && printButton}
                  {lines.length > 0 && (
                    <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={() => act(mutations.removeMany(lines.map((l) => ({ id: l.id, version: l.version }))))}>
                      {t`Empty the print inbox`}
                    </Button>
                  )}
                </div>
              )}
              {!wide && !readOnly && lines.length > 0 && (
                <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={() => act(mutations.removeMany(lines.map((l) => ({ id: l.id, version: l.version }))))}>
                  {t`Empty the print inbox`}
                </Button>
              )}
            </section>

            {lines.length > 0 && (
              <div className="flex flex-col gap-3 xl:order-1">
                <div className="flex flex-wrap items-center gap-3 rounded-r3 border border-line bg-surface p-2 pr-4">
                  <span className="grid size-11 place-items-center">
                    <input
                      ref={headerRef}
                      type="checkbox"
                      aria-label={t`Select all lines`}
                      checked={allSelected}
                      disabled={labelLines.length === 0}
                      className="size-5 accent-[var(--link)]"
                      onChange={() => (allSelected ? selection.selectNone() : selection.selectAll())}
                    />
                  </span>
                  <span className="font-bold">{t`${selection.selected.size} selected`}</span>
                  {!showBar && !sheetBar && clearSelection}
                  {!readOnly && (
                    <span className="ml-auto">
                      <RefreshButton flow={refreshFlow} />
                    </span>
                  )}
                </div>
                <p className={`${HINT} m-0`}>
                  {plural(lines.length, { one: "# line", other: "# lines" })} · {plural(totalLabels, { one: "# label", other: "# labels" })} · {t`Select what to print. The selection stays on this device.`}
                </p>
                {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- arrow keys of the rows' own boxes bubble here */}
                <ul ref={listRef} aria-label={t`Print inbox`} className="m-0 flex list-none flex-col gap-2 p-0" onKeyDown={onListKey}>
                  {lines.map((line) => {
                    const cartItem = lineToCartItem(line, isLookupApp);
                    const flag = check.flags.get(line.id);
                    return (
                      <InboxLineView
                        key={line.id}
                        line={line}
                        selected={selection.isSelected(line.id)}
                        readOnly={readOnly}
                        tabbable={line.id === tabStop}
                        flag={flag && !flag.ok ? flagText(flag) : null}
                        layouts={cartItem === null || line.source_app === "kept" ? null : cartContentTypesFor(cartItem.app, cartItem.content_type, medium)}
                        keptEditor={
                          line.kind === "label" && line.source_app === "kept"
                            ? { printerKey: keptPreviewPrinter, tape: loadedTape, sheetType, verdict: flag, onChange: (layout) => saveKeptLayout(line, layout) }
                            : null
                        }
                        claimed={claimedIds.has(line.id)}
                        refreshed={refreshFlow.badges.get(line.id) ?? null}
                        onOpenChanges={() => {
                          pushedDiff.current = line.id;
                          void navigate({ to: "/inbox", search: (prev) => ({ ...prev, diff: line.id }) });
                        }}
                        onToggle={() => selection.toggle(line.id)}
                        onFocusRow={() => setActiveId(line.id)}
                        onCopies={(copies) => mutations.setCopies({ id: line.id, version: line.version }, copies)}
                        onLayout={(type) => act(mutations.setLayout({ id: line.id, version: line.version }, type))}
                        onRemove={() => act(mutations.remove({ id: line.id, version: line.version }))}
                        onError={(failure) => setActionError(inboxErrorText(failure))}
                      />
                    );
                  })}
                </ul>
              </div>
            )}
          </div>

          {/* Full width below the list and the Print panel: the printer picker always comes first. */}
          {pagePrinter && selected && (
            <InboxSheetSection
              lines={selectedLines}
              selection={{ count: selection.selected.size, clear: selection.selectNone }}
              printer={selected}
              preselectedSheet={linkedSheet}
              preselectedTray={linkedTray}
              onPrinted={() => setSheetPrinted(true)}
              onSheetType={setSheetType}
            />
          )}
        </div>
      )}

      {diffItem && diffLine && (
        <DiffView
          flow={refreshFlow}
          item={diffItem}
          name={diffLine.title ?? diffLine.snapshot?.title ?? refOf(diffLine) ?? t`Untitled`}
          source={[isLookupApp(diffLine.source_app) ? appName(diffLine.source_app) : diffLine.source_app, refOf(diffLine)].filter(Boolean).join(" · ")}
          target={renderTarget}
          onClose={closeDiff}
        />
      )}

      {/* Phone: the count, "Clear selection" and the print button stay in reach at the bottom, above the keyboard and the home indicator. */}
      {showBar && (
        <div className={ACTION_BAR_CLASS}>
          <span className="shrink-0 text-small font-bold">{t`${selection.selected.size} selected`}</span>
          {clearSelection}
          {printButton}
        </div>
      )}
    </div>
  );
}
