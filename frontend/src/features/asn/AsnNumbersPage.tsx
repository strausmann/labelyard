// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { useInfo } from "../../app/session";
import { useCanPrint, useIsAdmin } from "../integrations/api";
import { SelectField } from "../settings/controls";
import { SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { numbersKey, restartReading, useAsnNumbers, useMarkLost, type AsnNumbers, type NumberChange, type StaleNumber } from "./api";
import { useDateText, useDateTimeText } from "./dates";
import { entryKey, useSeriesEntries, type SeriesEntry } from "./entries";
import { useAsnErrorText } from "./errors";
import { Callout, ConnectionBadge, Crumbs, LINK_LINE, LoadFailure, NeedsPrintKey, StillReading, useAgo } from "./parts";
import { ReleaseDialog } from "./ReleaseDialog";
import { NoSeriesNote } from "./SeriesPicker";
import { freeSegments, freeWords, labelText, type Segment } from "./text";

const numbersRoute = getRouteApi("/asn");

/** How many stale numbers the list shows before "Show the other numbers": a whole sheet is a long list. */
export const STALE_SHOWN = 6;

/** The numbers page; a key below the print scope reads why it cannot use it and the hub is not asked for anything. */
export function AsnNumbersPage() {
  return useCanPrint() ? <NumbersPage /> : <NeedsPrintKey />;
}

function NumbersPage() {
  const { t } = useLingui();
  const info = useInfo();
  const search = numbersRoute.useSearch();
  const series = useSeriesEntries();
  const admin = useIsAdmin();

  if (info.isPending || series.loading) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (info.data?.features.asn === true && series.errorKind === "connections") {
    return (
      <div className="flex flex-col gap-4">
        <Crumbs here={t`ASN numbers`} />
        <LoadFailure kind="connections" error={series.error} onRetry={series.retry} />
      </div>
    );
  }
  if (info.data?.features.asn !== true || series.connections.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        <Crumbs here={t`ASN numbers`} />
        <Callout tone="info" title={t`Paperless ASN is not available`}>
          <p>{t`It needs a Paperless connection and at least one enabled page printer.`}</p>
          {admin ? (
            <Link to="/settings/integrations/$app/$tab" params={{ app: "paperless", tab: "connection" }} className={LINK_LINE}>
              {t`Set up Paperless`}
            </Link>
          ) : null}
        </Callout>
      </div>
    );
  }
  return <Numbers series={series} initial={search.connection && search.series ? entryKey(search.connection, search.series) : null} />;
}

type Series = ReturnType<typeof useSeriesEntries>;

