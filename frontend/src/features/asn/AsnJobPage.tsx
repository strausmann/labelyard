// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Button, Radio, RadioGroup } from "react-aria-components";
import { ApiError, hubClockOffsetMs } from "../../api/client";
import { useInfo } from "../../app/session";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { ACTION_BAR_PHONE_CLASS } from "../inbox/actionBar";
import { useCanPrint, useIsAdmin } from "../integrations/api";
import { useJobs } from "../jobs/api";
import { usePrinters } from "../printers/api";
import { ModalDialog, SelectField, TextInput } from "../settings/controls";
import { QuestionButtons } from "../settings/integrations/fields";
import { formatMm } from "../sheets/cellState";
import { useSheet } from "../sheets/api";
import { PrintResult } from "../sheets/print/PrintResult";
import { useDebounced } from "../sheets/print/useDebounced";
import { typeLabel } from "../sheets/typeLabel";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { previewKey, refreshAfterJob, refreshAfterRefusal, restartReading, startOutcomeUnknown, stalePreviewOf, useAsnPreview, useAsnSheets, useStartJob, type AsnJobOut, type AsnPreview, type AsnPreviewIn, type PreviewAnswer } from "./api";
import { jobsSince, onUnsettledChange, samePress, settleStarts, unsettledStarts } from "./unsettled";
import { useDateText, useShortDateTimeText } from "./dates";
import { entryKey, useSeriesEntries, type SeriesEntry } from "./entries";
import { useAsnErrorText } from "./errors";
import { capacityOf, jobRequest, previewRequest, wholeNumber, type JobDraft } from "./job";
import { AsnSheetMap, planCells } from "./AsnSheetMap";
import { PrefixConfirmDialog } from "./PrefixConfirmDialog";
import { PrefixRows, usePrefixState } from "./PrefixRows";
import { Callout, ConnectionBadge, ConnectionWarnings, Crumbs, LINK_LINE, LoadFailure, NeedsPrintKey, RadioCard, StillReading, useAgo } from "./parts";
import { SeriesPicker } from "./SeriesPicker";
import { rememberedType, useAsnSheetTypes, type SheetTypeStatus } from "./sheetType";
import { labelText } from "./text";
import { NumbersLine } from "./NumbersLine";

const jobRoute = getRouteApi("/asn/print");

/**
 * Start grows with its text instead of keeping the 44 px of every other button: the longest texts ("188 Etiketten auf einen neuen Bogen
 * drucken", "Print 40 labels onto L4731REV-0004") break into two even lines on a narrow column, with room at both edges.
 */
const START_BUTTON = `${PRIMARY_BUTTON.replace("h-11", "min-h-12 py-2")} w-full text-balance text-center leading-snug`;

/** A press on Start that waits longer than this says so: the hub asks Paperless and reserves the numbers, which takes a moment. */
const SLOW_START_MS = 6_000;
/** The count field waits for the person to stop typing before the preview is asked for again. */
const PREVIEW_DEBOUNCE_MS = 400;

/** The job page; a key below the print scope reads why it cannot use it and the hub is not asked for anything. */
export function AsnJobPage() {
  return useCanPrint() ? <JobPage /> : <NeedsPrintKey />;
}

function JobPage() {
  const { t } = useLingui();
  const info = useInfo();
  const search = jobRoute.useSearch();
  const series = useSeriesEntries();
  const admin = useIsAdmin();

  if (info.isPending || series.loading) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (info.data?.features.asn === true && series.errorKind === "connections") {
    return (
      <div className="flex flex-col gap-4">
        <Crumbs here={t`Print ASN labels`} />
        <LoadFailure kind="connections" error={series.error} onRetry={series.retry} />
      </div>
    );
  }
  if (info.data?.features.asn !== true || series.connections.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        <Crumbs here={t`Print ASN labels`} />
        <Callout tone="info" title={t`Paperless ASN is not available`}>
          <p>{t`It needs a Paperless connection and at least one enabled page printer.`}</p>
          {admin ? (
            <Link to="/settings/integrations/$app/$tab" params={{ app: "paperless", tab: "connection" }} className={LINK_LINE}>
              {t`Set up Paperless`}
            </Link>
          ) : (
            <p className="text-ink-2">{t`Ask an admin to set it up.`}</p>
          )}
        </Callout>
      </div>
    );
  }
  return <JobForm series={series} initial={search.connection && search.series ? entryKey(search.connection, search.series) : null} />;
}

type Series = ReturnType<typeof useSeriesEntries>;

