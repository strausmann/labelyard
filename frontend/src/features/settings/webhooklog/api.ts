// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, apiFetchWithHeaders, nextLink } from "../../../api/client";
import type { components } from "../../../api/schema.gen";
import { INTEGRATION_NAMES, isIntegrationApp } from "../integrations/apps";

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

/** The integrations that call a webhook today; the log is not limited to them (see `integrationChoices`). */
const WEBHOOK_INTEGRATIONS = ["grocy", "spoolman"];

const integrationName = (key: string): string => (isIntegrationApp(key) ? INTEGRATION_NAMES[key] : key);

/**
 * The integrations the filter offers: the ones that call a webhook today, plus any other that the loaded calls or the
 * current filter name, so a call from an integration added later can still be filtered for (the server stores the key
 * as text). Product names are not translated.
 */
export function integrationChoices(rows: readonly { integration: string | null }[], current: string): { id: string; label: string }[] {
  const keys = [...WEBHOOK_INTEGRATIONS];
  for (const key of [current, ...rows.map((row) => row.integration)]) if (key && !keys.includes(key)) keys.push(key);
  return keys.map((id) => ({ id, label: integrationName(id) }));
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

/** Every query of the log: its pages and its calls. The "Label now" column is read live, so events that move a label refresh it. */
export const WEBHOOK_LOG_KEY = ["webhook-log"] as const;

export const useCallPage = (url: string) =>
  useQuery({
    queryKey: [...WEBHOOK_LOG_KEY, "page", url],
    queryFn: async (): Promise<CallPage> => {
      const { data, headers } = await apiFetchWithHeaders<CallSummary[]>(url);
      const link = nextLink(headers);
      return { rows: data ?? [], next: link !== null && link.startsWith("/api/v1/") ? link : null };
    },
  });

export const callKey = (id: string) => [...WEBHOOK_LOG_KEY, "call", id] as const;
export const fetchCall = (id: string) => apiFetch<CallDetail>(`${BASE}/${encodeURIComponent(id)}`);
export const useCall = (id: string, enabled = true) => useQuery({ queryKey: callKey(id), queryFn: () => fetchCall(id), enabled });

/** The refusals a replay can cure, and no replay done yet (the server decides again; this only decides whether to offer the button). */
const REPLAYABLE_REASONS = ["grocy_label_printer_unavailable", "grocy_label_sheet_type_unavailable"];
export const canOfferReplay = (call: CallDetail): boolean =>
  call.route === "grocy/label" &&
  call.authenticated &&
  call.http_status === 503 &&
  call.reason !== null &&
  REPLAYABLE_REASONS.includes(call.reason) &&
  !call.replayed_by; // a replay that went through is not repeated (the server answers 409)

/** Replay a call; the answer is the new record (a replay refused again is still a record). */
export function useReplay(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<CallDetail>(`${BASE}/${encodeURIComponent(id)}/replay`, { method: "POST" }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["webhook-log"] });
    },
  });
}