function Numbers({ series, initial }: { series: Series; initial: string | null }) {
  const { t } = useLingui();
  const { entries, noSeries, connections } = series;  const [pick, setPick] = useState<string | null>(initial);
  const selected: SeriesEntry | null = entries.find((e) => e.key === pick) ?? entries[0] ?? null;
  const connection = selected?.connection ?? null;
  const query = useAsnNumbers(connection?.id ?? null, selected?.series.id ?? null);
  const errorText = useAsnErrorText();
  const answer = query.data;

  const connectionOptions = connections.filter((c) => entries.some((e) => e.connection.id === c.id)).map((c) => ({ id: c.id, label: c.name }));
  const seriesOptions = entries.filter((e) => e.connection.id === connection?.id).map((e) => ({ id: e.key, label: e.series.name }));

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Crumbs here={t`ASN numbers`} />
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-title font-bold">{t`Paperless`}</h1>
          <ConnectionBadge connection={connection && answer?.kind === "down" ? { ...connection, state: "not_reachable" } : (connection ?? undefined)} />
        </header>
      </div>

      {series.errorKind === "series" ? <LoadFailure kind="series" error={series.error} onRetry={series.retry} /> : null}
      {entries.length === 0 ? (
        <NoSeriesNote connections={noSeries} />
      ) : (
        <>
          {/* One row on a desktop, bottoms aligned: the heading is as tall as the controls, so its text stands on their middle line. A phone stacks them. */}
          <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between sm:gap-x-4">
            <div className="flex min-w-0 flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
              <h2 className={`${SECTION_HEADING} flex min-h-11 items-center sm:pr-1`}>{t`Numbers`}</h2>
              {connectionOptions.length > 1 ? (
                <div className="w-full sm:w-56">
                  <SelectField
                    label={t`Connection`}
                    value={connection?.id ?? ""}
                    options={connectionOptions}
                    onChange={(id) => setPick(entries.find((e) => e.connection.id === id)?.key ?? null)}
                  />
                </div>
              ) : null}
              {seriesOptions.length > 1 ? (
                <div className="w-full sm:w-56">
                  <SelectField label={t`Series`} value={selected?.key ?? ""} options={seriesOptions} onChange={setPick} />
                </div>
              ) : null}
            </div>
            {selected ? (
              <Link to="/asn/print" search={{ connection: selected.connection.id, series: selected.series.id }} className={`${PRIMARY_BUTTON} gap-2 max-sm:w-full`}>
                <span aria-hidden="true">+</span>
                {t`Print ASN labels`}
              </Link>
            ) : null}
          </div>

          {query.isError ? (
            <Callout tone="bad" alert title={t`The numbers could not be read.`}>
              {errorText(query.error)}
            </Callout>
          ) : answer === undefined ? (
            <p role="status" className="text-ink-2">
              {t`Reading the numbers from Paperless…`}
            </p>
          ) : answer.kind === "reading" && answer.tooLong ? (
            <StillReading
              onAsk={() => {
                if (connection && selected) restartReading(numbersKey(connection.id, selected.series.id));
                void query.refetch();
              }}
            />
          ) : answer.kind === "reading" ? (
            <p role="status" className="text-ink-2">
              {t`Paperless holds many documents: the numbers are still being read. This page asks again by itself.`}
            </p>
          ) : answer.kind === "down" ? (
            <Down lastKnown={answer.lastKnown} entry={selected} />
          ) : (
            <Ready numbers={answer.numbers} entry={selected} live />
          )}
        </>
      )}
    </div>
  );
}

/** Paperless did not answer: a calm message, and with it the last numbers the hub read, marked with their time. Never used to print. */
function Down({ lastKnown, entry }: { lastKnown: { read_at: string; numbers: AsnNumbers } | null; entry: SeriesEntry | null }) {
  const { t } = useLingui();
  const time = useDateTimeText()(lastKnown?.read_at ?? "");
  return (
    <div className="flex flex-col gap-6">
      <Callout tone="warn" alert title={t`Paperless did not answer.`}>
        {lastKnown
          ? t`The assigned numbers below are from the last check, ${time}. They are not live, and nothing is printed from them until Paperless answers.`
          : t`The hub has no earlier reading of this series to show. This page asks again by itself.`}
      </Callout>
      {lastKnown ? <Ready numbers={lastKnown.numbers} entry={entry} live={false} readAt={lastKnown.read_at} /> : null}
    </div>
  );
}

/** The free numbers as running text, each group in one piece: a number is never split from its range or from "everything from". */
function FreeList({ segments }: { segments: readonly Segment[] }) {
  return (
    <>
      {segments.map((segment, i) => (
        <span key={i}>
          {i === 0 ? "" : (segment.lead ?? ", ")}
          <span className="whitespace-nowrap">{segment.text}</span>
        </span>
      ))}
    </>
  );
}

function Tile({ value, title, children }: { value: string; title: string; children: React.ReactNode }) {
  return (
    <div role="listitem" className="flex min-w-0 flex-col gap-1 rounded-r3 bg-sunken p-4">
      <span className="text-3xl font-bold tabular-nums leading-tight [overflow-wrap:anywhere]">{value}</span>
      <span className="text-small text-ink-2 [overflow-wrap:anywhere]">
        <b className="text-ink">{title}</b> · {children}
      </span>
    </div>
  );
}

