// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, apiFetchWithHeaders } from "../../api/client";
import { queryString } from "../../api/queryString";
import type { components } from "../../api/schema.gen";
import { markUnsettled, settleStarts, type Unsettled } from "./unsettled";

type Schemas = components["schemas"];
export type Connection = Schemas["ConnectionView"];
export type SeriesRow = Schemas["SeriesRow"];
export type SeriesSummary = Schemas["SeriesSummary"];
export type AsnNumbers = Schemas["AsnNumbers"];
export type AsnPreview = Schemas["AsnPreview"];
export type AsnPreviewIn = Schemas["AsnPreviewIn"];
export type AsnJobIn = Schemas["AsnJobIn"];
export type AsnJobOut = Schemas["AsnJobOut"];
export type AsnLastKnown = Schemas["AsnLastKnown"];
export type AsnSheetRow = Schemas["AsnSheetRow"];
export type PrefixCheck = Schemas["PrefixCheck"];
export type NumberChange = Schemas["NumberChange"];
export type StaleNumber = Schemas["StaleNumber"];

const encode = encodeURIComponent;

/** The server asks to wait five seconds before a read that still runs is asked again; used when no header says so. */
export const READING_POLL_S = 5;
/** A connection whose probe still runs is asked about again this often (the list answers at once, never waits for Paperless). */
export const CHECKING_POLL_MS = 3_000;
/** A numbers page that shows Paperless as down asks again this often, so it comes back by itself. */
export const DOWN_POLL_MS = 20_000;

export const asnKey = ["asn"] as const;
export const connectionsKey = [...asnKey, "connections"] as const;
export const seriesKey = (connection: string) => [...asnKey, "series", connection] as const;
export const summaryKey = (connection: string) => [...asnKey, "summary", connection] as const;
export const numbersKey = (connection: string, series: string) => [...asnKey, "numbers", connection, series] as const;
export const asnSheetsKey = (type: string) => [...asnKey, "sheets", type] as const;
export const prefixKey = (connection: string) => [...asnKey, "prefix", connection] as const;
export const previewKey = (request: AsnPreviewIn) => [...asnKey, "preview", request] as const;

/** `Retry-After` is trusted between these two bounds: below, the page would ask every few milliseconds; above, it would stop asking. */
export const RETRY_AFTER_MIN_S = 1;
export const RETRY_AFTER_MAX_S = 60;

/** The seconds to wait before a read that still runs is asked again: the header, kept between the bounds; no usable header, the default. */
export const retrySeconds = (headers: Headers): number => {
  const value = Number(headers.get("Retry-After"));
  if (!Number.isFinite(value) || value <= 0) return READING_POLL_S;
  return Math.min(RETRY_AFTER_MAX_S, Math.max(RETRY_AFTER_MIN_S, value));
};

/** A page that polls a read for this long without an answer stops and says so; a press on "Ask again" starts it afresh. */
export const READING_LIMIT_MS = 10 * 60_000;
/** A list the person looks at is read again when the tab comes back and it is older than this. */
export const REFRESH_STALE_MS = 60_000;
/** A list in a tab that stays open and visible is read again this often. */
export const REFRESH_EVERY_MS = 5 * 60_000;

const readingSince = new Map<string, number>();

/** Notes that the read behind `key` answers "still reading" (or no longer does) and says whether it has run too long. */
function readingTooLong(key: readonly unknown[], reading: boolean): boolean {
  const id = JSON.stringify(key);
  if (!reading) {
    readingSince.delete(id);
    return false;
  }
  const since = readingSince.get(id) ?? Date.now();
  readingSince.set(id, since);
  return Date.now() - since >= READING_LIMIT_MS;
}

/** For tests: no read has been running for any time. */
export const resetReadingClocks = (): void => readingSince.clear();

/** "Ask again" after the page gave up: the clock of that read starts anew. */
export function restartReading(key: readonly unknown[]): void {
  readingSince.delete(JSON.stringify(key));
}

/** A connection list in a tab that stays open and visible is read again this often: the states and warnings move on their own. */
export const CONNECTIONS_REFRESH_MS = 60_000;
/** A tab that was hidden for longer than this reads the list again when it comes back. */
export const CONNECTIONS_STALE_MS = 5 * 60_000;
/** The longest a probe that never ends is asked about. */
export const CHECKING_POLL_MAX_MS = 30_000;

