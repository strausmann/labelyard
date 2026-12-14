// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Test-only fixtures of the webhook call log API. */

import type { components } from "../../../api/schema.gen";

type Schemas = components["schemas"];

export const CALL_IDS = {
  parked: "c0000000-0000-4000-8000-000000000001",
  printed: "c0000000-0000-4000-8000-000000000002",
  rejected: "c0000000-0000-4000-8000-000000000003",
  unavailable: "c0000000-0000-4000-8000-000000000004",
} as const;

export const LINE_ID = "d0000000-0000-4000-8000-000000000001";
export const JOB_ID = "7c1e0000-0000-4000-8000-0000000000a4";

const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString();

export const summary = (id: string, over: Partial<Schemas["WebhookCallSummary"]> = {}): Schemas["WebhookCallSummary"] => ({
  id,
  received_at: minutesAgo(6),
  route: "grocy/label",
  integration: "grocy",
  authenticated: true,
  key_id: "e0000000-0000-4000-8000-000000000001",
  key_name: "Grocy label key",
  http_status: 202,
  outcome: "parked",
  reason: null,
  duration_ms: 38,
  inbox_item_count: 1,
  job_count: 0,
  replay_of: null,
  final_status: { items: ["parked"], jobs: [] },
  ...over,
});

export const detail = (id: string, over: Partial<Schemas["WebhookCallDetail"]> = {}): Schemas["WebhookCallDetail"] => ({
  ...summary(id),
  source_ip: "198.51.100.23",
  user_agent: "Grocy/4.2 (php)",
  content_type: "application/json",
  body_bytes: 96,
  body_size_class: "small",
  query: "token=[redacted]",
  payload: { grocycode: "grcy:s:5:5f1c9e", product: "Wheat flour 1 kg" },
  payload_truncated: false,
  dropped_fields: 0,
  redacted_paths: [],
  response_body: '{"outcome":"parked","item_ids":["' + LINE_ID + '"]}',
  rule_id: null,
  rule_name: null,
  settlements: [],
  produced: { items: [{ id: LINE_ID, state: "parked" }], jobs: [] },
  replayed_by: null,
  ...over,
});

export const LIST = [
  summary(CALL_IDS.parked),
  summary(CALL_IDS.printed, { received_at: minutesAgo(29), outcome: "printed", inbox_item_count: 0, job_count: 1, duration_ms: 412, final_status: { items: [], jobs: ["done"] } }),
  summary(CALL_IDS.rejected, { received_at: minutesAgo(1500), authenticated: false, key_id: null, key_name: null, http_status: 401, outcome: "rejected", reason: "Key not valid", inbox_item_count: 0, duration_ms: 4, final_status: { items: [], jobs: [] } }),
  summary(CALL_IDS.unavailable, { received_at: minutesAgo(3000), http_status: 503, outcome: "rejected", reason: "Not printed: the printer is switched off", inbox_item_count: 0, duration_ms: 9, final_status: { items: [], jobs: [] } }),
];