function Ready({ numbers, entry, live, readAt }: { numbers: AsnNumbers; entry: SeriesEntry | null; live: boolean; readAt?: string }) {
  const { t, i18n } = useLingui();
  const ago = useAgo(live ? numbers.checked_at : null);
  const time = useDateTimeText()(readAt ?? "");
  const { counts } = numbers;
  const range = entry?.series;
  const gaps = counts.gaps ?? 0;
  const freeParts = freeSegments(numbers.free, numbers.padding, freeWords());
  const exhausted = numbers.exhausted;
  // Where the free numbers go on without a gap; `null` when the series reaches the end of its range. Numbers above the range
  // may belong to another series, so nothing past it is ever called free.
  const openFrom = exhausted ? null : numbers.free.open_from;
  const freeValue = exhausted ? i18n.number(0) : openFrom === null ? i18n.number(gaps) : gaps > 0 ? t`${i18n.number(gaps)} + open end` : t`Open end`;
  const highest = numbers.highest;
  const assigned = counts.assigned;

  return (
    <div className="flex flex-col gap-6">
      <div role="list" aria-label={t`The sets of numbers`} className="grid gap-3 sm:grid-cols-3">
        <Tile value={assigned === null ? "—" : i18n.number(assigned)} title={t`Assigned`}>
          {live ? (ago ? t`in Paperless, checked ${ago}` : t`in Paperless`) : t`in Paperless, last known at ${time} (not live)`}
        </Tile>
        <Tile value={i18n.number(counts.printed)} title={t`Printed, not yet scanned`}>
          {plural(counts.printed_sheets, { one: "on # sheet", other: "on # sheets" })}
        </Tile>
        <Tile value={freeValue} title={t`Free`}>
          {exhausted || freeParts.length === 0 ? t`no free number left in this range` : <FreeList segments={freeParts} />}
        </Tile>
      </div>

      <NumberLine numbers={numbers} range={range ?? null} />
      <p className="m-0 -mt-3 text-small text-ink-2">
        {range && highest !== null
          ? openFrom !== null
            ? openFrom === range.range_to
              ? t`Numbers ${i18n.number(range.range_from)} to ${i18n.number(highest)}, highest number so far. ${i18n.number(openFrom)} is still free.`
              :t`Numbers ${i18n.number(range.range_from)} to ${i18n.number(highest)}, highest number so far. Everything from ${i18n.number(openFrom)} to ${i18n.number(range.range_to)} is free.`
            : t`Numbers ${i18n.number(range.range_from)} to ${i18n.number(highest)}, highest number so far. Nothing above it is left in this range.`
          : range
            ? t`No number of ${i18n.number(range.range_from)} to ${i18n.number(range.range_to)} is in use yet. Everything in this range is free.`
            : null}
      </p>

      {/* Keyed by the series: a notice or "show all" of one series must not stay under another. */}
      <StaleSection key={entry?.key ?? ""} numbers={numbers} live={live} connection={entry?.connection.id ?? ""} />

      <section aria-labelledby="asn-lost-h" className="flex flex-col gap-2 rounded-r3 bg-sunken p-4">
        <h2 id="asn-lost-h" className={SECTION_HEADING}>
          {t`Lost`}
        </h2>
        {counts.lost === 0 ? (
          <p className="m-0 text-ink-2">{t`No number is marked lost.`}</p>
        ) : (
          <p className="m-0 [overflow-wrap:anywhere]">
            {plural(counts.lost, { one: "# number:", other: "# numbers:" })}{" "}
            {numbers.lost_numbers.map((n, i) => (
              <span key={n}>
                {i > 0 ? ", " : ""}
                <code className="font-mono">{labelText(numbers.head, numbers.padding, n)}</code>
              </span>
            ))}
            {counts.lost > numbers.lost_numbers.length ? ` ${t`and ${i18n.number(counts.lost - numbers.lost_numbers.length)} more`}` : ""}
            {". "}
            {t`They never appear in a later job.`}
          </p>
        )}
      </section>
    </div>
  );
}

/**
 * The four sets as one bar: the widths are the counts (the hub sends counts, not positions). The legend does not rely on
 * colour alone: hatching, an outline, solid black. A set that is not empty is at least 3 px wide, so a lost number shows.
 */