let checkingSince: number | null = null;

/** How long to wait before the list is asked again while a probe runs: 3 s at first, then a quarter of the time it has run, at most 30 s. */
export function checkingPollMs(now: number): number {
  checkingSince ??= now;
  return Math.min(CHECKING_POLL_MAX_MS, Math.max(CHECKING_POLL_MS, Math.round((now - checkingSince) / 4)));
}

/** No probe runs any more: the next one starts its backoff afresh. */
export const resetCheckingPoll = (): void => {
  checkingSince = null;
};

/**
 * `GET /api/v1/asn/connections`: asks again while a probe still runs (`checking`) with a growing pause, and in a visible tab now
 * and then; a tab that was hidden for more than five minutes reads it again when it comes back. Only while the page is open.
 */
export const useConnections = (enabled = true) =>
  useQuery({
    queryKey: connectionsKey,
    queryFn: () => apiFetch<Connection[]>("/api/v1/asn/connections"),
    enabled,
    staleTime: CONNECTIONS_STALE_MS,
    refetchInterval: (query) => {
      if (query.state.data?.some((c) => c.state === "checking")) return checkingPollMs(Date.now());
      resetCheckingPoll();
      return CONNECTIONS_REFRESH_MS;
    },
  });

export const useSeriesLists = (connections: readonly Connection[]) =>
  useQueries({
    queries: connections.map((c) => ({
      queryKey: seriesKey(c.id),
      queryFn: () => apiFetch<SeriesRow[]>(`/api/v1/asn/connections/${encode(c.id)}/series`),
    })),
  });

/** The summary of one connection's series: `reading` rows are asked again after `Retry-After`. */
export interface SummaryAnswer {
  rows: SeriesSummary[];
  /** `null` when nothing is read any more, or when the page gave up asking (`tooLong`). */
  retryAfterSeconds: number | null;
  /** The read has run longer than `READING_LIMIT_MS`: the page stopped asking and offers to ask again. */
  tooLong: boolean;
}

async function readSummary(connection: string): Promise<SummaryAnswer> {
  const { data, headers } = await apiFetchWithHeaders<SeriesSummary[]>(`/api/v1/asn/connections/${encode(connection)}/series/summary`);
  const rows = data ?? [];
  const reading = rows.some((r) => r.state === "reading");
  const tooLong = readingTooLong(summaryKey(connection), reading);
  return { rows, retryAfterSeconds: reading && !tooLong ? retrySeconds(headers) : null, tooLong };
}

export const useSummaries = (connections: readonly Connection[]) =>
  useQueries({
    queries: connections.map((c) => ({
      queryKey: summaryKey(c.id),
      queryFn: () => readSummary(c.id),
      retry: false,
      staleTime: 10_000,
      refetchOnWindowFocus: false,
      refetchInterval: (query: { state: { data: SummaryAnswer | undefined; error: unknown } }) => {
        if (query.state.error instanceof ApiError && query.state.error.code === "integration_lookup_failed") return DOWN_POLL_MS;
        const seconds = query.state.data?.retryAfterSeconds;
        return seconds ? seconds * 1000 : false;
      },
    })),
  });

/** The started ASN sheets of a type that still have room. */
export const useAsnSheets = (type: string | null) =>
  useQuery({
    queryKey: asnSheetsKey(type ?? ""),
    queryFn: () => apiFetch<AsnSheetRow[]>(`/api/v1/asn/sheets${queryString({ type })}`),
    enabled: type !== null,
  });

/** What the numbers page gets: a read, a read that still runs, or Paperless not answering (with what was last known). */
export type NumbersAnswer =
  | { kind: "ready"; numbers: AsnNumbers }
  | { kind: "reading"; retryAfterSeconds: number; tooLong: boolean }
  | { kind: "down"; lastKnown: AsnLastKnown | null };

function readLastKnown(error: ApiError): AsnLastKnown | null {
  const raw = error.errorDetail?.last_known;
  if (typeof raw !== "object" || raw === null) return null;
  const known = raw as Partial<AsnLastKnown>;
  return typeof known.read_at === "string" && typeof known.numbers === "object" && known.numbers !== null ? (known as AsnLastKnown) : null;
}

