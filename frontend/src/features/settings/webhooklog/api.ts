// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { apiFetch, apiFetchWithHeaders, nextLink } from "../../../api/client";
import type { components } from "../../../api/schema.gen";

type Schemas = components["schemas"];
export type CallSummary = Schemas["WebhookCallSummary"];
export type CallDetail = Schemas["WebhookCallDetail"];
export type LineStatus = Schemas["ProducedItem"]["state"];

export const PAGE_SIZE = 25;
const BASE = "/api/v1/admin/webhook-calls";

export interface CallFilter {
  integration: string;
  outcome: string;
  /** ISO time the range starts at (fixed when the filter is chosen, so the query key stays stable); "" for no limit. */
  since: string;
}

export const NO_FILTER: CallFilter = { integration: "", outcome: "", since: "" };

/** The first page of the list for a filter. The next pages are named by the server's `Link` header, never built here. */
export function firstPage(filter: CallFilter): string {
  const query = new URLSearchParams();
  if (filter.integration !== "") query.set("integration", filter.integration);
  if (filter.outcome !== "") query.set("outcome", filter.outcome);
  if (filter.since !== "") query.set("since", filter.since);
  query.set("limit", String(PAGE_SIZE));
  return `${BASE}?${query.toString()}`;
}

export interface CallPage {
  rows: CallSummary[];
  /** The target of `rel="next"`, or null on the last page (only same-origin `/api/v1/` targets are followed). */
  next: string | null;
}

export const useCallPage = (url: string) =>
  useQuery({
    queryKey: ["webhook-log", "page", url],
    queryFn: async (): Promise<CallPage> => {
      const { data, headers } = await apiFetchWithHeaders<CallSummary[]>(url);
      const link = nextLink(headers);
      return { rows: data ?? [], next: link !== null && link.startsWith("/api/v1/") ? link : null };
    },
  });

export const callKey = (id: string) => ["webhook-log", "call", id] as const;
export const fetchCall = (id: string) => apiFetch<CallDetail>(`${BASE}/${encodeURIComponent(id)}`);
export const useCall = (id: string, enabled = true) => useQuery({ queryKey: callKey(id), queryFn: () => fetchCall(id), enabled });

/**
 * The state of one produced line as the log shows it. The live join answers first; only a line that is
 * gone from the inbox falls back to the final status noted when it was settled, else it stays "gone".
 */
export function lineState(call: CallDetail, item: { id: string; state: LineStatus }): LineStatus {
  if (item.state !== "gone") return item.state;
  return call.settlements.find((s) => s.item_id === item.id)?.state ?? "gone";
}