function NumberLine({ numbers, range }: { numbers: AsnNumbers; range: SeriesEntry["series"] | null }) {
  const { t, i18n } = useLingui();
  const { counts } = numbers;
  const assigned = counts.assigned ?? 0;
  const gaps = counts.gaps ?? 0;
  const parts = [assigned, counts.printed, gaps, counts.lost];
  const sum = parts.reduce((a, b) => a + b, 0);
  const share = (n: number) => (sum === 0 ? 0 : (n / sum) * 100);
  const [a, p, g, l] = parts;
  const from = range?.range_from ?? 1;
  const freeGaps = plural(gaps, { one: "# free gap", other: "# free gaps" });
  // Without a highest number the series holds nothing: "1 to 0" says nothing to anybody, so the range is named instead.
  const label =
    numbers.highest === null
      ? t`Number line ${i18n.number(from)} to ${i18n.number(range?.range_to ?? from)}: no number is in use yet`
      : t`Number line ${i18n.number(from)} to ${i18n.number(numbers.highest)}: ${i18n.number(assigned)} assigned, ${i18n.number(counts.printed)} printed not yet scanned, ${freeGaps}, ${i18n.number(counts.lost)} lost`;
  const seg = (n: number, cls: string, style?: React.CSSProperties) =>
    n > 0 ? <span className={`block h-full ${cls}`} style={{ width: `max(3px, ${share(n)}%)`, ...style }} /> : null;
  return (
    <div className="flex flex-col gap-2">
      <div role="img" aria-label={label} className="flex h-6 w-full overflow-hidden rounded-r1 border border-line-strong bg-surface">
        {seg(a!, "bg-link")}
        {seg(g!, "border-x-2 border-ok bg-surface")}
        {seg(p!, "bg-info-soft [background-image:repeating-linear-gradient(135deg,var(--info-soft)_0_4px,var(--surface)_4px_8px)]")}
        {seg(l!, "bg-ink")}
      </div>
      <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-small">
        <Legend swatch="bg-link">{t`Assigned`}</Legend>
        <Legend swatch="border border-line-strong [background-image:repeating-linear-gradient(135deg,var(--info-soft)_0_4px,var(--surface)_4px_8px)]">{t`Printed, not yet scanned`}</Legend>
        <Legend swatch="border-2 border-ok bg-surface">{t`Free gap`}</Legend>
        <Legend swatch="bg-ink">{t`Lost`}</Legend>
      </ul>
    </div>
  );
}

function Legend({ swatch, children }: { swatch: string; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-2">
      <span aria-hidden="true" className={`inline-block size-3 rounded-sm ${swatch}`} />
      {children}
    </li>
  );
}

type Notice = { tone: "ok" | "bad"; text: string } | null;