/** `GET /api/v1/asn/numbers` in `fill_gaps`, the only mode that lists the stale numbers. Never reads `last_known` for a job. */
export const useAsnNumbers = (connection: string | null, series: string | null) =>
  useQuery({
    queryKey: numbersKey(connection ?? "", series ?? ""),
    enabled: connection !== null && series !== null,
    retry: false,
    // Mark lost and Release act on this list: it is read again when the tab comes back after a minute, and now and then in a tab that stays.
    staleTime: REFRESH_STALE_MS,
    refetchOnWindowFocus: true,
    queryFn: async (): Promise<NumbersAnswer> => {
      const key = numbersKey(connection ?? "", series ?? "");
      try {
        const { data, headers } = await apiFetchWithHeaders<AsnNumbers | { state: "reading" }>(
          `/api/v1/asn/numbers${queryString({ connection, series, mode: "fill_gaps", count: 20 })}`,
        );
        const reading = (data as { state?: string }).state === "reading";
        const tooLong = readingTooLong(key, reading);
        if (reading) return { kind: "reading", retryAfterSeconds: retrySeconds(headers), tooLong };
        return { kind: "ready", numbers: data as AsnNumbers };
      } catch (error) {
        readingTooLong(key, false);
        if (error instanceof ApiError && error.code === "integration_lookup_failed") return { kind: "down", lastKnown: readLastKnown(error) };
        throw error;
      }
    },
    refetchInterval: (query) => {
      const answer = query.state.data;
      if (answer?.kind === "reading") return answer.tooLong ? false : answer.retryAfterSeconds * 1000;
      if (answer?.kind === "down") return DOWN_POLL_MS;
      return answer?.kind === "ready" ? REFRESH_EVERY_MS : false;
    },
  });

/** The preview of a job: the numbers it would take, or a read that still runs. */
export type PreviewAnswer = { kind: "ready"; preview: AsnPreview } | { kind: "reading"; retryAfterSeconds: number; tooLong: boolean };

/** A fresh preview that came with a refused job (`asn_preview_stale`): a preview, a read that runs, or nothing. */
export function stalePreviewOf(error: unknown): PreviewAnswer | null {
  if (!(error instanceof ApiError) || error.code !== "asn_preview_stale") return null;
  const raw = error.errorDetail?.preview;
  if (typeof raw !== "object" || raw === null) return null;
  if ((raw as { state?: string }).state === "reading") return { kind: "reading", retryAfterSeconds: READING_POLL_S, tooLong: false };
  const preview = raw as Partial<AsnPreview>;
  return Array.isArray(preview.numbers) && typeof preview.count === "number" && typeof preview.free === "object" ? { kind: "ready", preview: preview as AsnPreview } : null;
}

/**
 * A preview older than a minute is asked again when the tab or window comes back, or the same choice is made again, so the person
 * does not meet a refusal for numbers that went stale. `paused` (a job is being started) stops that: the list a press was made
 * on must not change under it.
 */
export const useAsnPreview = (request: AsnPreviewIn | null, options: { paused?: boolean } = {}) =>
  useQuery({
    queryKey: previewKey(request ?? ({} as AsnPreviewIn)),
    enabled: request !== null,
    retry: false,
    staleTime: REFRESH_STALE_MS,
    refetchOnWindowFocus: options.paused !== true,
    queryFn: async (): Promise<PreviewAnswer> => {
      const key = previewKey(request ?? ({} as AsnPreviewIn));
      const { data, headers } = await apiFetchWithHeaders<AsnPreview | { state: "reading" }>("/api/v1/asn/preview", { method: "POST", json: request });
      const reading = (data as { state?: string }).state === "reading";
      const tooLong = readingTooLong(key, reading);
      if (reading) return { kind: "reading", retryAfterSeconds: retrySeconds(headers), tooLong };
      return { kind: "ready", preview: data as AsnPreview };
    },
    refetchInterval: (query) => {
      const answer = query.state.data;
      if (answer?.kind === "reading") return answer.tooLong ? false : answer.retryAfterSeconds * 1000;
      // Paperless did not answer: ask again now and then, so the page comes back by itself.
      return query.state.error instanceof ApiError && query.state.error.code === "integration_lookup_failed" ? DOWN_POLL_MS : false;
    },
  });

