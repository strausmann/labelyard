// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { ApiError } from "../../api/client";
import { restartReading, summaryKey, useConnections, useSeriesLists, useSummaries, type Connection, type SeriesRow, type SeriesSummary } from "./api";
import { labelHead } from "./text";

/** One series with its connection and what the picker shows of it: the typed summary, never a sentence of the hub. */
export interface SeriesEntry {
  key: string;
  connection: Connection;
  series: SeriesRow;
  /** `null` until the hub has read the range (`state: reading` or no answer yet). */
  summary: SeriesSummary | null;
  /** The numbers of this series are still being read. */
  reading: boolean;
  /** The read has run so long that the page stopped asking; "Ask again" starts it afresh. */
  stalled: boolean;
  /** Paperless did not answer when the series was summarised. */
  down: boolean;
  /** The summary failed for another reason (a busy hub, a range that is too wide). */
  failure: ApiError | null;
  /** What precedes the number on a label of this series. */
  head: string;
}

export const entryKey = (connection: string, series: string): string => `${connection}/${series}`;

/** The series of every connection with their summaries: the one list the job and the numbers pages choose from. */
export function useSeriesEntries() {
  const connections = useConnections();
  const list = connections.data ?? [];
  const lists = useSeriesLists(list);
  const summaries = useSummaries(list);

  const entries: SeriesEntry[] = list.flatMap((connection, i) => {
    const rows = lists[i]?.data ?? [];
    const summary = summaries[i];
    const failure = summary?.error instanceof ApiError ? summary.error : null;
    return rows.map((series): SeriesEntry => {
      const row = summary?.data?.rows.find((r) => r.series_id === series.id) ?? null;
      const ready = row !== null && row.state === "ready";
      return {
        key: entryKey(connection.id, series.id),
        connection,
        series,
        summary: ready ? row : null,
        reading: !ready && failure === null,
        stalled: !ready && summary?.data?.tooLong === true,
        down: failure?.code === "integration_lookup_failed",
        failure: failure?.code === "integration_lookup_failed" ? null : failure,
        head: labelHead(connection.prefix, series.marker),
      };
    });
  });
  const noSeries = list.filter((c, i) => lists[i]?.isSuccess === true && (lists[i]?.data ?? []).length === 0 && c.series_count === 0);
  const loading = connections.isPending || lists.some((q) => q.isPending);
  // Which read failed: the list of connections, or the series list of one of them. Either way the page says so and offers another try.
  const failed = connections.isError ? connections : lists.find((q) => q.isError);
  const error = failed?.error ?? null;
  const errorKind: "connections" | "series" | null = connections.isError ? "connections" : failed ? "series" : null;
  const retry = () => {
    if (connections.isError) void connections.refetch();
    for (const q of lists) if (q.isError) void q.refetch();
  };
  // The reads of the summaries that gave up are asked for again, each with a fresh clock.
  const askAgain = () => {
    list.forEach((c, i) => {
      if (summaries[i]?.data?.tooLong !== true) return;
      restartReading(summaryKey(c.id));
      void summaries[i]?.refetch();
    });
  };
  // "Check again" while Paperless does not answer: every summary is read now, not at the next poll.
  const checkAgain = () => {
    for (const q of summaries) void q.refetch();
  };
  return { connections: list, entries, noSeries, loading, error, errorKind, retry, askAgain, checkAgain };
}