function StaleSection({ numbers, live, connection }: { numbers: AsnNumbers; live: boolean; connection: string }) {
  const { t, i18n } = useLingui();
  const errorText = useAsnErrorText();
  const lost = useMarkLost(connection);
  const [notice, setNotice] = useState<Notice>(null);
  const [releasing, setReleasing] = useState<StaleNumber | null>(null);
  const [showAll, setShowAll] = useState(false);
  // The row of a number that was marked lost or released is gone with it, and the focus with the row: the notice takes it.
  const noticeRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (notice) noticeRef.current?.focus({ preventScroll: true });
  }, [notice]);
  const rows = numbers.stale ?? [];
  const reported = grouped(rows.filter((r) => r.reason === "reported_not_printed"));
  const old = grouped(rows.filter((r) => r.reason === "not_scanned"));
  const days = numbers.stale_days;
  const textOf = (n: number) => labelText(numbers.head, numbers.padding, n);

  const changed = (change: NumberChange, verb: "lost" | "released") => {
    const text = textOf(change.number);
    const sheet = change.sheet_code;
    const cell = change.cell;
    const where = sheet === null ? t`a sheet that was removed` : cell === null ? sheet : t`${sheet}, cell ${cell}`;
    setNotice({
      tone: "ok",
      text: change.changed
        ? verb === "lost"
          ? t`${text} is marked lost. Its label is on ${where}.`
          : t`${text} is free again. Its label was on ${where}.`
        : verb === "lost"
          ? t`${text} was already marked lost. Its label is on ${where}.`
          : t`${text} was already free. Its label was on ${where}.`,
    });
  };
  const markLost = (row: StaleNumber) => {
    setNotice(null);
    lost.mutate(row.number, { onSuccess: (change) => changed(change, "lost"), onError: (failure) => setNotice({ tone: "bad", text: errorText(failure) }) });
  };

  const hidden = old.length > STALE_SHOWN && !showAll ? old.slice(STALE_SHOWN) : [];
  const shownOld = hidden.length > 0 ? old.slice(0, STALE_SHOWN) : old;
  const total = numbers.stale_total ?? rows.length;
  const oldTotal = Math.max(old.length, total - reported.length);

  if (numbers.stale === null) return null;
  return (
    <section aria-labelledby="asn-stale-h" className="flex flex-col gap-4">
      {reported.length > 0 ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <h2 id="asn-reported-h" className={SECTION_HEADING}>
              {t`Marked as not printed`}
            </h2>
            <p className="text-small text-ink-2">
              {t`You marked the cells of these numbers as not printed, but the numbers stay held: a label may still exist. Release them after you destroyed it, or mark them lost.`}
            </p>
          </div>
          <StaleTable rows={reported} text={textOf} reported live={live} pending={lost.isPending} onLost={markLost} onRelease={setReleasing} />
        </div>
      ) : null}

      <div className="flex flex-col gap-1">
        <h2 id="asn-stale-h" className={SECTION_HEADING}>
          {plural(days, { one: "Not scanned for # day or more", other: "Not scanned for # days or more" })}
        </h2>
        <p className="text-small text-ink-2">
          {old.length === 0 ? `${t`No printed number waits longer than this.`} ` : `${sheetsLine(old, oldTotal)} `}
          {plural(days, { one: "The limit is # day, set under Settings › Integrations › Paperless.", other: "The limit is # days, set under Settings › Integrations › Paperless." })}
        </p>
      </div>
      {old.length > 0 || reported.length > 0 ? (
        <Callout tone="info" title={t`A printed label still exists.`}>
          {t`Mark lost keeps the number out of use for good. Release makes it free again and needs your confirmation that the old label is destroyed.`}
        </Callout>
      ) : null}
      <div role="status" aria-live="polite">
        {notice ? (
          <p ref={noticeRef} tabIndex={-1} className={`m-0 font-bold outline-none ${notice.tone === "ok" ? "text-ink" : "text-bad"}`} {...(notice.tone === "bad" ? { role: "alert" } : {})}>
            {notice.text}
          </p>
        ) : null}
      </div>
      {old.length > 0 ? (
        <>
          <StaleTable rows={shownOld} text={textOf} live={live} pending={lost.isPending} onLost={markLost} onRelease={setReleasing} />
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            {hidden.length > 0 ? (
              <Button className={SECONDARY_BUTTON} onPress={() => setShowAll(true)}>
                {plural(hidden.length, { one: "Show the # other number", other: "Show the # other numbers" })}
              </Button>
            ) : null}
            <span className="text-small text-ink-2">{t`${i18n.number(shownOld.length)} of ${i18n.number(oldTotal)} shown`}</span>
          </div>
        </>
      ) : null}
      {!live && (old.length > 0 || reported.length > 0) ? <p className="m-0 text-small text-ink-2">{t`Mark lost and Release ask Paperless first, so they wait until it answers.`}</p> : null}
      {releasing ? (
        <ReleaseDialog
          connection={connection}
          row={releasing}
          text={textOf(releasing.number)}
          isOpen
          onClose={() => setReleasing(null)}
          onDone={(change) => changed(change, "released")}
          onMarkLost={() => markLost(releasing)}
        />
      ) : null}
    </section>
  );
}