function JobForm({ series, initial }: { series: Series; initial: string | null }) {
  const { t, i18n } = useLingui();
  const client = useQueryClient();
  const errorText = useAsnErrorText();
  const date = useDateText();
  const dateTime = useShortDateTimeText();
  const { entries, noSeries } = series;
  const freeCells = (s: { free_cells: number; total_cells: number }) =>
    plural(s.free_cells, { one: `# free cell of ${s.total_cells}`, other: `# free cells of ${s.total_cells}` });

  // --- what the person chose; null means "the default derived from what exists" ---
  const [seriesPick, setSeriesPick] = useState<string | null>(initial);
  const [typePick, setTypePick] = useState<string | null>(null);
  const [modePick, setModePick] = useState<"new" | "use_up">("new");
  const [sheetPick, setSheetPick] = useState<string | null>(null);
  const [complete, setComplete] = useState(false);
  const [countText, setCountText] = useState("50");
  const [numberMode, setNumberMode] = useState<"fill_gaps" | "continue">("fill_gaps");
  const [printerPick, setPrinterPick] = useState<string | null>(null);

  // A start whose answer never came (also before a reload): the person says what happened, and nothing else lifts the warning.
  const [marked, setMarked] = useState(unsettledStarts);
  useEffect(() => onUnsettledChange(() => setMarked(unsettledStarts())), []);
  const start = useStartJob();
  // The start this page is waiting for has its marker already, but its answer is not lost: no warning about it yet.
  const out = start.isPending ? start.variables.marker : null;
  const unsettled = out === null ? marked : marked.filter((m) => !samePress(m, out));
  const selectable = entries.filter((e) => e.summary?.exhausted !== true);
  // The page opens on the series of an unsettled start, so that its warning is the first thing seen after a reload.
  const markedKey = unsettled.map((m) => entryKey(m.connection, m.series)).find((key) => selectable.some((e) => e.key === key)) ?? null;
  const selected: SeriesEntry | null = entries.find((e) => e.key === seriesPick && e.summary?.exhausted !== true) ?? selectable.find((e) => e.key === markedKey) ?? selectable[0] ?? null;

  const { offered, type, status: typeStatus, retry: retryTypes } = useAsnSheetTypes(typePick);
  const capacity = type ? capacityOf(type.geometry) : 0;

  // Still being read, not readable, and really none are three different things: the page says which.
  const sheetsRead = useAsnSheets(type?.key ?? null);
  const started = sheetsRead.data ?? [];
  const sheetsMissing = sheetsRead.data === undefined;
  const mode: "new" | "use_up" = started.length === 0 ? "new" : modePick;
  const startedSheet = started.find((s) => s.id === sheetPick) ?? started[0] ?? null;
  const sheetRead = useSheet(mode === "use_up" && startedSheet ? startedSheet.code : "");

  const printersRead = usePrinters();
  const printers = (printersRead.data ?? []).filter((p) => p.backend === "ipp" && p.enabled);
  const printersMissing = printersRead.data === undefined;
  const printer = printers.find((p) => p.id === printerPick) ?? printers[0] ?? null;

  const typed = wholeNumber(countText);
  const countValid = typed !== null && typed >= 1 && typed <= Math.max(capacity, 1);
  const continueOnly = selected?.summary?.continue_exhausted === true;
  const effectiveNumberMode = continueOnly ? "fill_gaps" : numberMode;

  const draft: JobDraft | null =
    selected && type && printer
      ? {
          connection: selected.connection.id,
          series: selected.series.id,
          sheetType: type.key,
          printerId: printer.id,
          mode,
          numberMode: effectiveNumberMode,
          complete,
          count: countValid ? typed : null,
          sheetId: mode === "use_up" ? (startedSheet?.id ?? null) : null,
        }
      : null;
  const request = previewRequest(draft);
  const settled = useDebounced(request, PREVIEW_DEBOUNCE_MS);
  // The warning is about this series: another series has its own numbers, a start of it is no risk for this one.
  const here = selected ? unsettled.filter((m) => m.connection === selected.connection.id && m.series === selected.series.id) : [];
  const lost = here.length > 0;
  // While a job is being started the list it was started on must not be read again under it.
  const previewQuery = useAsnPreview(settled.value, { paused: start.isPending });
  // The jobs created since the press are named as a help; they never lift the warning.
  const recent = useJobs(null, undefined, lost);
  const since = lost && recent.data ? jobsSince(here, recent.data) : [];
  const current = settled.value !== null && !settled.pending;
  const answer: PreviewAnswer | undefined = current ? previewQuery.data : undefined;
  const previewError = current && previewQuery.error instanceof ApiError ? previewQuery.error : null;

  // --- the connection's own state: prefix, visibility, shared address, Paperless down ---
  const connection = selected?.connection ?? null;
  const prefix = usePrefixState(connection?.id ?? null);
  // Down is what the hub just found out (a summary or a preview that Paperless did not answer), never the cached probe state of the
  // connection: that is up to a minute old, and a Paperless that is back must not keep Start off.
  const down = previewError?.code === "integration_lookup_failed" || selected?.down === true;

  // --- starting ---
  const pressed = useRef(false);
  const [result, setResult] = useState<AsnJobOut | null>(null);
  const [refusal, setRefusal] = useState<{ text: string; stale: boolean } | null>(null);
  // How many labels the sheet holds, when the hub refused the count (`asn_count_above_room`): the count field says it and offers it.
  const [room, setRoom] = useState<number | null>(null);
  const notes = useRef<HTMLDivElement>(null);
  const countField = useRef<HTMLDivElement>(null);
  const resultBox = useRef<HTMLDivElement>(null);
  // Start turns off while the job runs, so the focus would fall to the page: after a press the answer takes it (the result, or the note).
  const answered = useRef(false);
  // The answer to a press on Start appears above the form while the button is at the bottom of the page (or of the screen): bring it into
  // view. A refused count brings the count field instead, because that is where its way out ("Use 120") stands.
  useEffect(() => {
    const target = room !== null ? countField.current : refusal || lost ? notes.current : null;
    if (target === null || typeof target.scrollIntoView !== "function") return;
    const calm = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({ block: room !== null ? "center" : "start", behavior: calm ? "auto" : "smooth" });
  }, [refusal, lost, room]);
  useEffect(() => {
    if (!answered.current) return;
    const target = result ? resultBox.current : refusal || lost ? notes.current : null;
    if (target === null) return;
    answered.current = false;
    target.focus({ preventScroll: true });
  }, [result, refusal, lost]);
  const [confirming, setConfirming] = useState(false);
  // The start (by its submission time) that has been out longer than SLOW_START_MS.
  const [slowAt, setSlowAt] = useState<number | null>(null);
  const [printedAt, setPrintedAt] = useState(0);

  useEffect(() => {
    if (!start.isPending) return;
    const submitted = start.submittedAt;
    const timer = setTimeout(() => setSlowAt(submitted), SLOW_START_MS);
    return () => clearTimeout(timer);
  }, [start.isPending, start.submittedAt]);
  const slow = start.isPending && slowAt === start.submittedAt;

  const ready = answer?.kind === "ready" ? answer.preview : null;
  // After a job the numbers changed: Start waits for a preview that was read after it.
  const freshEnough = ready !== null && previewQuery.dataUpdatedAt >= printedAt;
  const blocked = prefix.state === "mismatch";
  // A read in the background (the tab came back) does not turn Start off: a disabled button drops the keyboard focus, and the numbers
  // it shows are the ones a press sends. A press that meets other numbers sends nothing (see `press`).
  const canStart = request !== null && ready !== null && freshEnough && !down && !blocked && !start.isPending && !settled.pending;

  /** What the person is looking at: the choice and the numbers. A press is made on exactly this. */
  const signature = (r: AsnPreviewIn | null, p: AsnPreview | null): string => JSON.stringify([r, p?.count ?? null, p?.numbers ?? null]);
  // What was shown when the press began (pointer down, key down): the release may come after a read has changed the numbers.
  const shownAtPress = useRef<string | null>(null);
  // The question after a lost answer: what it was asked about, so a yes sends that and nothing else.
  const [asking, setAsking] = useState<{ request: AsnPreviewIn; ready: AsnPreview } | null>(null);

  /** The numbers changed between the press and the decision: nothing is sent, and the page already shows the new ones. */
  const numbersMoved = () => {
    answered.current = true;
    setRefusal({ text: t`The numbers changed as you pressed the button. The new ones are shown now: check them, then press it again.`, stale: true });
  };

  const press = () => {
    // One press, one request: a second press while the first is out, or while its answer is unknown, never reaches the hub.
    if (pressed.current || !canStart || request === null || ready === null) return;
    const now = signature(request, ready);
    const began = shownAtPress.current ?? now;
    shownAtPress.current = null;
    if (began !== now) {
      numbersMoved();
      return;
    }
    if (prefix.needsConfirmation) {
      setConfirming(true);
      return;
    }
    // A start of this series whose answer never came may exist: one short question before a second sheet is printed.
    if (lost) {
      setAsking({ request, ready });
      return;
    }
    send(request, ready);
  };

  const askedYes = () => {
    const held = asking;
    setAsking(null);
    if (held === null) return;
    if (pressed.current || start.isPending || request === null || ready === null || signature(held.request, held.ready) !== signature(request, ready)) {
      numbersMoved();
      return;
    }
    send(held.request, held.ready);
  };

  const send = (request: AsnPreviewIn, ready: AsnPreview) => {
    // The time of the press and of the clocks, taken now: the marker of a lost answer holds these, not the time of the failure.
    const pressedAt = Date.now();
    const offset = hubClockOffsetMs() ?? 0;
    pressed.current = true;
    setRefusal(null);
    setRoom(null);
    setResult(null);
    const marker = { connection: request.connection, series: request.series, at: pressedAt, count: ready.count, offset };
    start.mutate({ body: jobRequest(request, ready), marker }, {
      onSuccess: (out) => {
        answered.current = true;
        setPrintedAt(Date.now());
        setResult(out);
      },
      onError: (failure) => {
        answered.current = true;
        // The marker of the request stays and the warning shows: the next preview would give the next numbers and a second
        // sheet would print.
        if (startOutcomeUnknown(failure)) return;
        const fresh = stalePreviewOf(failure);
        if (fresh?.kind === "ready") client.setQueryData(previewKey(request), fresh);
        else if (fresh) void client.invalidateQueries({ queryKey: previewKey(request) });
        if (failure instanceof ApiError && failure.code === "asn_prefix_unconfirmed") setConfirming(true);
        setRefusal({ text: errorText(failure), stale: fresh !== null });
        const left = failure instanceof ApiError && failure.code === "asn_count_above_room" ? failure.errorDetail?.room : undefined;
        setRoom(typeof left === "number" && Number.isInteger(left) && left >= 1 ? left : null);
        // A refusal says what the hub holds now: read it again.
        refreshAfterRefusal(client);
      },
      onSettled: () => {
        pressed.current = false;
      },
    });
  };

  // The note of a refused job, and the count it offered, were about the choice it was made on: another choice takes both away.
  const chosen =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      setRefusal(null);
      setRoom(null);
      set(value);
    };

  // A series list that failed for one connection: said at the top, and the other connections stay usable.
  const failure = series.errorKind === "series" ? <LoadFailure kind="series" error={series.error} onRetry={series.retry} /> : null;
  if (entries.length === 0) {
    return (
      <div className="flex flex-col gap-6">
        <Header connection={connection} />
        {failure}
        <SeriesPicker entries={entries} selected={null} onSelect={() => {}} noSeries={noSeries} />
      </div>
    );
  }

  const total = type ? type.geometry.cols * type.geometry.rows : 0;
  const idCell = type ? (type.id_cell !== null && type.id_cell >= 1 && type.id_cell <= total ? type.id_cell : 1) : null;
  const shownCount = ready?.count ?? (mode === "use_up" ? (startedSheet?.free_cells ?? 0) : complete ? capacity : (typed ?? 0));
  const usedCells = mode === "use_up" ? (sheetRead.data?.cells.map((c) => c.cell) ?? []) : [];
  const map = type ? planCells(total, usedCells, shownCount, mode === "use_up" ? null : idCell) : null;
  const startText =
    type === null
      ? t`Print labels`
      : mode === "use_up" && startedSheet
      ? plural(shownCount, { one: `Print # label onto ${startedSheet.code}`, other: `Print # labels onto ${startedSheet.code}` })
      : plural(shownCount, { one: "Print # label onto a new sheet", other: "Print # labels onto a new sheet" });

  return (
    <div className="flex flex-col gap-6 max-lg:pb-48">
      <Header connection={connection && down ? { ...connection, state: "not_reachable" } : connection} />
      {failure}
      {down ? (
        <Callout tone="warn" alert title={t`Paperless did not answer.`}>
          <p>{t`Free numbers are always checked live against Paperless, so nothing can be printed right now. Nothing was reserved. This page asks again every 20 seconds, and the print button comes back by itself.`}</p>
          <Button
            className={`${SECONDARY_BUTTON} mt-2`}
            onPress={() => {
              void previewQuery.refetch();
              series.checkAgain();
            }}
          >
            {t`Check again`}
          </Button>
        </Callout>
      ) : null}
      {entries.some((e) => e.stalled) ? <StillReading onAsk={series.askAgain} /> : null}
      <ConnectionWarnings connection={connection} />
      {/* What the press on Start answered. It stands at the top, Start at the bottom: the page scrolls it into view (see below). */}
      <div ref={notes} tabIndex={-1} className="flex scroll-mt-20 flex-col gap-6 outline-none empty:hidden">
      {lost ? (
        <Callout tone="bad" alert title={t`No answer came back.`}>
          <p>{t`The hub may have started the job. Look at the Jobs page before you print again: a second press would print a second sheet with other numbers.`}</p>
          {since.length > 0 ? (
            <div className="mt-2 flex flex-col gap-1">
              <p className="font-bold">{plural(since.length, { one: "This may be your job", other: "One of these may be your job" })}</p>
              <ul className="m-0 flex list-none flex-col gap-1 p-0">
                {since.map((j) => (
                  <li key={j.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span>
                      {[
                        dateTime(j.createdAt),
                        entries.find((e) => e.connection.id === j.connection && e.series.id === j.series)?.series.name ?? "",
                        j.count === null ? "" : plural(j.count, { one: "# label", other: "# labels" }),
                      ]
                        .filter((part) => part !== "")
                        .join(" · ")}
                    </span>
                    <Link to="/jobs/$jobId" params={{ jobId: j.id }} className={LINK_LINE}>
                      {t`Open job`}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          <p className="mt-2 font-bold">{t`What happened?`}</p>
          <div className="mt-1 flex flex-wrap gap-3">
            <Link to="/jobs" className={SECONDARY_BUTTON}>
              {t`Open Jobs`}
            </Link>
            <Button
              className={SECONDARY_BUTTON}
              onPress={() => settleStarts(here)}
            >
              {t`Nothing was started`}
            </Button>
            <Button
              className={SECONDARY_BUTTON}
              onPress={() => {
                settleStarts(here);
                // A job exists: the numbers, the sheets and the previews moved on.
                refreshAfterJob(client);
              }}
            >
              {t`A job was started`}
            </Button>
          </div>
        </Callout>
      ) : null}
      {refusal ? (
        <Callout tone={refusal.stale ? "warn" : "bad"} alert title={refusal.stale ? t`The numbers changed` : t`The job was not started`}>
          {refusal.text}
        </Callout>
      ) : null}
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_28rem]">
        <div className="flex min-w-0 flex-col gap-4">
          <SeriesPicker entries={entries} selected={selected?.key ?? null} onSelect={chosen(setSeriesPick)} noSeries={noSeries} />

          <section aria-labelledby="asn-sheet-h" className={`${PANEL} flex flex-col gap-4`}>
            <h2 id="asn-sheet-h" className={SECTION_HEADING}>
              {t`Sheet`}
            </h2>
            {typeStatus !== "ready" ? (
              <SheetTypeNote status={typeStatus} onRetry={retryTypes} />
            ) : (
              <>
                <div className="flex flex-col gap-1.5">
                  <SelectField
                    label={t`Sheet type`}
                    value={type?.key ?? ""}
                    wideList
                    wrapValue
                    // The field shows the name and the size; the count per sheet is the line under it in the list, so a long catalogue name
                    // never cuts it off ("189 per sh…").
                    options={offered.map((x) => ({
                      id: x.key,
                      label: `${typeLabel(x)} · ${formatMm(x.geometry.label_w, i18n.locale)} × ${formatMm(x.geometry.label_h, i18n.locale)}`,
                      description: plural(x.geometry.cols * x.geometry.rows, { one: "# per sheet", other: "# per sheet" }),
                    }))}
                    onChange={chosen((key: string) => {
                      setTypePick(key);
                      rememberedType.set(key);
                      setSheetPick(null);
                    })}
                  />
                  <p className="text-small text-ink-2">{t`Only sheet types whose labels can carry a QR code are offered. ASN labels print on sheets, never on tape or QL rolls.`}</p>
                </div>
                <RadioGroup aria-label={t`Which sheet`} value={mode} onChange={chosen((v: string) => setModePick(v as "new" | "use_up"))} className="flex flex-col gap-2">
                  <RadioCard value="new" title={t`Prepare a new sheet`}>
                    {t`A fresh sheet of this type, printed completely or partly. The rest stays free for later.`}
                  </RadioCard>
                  <RadioCard value="use_up" title={t`Use up a started sheet`} isDisabled={started.length === 0}>
                    {!sheetsMissing
                      ? started.length === 0
                        ? t`There is no started ASN sheet of this type with a free cell.`
                        : t`Fills every free cell of a partly used sheet, so it is finished.`
                      : sheetsRead.isError
                        ? t`The started sheets could not be read.`
                        : t`Looking for started sheets…`}
                  </RadioCard>
                </RadioGroup>
                {sheetsMissing && sheetsRead.isError ? (
                  <Button className={`${SECONDARY_BUTTON} self-start`} onPress={() => void sheetsRead.refetch()}>
                    {t`Read the sheets again`}
                  </Button>
                ) : null}
                {mode === "new" ? (
                  <div className="flex flex-col gap-3">
                    <RadioGroup aria-label={t`How much`} orientation="horizontal" value={complete ? "complete" : "partly"} onChange={chosen((v: string) => setComplete(v === "complete"))} className="flex min-h-11 items-stretch gap-1 self-start rounded-r2 border border-line-strong bg-surface p-0.5">
                      <SegmentOption value="complete">{t`Complete sheet (${capacity})`}</SegmentOption>
                      <SegmentOption value="partly">{t`Partly`}</SegmentOption>
                    </RadioGroup>
                    {!complete ? (
                      <div ref={countField} className="scroll-mt-20 max-lg:scroll-mb-44">
                        <TextInput
                          label={t`How many labels`}
                          value={countText}
                          onChange={chosen(setCountText)}
                          inputMode="numeric"
                          mono
                          invalid={!countValid || room !== null}
                          validationBehavior="aria"
                          description={
                            room !== null
                              ? plural(room, { one: "Only # label fits on this sheet.", other: "Only # labels fit on this sheet." })
                              : countValid && typed !== null
                                ? `${plural(typed, { one: "The sheet then holds # label and its sheet code.", other: "The sheet then holds # labels and its sheet code." })} ${plural(Math.max(0, capacity - typed), { one: "# cell stays free.", other: "# cells stay free." })} ${t`At most ${capacity}.`}`
                                : t`Enter a whole number from 1 to ${capacity}.`
                          }
                        />
                        {room !== null ? (
                          <Button
                            className={`${SECONDARY_BUTTON} mt-2`}
                            onPress={() => {
                              setCountText(String(room));
                              setRoom(null);
                              setRefusal(null);
                            }}
                          >
                            {t`Use ${room}`}
                          </Button>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                ) : (
                  <RadioGroup aria-label={t`Started sheets`} value={startedSheet?.id ?? ""} onChange={chosen(setSheetPick)} className="flex flex-col gap-2">
                    {started.map((s) => (
                      <RadioCard key={s.id} value={s.id} title={<span className="font-mono">{s.code}</span>}>
                        {s.last_printed_at ? `${freeCells(s)} · ${t`last printed ${date(s.last_printed_at)}`}` : freeCells(s)}
                      </RadioCard>
                    ))}
                  </RadioGroup>
                )}
              </>
            )}
          </section>

          <section aria-labelledby="asn-numbers-h" className={`${PANEL} flex flex-col gap-4`}>
            <h2 id="asn-numbers-h" className={SECTION_HEADING}>
              {t`Numbers`}
            </h2>
            <NumbersChoice entry={selected} value={effectiveNumberMode} onChange={chosen(setNumberMode)} />
            {selected ? <PrefixRows entry={selected} state={prefix} onConfirm={() => setConfirming(true)} /> : null}
          </section>

          <section aria-labelledby="asn-printer-h" className={`${PANEL} flex flex-col gap-3`}>
            <h2 id="asn-printer-h" className={SECTION_HEADING}>
              {t`Printer`}
            </h2>
            <SelectField
              label={t`Page printer`}
              value={printer?.id ?? ""}
              options={printers.map((p) => ({ id: p.id, label: p.name }))}
              onChange={chosen(setPrinterPick)}
              placeholder={!printersMissing ? t`No page printer is enabled` : printersRead.isError ? t`Not read` : t`Reading the printers…`}
            />
            {printersMissing && printersRead.isError ? (
              <div className="flex flex-col items-start gap-2">
                <p role="alert" className="text-small font-bold text-bad">
                  {t`The printers could not be read.`}
                </p>
                <Button className={SECONDARY_BUTTON} onPress={() => void printersRead.refetch()}>
                  {t`Read the printers again`}
                </Button>
              </div>
            ) : null}
            <p className="text-small text-ink-2">{t`Page printers only. Prints over IPP, no browser print dialog. Calibration of this printer is applied.`}</p>
          </section>
        </div>

        <aside aria-label={t`What will be printed`} className="flex min-w-0 flex-col gap-4">
          {result ? (
            <div ref={resultBox} tabIndex={-1} className="outline-none">
              <PrintResult pages={result.pages} {...(printer ? { printerId: printer.id } : {})} />
            </div>
          ) : null}
          <section aria-labelledby="asn-preview-h" className={`${PANEL} flex flex-col gap-3`}>
            <h2 id="asn-preview-h" className={SECTION_HEADING}>
              {t`What will be printed`}
            </h2>
            {/* The height of the numbers and their line, so the map and Start below do not jump when the read finishes. */}
            <div className="min-h-24">
              <PreviewBody
                entry={selected}
                ready={ready}
                loading={request !== null && ready === null && previewError === null && !down}
                reading={answer?.kind === "reading"}
                stalled={answer?.kind === "reading" && answer.tooLong}
                onAsk={() => {
                  if (settled.value) restartReading(previewKey(settled.value));
                  void previewQuery.refetch();
                }}
                down={down}
                error={previewError && previewError.code !== "integration_lookup_failed" ? errorText(previewError) : null}
                incomplete={request === null}
                noType={typeStatus !== "ready"}
                noPrinter={printer === null}
                mode={mode}
                freeCells={startedSheet?.free_cells ?? 0}
                checkedAt={previewQuery.dataUpdatedAt}
              />
            </div>
            {map && type && !down ? (
              <AsnSheetMap geometry={type.geometry} state={map} label={mode === "use_up" && startedSheet ? startedSheet.code : t`New sheet`} />
            ) : null}
            <div className={ACTION_BAR_PHONE_CLASS}>
              <Button isDisabled={!canStart} onPressStart={() => (shownAtPress.current = signature(request, ready))} onPress={press} {...(ready ? { "aria-describedby": "asn-start-note" } : {})} className={START_BUTTON}>
                {start.isPending ? t`Starting…` : startText}
              </Button>
              {slow ? (
                <p role="status" className="mt-2 text-small text-ink-2">
                  {t`This takes a moment: the hub asks Paperless and reserves the numbers. Do not press the button again.`}
                </p>
              ) : null}
            </div>
            {ready ? (
              <p id="asn-start-note" className="text-small text-ink-2">
                {t`Printing holds these numbers for the job. They count as printed, not yet scanned, once the page is out. If nothing was printed they are free again; if a page may have been printed they stay held, and you settle them on the numbers page.`}
              </p>
            ) : null}
          </section>
        </aside>
      </div>
      <ModalDialog title={t`Print another sheet?`} alert isOpen={asking !== null} onClose={() => setAsking(null)}>
        <p>{t`The last print of this series got no answer, so its job may exist. Another press prints a second sheet with other numbers.`}</p>
        <QuestionButtons danger={t`Print another sheet`} onDanger={askedYes} safe={t`Do not print`} onSafe={() => setAsking(null)} />
      </ModalDialog>
      {/* A mismatch has nothing to confirm, and the dialog must not be a second reader of it: a mismatch is read again on every new reader. */}
      {connection && prefix.check && prefix.check.state !== "mismatch" ? <PrefixConfirmDialog connection={connection.id} prefix={prefix.check.configured} isOpen={confirming} onClose={() => setConfirming(false)} /> : null}
    </div>
  );
}

function Header({ connection }: { connection: SeriesEntry["connection"] | null }) {
  const { t } = useLingui();
  return (
    <div className="flex flex-col gap-2">
      <Crumbs here={t`Print ASN labels`} />
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="text-title font-bold">{t`Paperless`}</h1>
        <ConnectionBadge connection={connection ?? undefined} />
      </header>
    </div>
  );
}

/**
 * The sheet panel when there is no type to choose: the list is still on its way, it could not be read, or the hub has none that
 * fits. Each says its own thing and shows no field, so nothing asks for a count on a sheet that does not exist.
 */
function SheetTypeNote({ status, onRetry }: { status: Exclude<SheetTypeStatus, "ready">; onRetry: () => void }) {
  const { t } = useLingui();
  if (status === "loading") {
    return (
      <p role="status" className="flex min-h-11 items-center text-ink-2">
        {t`Reading the sheet types…`}
      </p>
    );
  }
  if (status === "failed") {
    return (
      <Callout tone="warn" title={t`The sheet types could not be read.`}>
        <p>{t`The hub did not answer the list of sheet types. Nothing is lost: ask again.`}</p>
        <Button className={`${SECONDARY_BUTTON} mt-2`} onPress={onRetry}>
          {t`Try again`}
        </Button>
      </Callout>
    );
  }
  return (
    <Callout tone="info" title={t`No sheet type can carry a QR code`}>
      <p>{t`An ASN label needs a sheet type whose labels are big enough for a QR code, not round and not archived. ASN labels print on sheets, never on tape or QL rolls.`}</p>
      <Link to="/sheets/archive" className={LINK_LINE}>
        {t`Open the sheet archive`}
      </Link>
    </Callout>
  );
}

/** One half of the segmented control: ink-filled when chosen, quiet otherwise; 40 px tall inside a 44 px group. */
function SegmentOption({ value, children }: { value: string; children: React.ReactNode }) {
  return (
    <Radio
      value={value}
      className="press flex min-h-10 cursor-default items-center justify-center rounded-r1 px-3 text-center text-small font-bold text-ink-2 select-none [touch-action:manipulation] transition-colors duration-150 data-[selected]:bg-ink data-[selected]:text-surface data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link"
    >
      {children}
    </Radio>
  );
}

function NumbersChoice({ entry, value, onChange }: { entry: SeriesEntry | null; value: "fill_gaps" | "continue"; onChange: (v: "fill_gaps" | "continue") => void }) {
  const { t } = useLingui();
  const summary = entry?.summary ?? null;
  const gaps = summary?.gaps ?? null;
  const startsAt = entry && summary ? labelText(entry.head, entry.series.padding, summary.highest === null ? entry.series.range_from : summary.highest + 1) : null;
  return (
    <RadioGroup aria-label={t`Numbering`} value={value} onChange={(v) => onChange(v as "fill_gaps" | "continue")} className="flex flex-col gap-2">
      <RadioCard value="fill_gaps" title={t`Fill gaps`}>
        {gaps === null
          ? t`Prints the free numbers below the highest one first, then continues. Pick this when gaps are not on purpose.`
          : gaps === 0
            ? t`There is no gap below the highest number, so it just continues. Pick this when gaps are not on purpose.`
            : t`Prints the free numbers below the highest one first (${gaps} here), then continues. Pick this when gaps are not on purpose.`}
      </RadioCard>
      <RadioCard value="continue" title={t`Only continue after the highest number`} isDisabled={summary?.continue_exhausted === true}>
        {summary?.continue_exhausted === true
          ? t`Nothing is left above the highest number of this series.`
          : startsAt
            ? t`Leaves gaps alone, for example numbers of deleted documents. Starts at ${startsAt}.`
            : t`Leaves gaps alone, for example numbers of deleted documents.`}
      </RadioCard>
    </RadioGroup>
  );
}

function PreviewBody({
  entry,
  ready,
  loading,
  reading,
  stalled,
  onAsk,
  down,
  error,
  incomplete,
  noType,
  noPrinter,
  mode,
  freeCells,
  checkedAt,
}: {
  entry: SeriesEntry | null;
  ready: AsnPreview | null;
  loading: boolean;
  reading: boolean;
  stalled: boolean;
  onAsk: () => void;
  down: boolean;
  error: string | null;
  incomplete: boolean;
  noType: boolean;
  noPrinter: boolean;
  mode: "new" | "use_up";
  freeCells: number;
  checkedAt: number;
}) {
  const { t } = useLingui();
  const ago = useAgo(checkedAt > 0 ? new Date(checkedAt).toISOString() : null);
  if (down) return <p className="text-ink-2">{t`Not available while Paperless does not answer.`}</p>;
  const failure = error ? (
    <p role="alert" className="font-bold text-bad [overflow-wrap:anywhere]">
      {error}
    </p>
  ) : null;
  // A read in the background can fail while the numbers of the last one are held, and Start sends those: they stay on screen
  // with the error beside them.
  if (failure && (ready === null || entry === null)) return failure;
  if (failure && ready !== null) {
    return (
      <div className="flex flex-col gap-2">
        {failure}
        <NumbersLine preview={ready} mode={mode} freeCells={freeCells} ago={ago} />
      </div>
    );
  }
  if (noType) return <p className="text-ink-2">{t`The numbers appear as soon as there is a sheet type to print on.`}</p>;
  // Without a printer there is nothing to ask for, whatever the count says: it is not the count that is missing.
  if (noPrinter) return <p className="text-ink-2">{t`The numbers appear as soon as there is a page printer to print on.`}</p>;
  if (incomplete) return <p className="text-ink-2">{t`Choose how many labels to print to see their numbers.`}</p>;
  if (stalled) return <StillReading onAsk={onAsk} />;
  if (reading || loading || ready === null || entry === null) {
    return (
      <p role="status" className="text-ink-2">
        {reading ? t`Paperless holds many documents: the numbers are still being read. This page asks again by itself.` : t`Reading the numbers from Paperless…`}
      </p>
    );
  }
  return <NumbersLine preview={ready} mode={mode} freeCells={freeCells} ago={ago} />;
}
