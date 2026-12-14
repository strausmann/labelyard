// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { useDebounced, type LayoutOptions } from "../layout/ql";
import { PREVIEW_DEBOUNCE_MS } from "../lookup/api";
import { checkChunks } from "./cartPreviews";

export type InboxCheckResult = components["schemas"]["InboxCheckResult"];
type InboxCheckResponse = components["schemas"]["InboxCheckResponse"];

/** A line as the check names it: its id and the version this browser read. */
export interface CheckedLine {
  id: string;
  version: number;
}

const NONE: ReadonlyMap<string, InboxCheckResult> = new Map();
export const CHECK_KEY = "inbox-check";

/**
 * Counts the saves of a public web address (#247). The code a print carries follows that address, so a verdict
 * ("fits the label") given under the old one says nothing about the new one: the count is part of every verdict's
 * key and of the check's query key, and a save bumps it (`useSaveSettings`).
 *
 * The count lives beside the query cache, not in it: a query would be refetched by any global invalidation (reconnect,
 * session check) and fall back to its start value, and a cart coming back would then find its old verdicts again
 * (Codex review of #425). Here it only ever goes up. One count per QueryClient, so a fresh client starts at 0.
 */
type Counter = { value: number; listeners: Set<() => void> };
const counters = new WeakMap<QueryClient, Counter>();
function counterOf(client: QueryClient): Counter {
  let counter = counters.get(client);
  if (!counter) {
    counter = { value: 0, listeners: new Set() };
    counters.set(client, counter);
  }
  return counter;
}
export const webAddressVersion = (client: QueryClient) => counterOf(client).value;
export function bumpWebAddressVersion(client: QueryClient) {
  const counter = counterOf(client);
  counter.value += 1;
  for (const listener of counter.listeners) listener();
}
function useWebAddressVersion(client: QueryClient): number {
  return useSyncExternalStore(
    (listener) => {
      const { listeners } = counterOf(client);
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => counterOf(client).value,
  );
}

/**
 * Asks the hub which lines it can draw for the printer's medium (one verdict per line id, from the stored snapshot: no
 * lookup runs, so nothing is spent against a key's rate limit). The requests go one after the other, and a run whose
 * inputs changed stops before its next chunk.
 *
 * The verdicts are fetched together and cached under the printer, the tape it has loaded, the lines (id and version)
 * and the web-address count. The server judges against the tape the printer reports now, so a verdict given for one
 * width says nothing about another on the same printer (a tape change refetches the printer's status, which moves
 * `tape`, and with it the key): a layout change bumps a line's version, so it is checked again; the same set is not. A failed check, a refused
 * one (429) included, is not tried again by itself: it answers `isError` and no flags.
 */
export function useInboxCheck(
  lines: readonly CheckedLine[],
  printerKey: string | null,
  layout?: LayoutOptions,
  tape?: string | number | null,
): { flags: ReadonlyMap<string, InboxCheckResult>; isPending: boolean; isError: boolean } {
  const client = useQueryClient();
  // Subscribed, so a page that is open while the address is saved checks again.
  const version = useWebAddressVersion(client);
  const active = printerKey !== null && lines.length > 0;
  const wanted = JSON.stringify([printerKey, tape ?? null, layout ?? null, version, lines.map((l) => [l.id, l.version])]);
  // A run of clicks (copies, layout, removing lines) asks once.
  const settled = useDebounced(wanted, PREVIEW_DEBOUNCE_MS);
  const query = useQuery({
    queryKey: [CHECK_KEY, settled],
    queryFn: async ({ signal }) => {
      const verdicts: Record<string, InboxCheckResult> = {};
      for (const chunk of checkChunks(lines)) {
        // The inputs changed while an earlier chunk was on its way: the next request would be for lines that are gone.
        if (signal.aborted) throw new DOMException("The print inbox changed.", "AbortError");
        const response = await apiFetch<InboxCheckResponse>("/api/v1/inbox/check", {
          method: "POST",
          signal,
          json: { printer_key: printerKey, ...layout, items: chunk.map(({ id, version: v }) => ({ id, version: v })) },
        });
        for (const result of response.results) verdicts[result.item_id] = result;
      }
      return verdicts;
    },
    // Only runs once the debounce has caught up, so `lines` and `printerKey` are what the key says.
    enabled: active && settled === wanted,
    retry: false,
    // Nothing makes a verdict stale: the key holds every input that matters.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  if (!active) return { flags: NONE, isPending: false, isError: false };
  const current = query.status === "success" && settled === wanted;
  return {
    flags: current && query.data && Object.keys(query.data).length > 0 ? new Map(Object.entries(query.data)) : NONE,
    isPending: !current && query.status !== "error",
    isError: query.status === "error" && settled === wanted,
  };
}