/** The rows of one sheet together, the sheet with the most numbers first, each sheet in the order of its cells. */
function grouped(rows: readonly StaleNumber[]): StaleNumber[] {
  const size = new Map<string, number>();
  for (const row of rows) size.set(row.sheet_code ?? "", (size.get(row.sheet_code ?? "") ?? 0) + 1);
  return [...rows].sort(
    (a, b) =>
      (size.get(b.sheet_code ?? "") ?? 0) - (size.get(a.sheet_code ?? "") ?? 0) ||
      (a.sheet_code ?? "").localeCompare(b.sheet_code ?? "") ||
      (a.cell ?? 0) - (b.cell ?? 0) ||
      a.number - b.number,
  );
}

/** "66 numbers from sheet L4731REV-0003." or, from several sheets, "66 numbers from 3 sheets." */
function sheetsLine(rows: readonly StaleNumber[], total: number): string {
  const sheets = new Set(rows.map((r) => r.sheet_code ?? ""));
  const only = sheets.size === 1 ? [...sheets][0]! : null;
  const count = sheets.size;
  if (only !== null && only !== "") return plural(total, { one: `# number from sheet ${only}.`, other: `# numbers from sheet ${only}.` });
  return plural(total, { one: `# number from ${count} sheets.`, other: `# numbers from ${count} sheets.` });
}

function StaleTable({
  rows,
  text,
  reported,
  live,
  pending,
  onLost,
  onRelease,
}: {
  rows: readonly StaleNumber[];
  text: (n: number) => string;
  reported?: boolean;
  live: boolean;
  pending: boolean;
  onLost: (row: StaleNumber) => void;
  onRelease: (row: StaleNumber) => void;
}) {
  const { t } = useLingui();
  const date = useDateText();
  const cell = "px-3 py-3 align-middle max-sm:flex max-sm:items-baseline max-sm:justify-between max-sm:gap-4 max-sm:px-0 max-sm:py-1 max-sm:before:text-small max-sm:before:text-ink-2 max-sm:before:content-[attr(data-l)]";
  return (
    <div className="overflow-hidden rounded-r3 border border-line bg-surface">
      <table className="w-full border-collapse text-left">
        <thead className="max-sm:sr-only">
          <tr className="border-b border-line text-small">
            <th className="px-3 py-2 font-bold">{t`Number`}</th>
            <th className="px-3 py-2 font-bold">{t`Sheet · cell`}</th>
            <th className="px-3 py-2 font-bold">{t`Printed`}</th>
            <th className="px-3 py-2 text-right font-bold">{reported ? t`Reason` : t`Not scanned for`}</th>
            <th className="px-3 py-2">
              <span className="sr-only">{t`Actions`}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const label = text(row.number);
            const days = row.days;
            const sheet = row.sheet_code;
            return (
              <tr key={row.number} className="border-b border-line last:border-b-0 max-sm:block max-sm:p-3">
                <td data-l={t`Number`} className={cell}>
                  <code className="font-mono font-bold">{label}</code>
                </td>
                <td data-l={t`Sheet · cell`} className={cell}>
                  {sheet === null ? (
                    <span className="text-ink-2">{t`a sheet that was removed`}</span>
                  ) : (
                    <span>
                      <span className="font-mono">{sheet}</span> · {row.cell === null ? "—" : t`cell ${row.cell}`}
                    </span>
                  )}
                </td>
                <td data-l={t`Printed`} className={cell}>
                  {date(row.printed_at)}
                </td>
                <td data-l={reported ? t`Reason` : t`Not scanned for`} className={`${cell} sm:text-right`}>
                  {reported ? t`Marked as not printed` : plural(days, { one: "# day", other: "# days" })}
                </td>
                <td className={`${cell} max-sm:pt-2`}>
                  <span className="flex flex-wrap items-center gap-3">
                    <Button className={SECONDARY_BUTTON} isDisabled={!live || pending} aria-label={t`Mark ${label} lost`} onPress={() => onLost(row)}>
                      {t`Mark lost`}
                    </Button>
                    <Button
                      isDisabled={!live}
                      aria-label={t`Release ${label}`}
                      onPress={() => onRelease(row)}
                      className="press inline-flex min-h-11 items-center px-1 text-small font-bold text-link underline underline-offset-2 data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
                    >
                      {t`Release…`}
                    </Button>
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