/**
 * `GET .../prefix-check`: one live read of Paperless per call; never polled, the age is computed from `checked_at`. A prefix
 * that matches stays. A mismatch is what the person goes off to repair, often in Paperless itself: it is read again when the
 * tab or the page comes back, so Start follows the repair without a reload.
 */
export const usePrefixCheck = (connection: string | null) =>
  useQuery({
    queryKey: prefixKey(connection ?? ""),
    queryFn: () => apiFetch<PrefixCheck>(`/api/v1/asn/connections/${encode(connection ?? "")}/prefix-check`),
    enabled: connection !== null,
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: (query) => (query.state.data?.state === "mismatch" ? "always" : false),
    refetchOnMount: (query) => (query.state.data?.state === "mismatch" ? "always" : true),
  });

export function useConfirmPrefix(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (prefix: string) =>
      apiFetch<PrefixCheck>(`/api/v1/asn/connections/${encode(connection)}/prefix-confirmation`, { method: "POST", json: { prefix } }),
    onSuccess: (check) => client.setQueryData(prefixKey(connection), check),
  });
}

/** What a job refused or left unknown: the page shows the first and never resends after the second. */
export function startOutcomeUnknown(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  // Refused before anything was sent.
  if (error.code === "session_unknown" || error.code === "hub_stopping" || error.code === "integration_not_configured") return false;
  // The network ended the call: the hub may have taken the job. Any other 5xx is an answer that says nothing of the job.
  if (error.status === 0) return true;
  return error.status >= 500 && error.code !== "integration_lookup_failed";
}

/**
 * A refusal says what the hub holds now: the series and the numbers are read again. The preview is left alone, because a
 * stale refusal brings the fresh one with it and a read here would put the old list back over it.
 */
export function refreshAfterRefusal(client: QueryClient): void {
  void client.invalidateQueries({ queryKey: asnKey, predicate: (query) => query.queryKey[1] !== "preview" });
}

/** Everything a started job changes: the numbers, the series, the sheets and the previews are no longer what was read. */
export function refreshAfterJob(client: QueryClient): void {
  void client.invalidateQueries({ queryKey: asnKey });
  void client.invalidateQueries({ queryKey: ["sheets"] });
  void client.invalidateQueries({ queryKey: ["jobs"] });
}

/** `POST /api/v1/asn/jobs`. One call per press: the page guards the press, this does not retry. */
export function useStartJob() {
  const client = useQueryClient();
  return useMutation({
    retry: false,
    // The marker belongs to the request, not to the page: it stands before the request goes out and ends with a clear answer,
    // also when the person has reloaded or left the page by then. A lost answer leaves it for the person to settle.
    mutationFn: async ({ body, marker }: { body: AsnJobIn; marker: Unsettled }) => {
      markUnsettled(marker);
      try {
        const out = await apiFetch<AsnJobOut>("/api/v1/asn/jobs", { method: "POST", json: body });
        settleStarts([marker]);
        return out;
      } catch (failure) {
        if (!startOutcomeUnknown(failure)) settleStarts([marker]);
        throw failure;
      }
    },
    onSuccess: () => refreshAfterJob(client),
  });
}

const numberPath = (connection: string, value: number, action: "lost" | "release") =>
  `/api/v1/asn/connections/${encode(connection)}/numbers/${value}/${action}`;

export function useMarkLost(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (value: number) => apiFetch<NumberChange>(numberPath(connection, value, "lost"), { method: "POST" }),
    // Also when refused: the hub may have closed the number meanwhile (Paperless has it now), and the row must not stay.
    onSettled: () => void client.invalidateQueries({ queryKey: asnKey }),
  });
}

export function useRelease(connection: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ value, confirmed }: { value: number; confirmed: boolean }) =>
      apiFetch<NumberChange>(numberPath(connection, value, "release"), { method: "POST", json: { confirm_label_destroyed: confirmed } }),
    onSettled: () => void client.invalidateQueries({ queryKey: asnKey }),
  });
}
