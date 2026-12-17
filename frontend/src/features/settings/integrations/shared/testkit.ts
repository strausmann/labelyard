// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Test-only: a Kept rule set as `GET /api/v1/print-rules` answers it, and a status of the label webhook. */

import type { components } from "../../../../api/schema.gen";
import { rule } from "../../rules/testkit";

type Schemas = components["schemas"];

const IS = [
  { name: "is", value: "one" },
  { name: "is_not", value: "one" },
] as const;

export const KEPT_PROPERTIES: Schemas["PropertyRead"][] = [
  { name: "kind", type: "enum", label: "Kind", choices: ["thing", "container", "place"], operators: [...IS] },
  { name: "place_kind", type: "text", label: "Place kind", choices: [], operators: [...IS] },
];

export const KEPT_DEFAULT: Schemas["Decision"] = { target: "inbox", printer: null, sheet_type: null, layout: { kind: "content_type", content_type: "qr_three_lines" }, cut: "printer_default", copies: 1 };

export const keptSource = (over: Partial<Schemas["IntegrationRulesRead"]> = {}): Schemas["IntegrationRulesRead"] => ({
  integration: "kept",
  display_name: "Kept",
  properties: KEPT_PROPERTIES,
  layouts: ["qr_one_line", "qr_two_lines", "qr_three_lines"],
  layout_kind: "content_type",
  copies_from_source: true,
  version: 1,
  preset: true,
  default: KEPT_DEFAULT,
  rules: [],
  ...over,
});

export const KEPT_RULE_ID = "20000000-0000-4000-8000-000000000001";
export const keptRule = () => rule(KEPT_RULE_ID, 0, { name: "Things on the roll", conditions: [{ property: "kind", op: "is", value: "thing" }] });

export const GROCY_SOURCE: Schemas["IntegrationRulesRead"] = keptSource({ integration: "grocy", display_name: "Grocy", copies_from_source: false });

export const WEBHOOK_STATUS: Schemas["WebhookStatus"] = {
  enabled: false,
  url: "https://labels.example.invalid/api/v1/webhook/kept/label",
  secret_set: false,
  secret_state: "not_set",
  fingerprint: null,
  secret_changed_at: null,
  previous_valid_until: null,
  last_call: null,
};

type Status = Schemas["WebhookStatus"];

/**
 * A fake label webhook with the server's contract: switching on needs a secret (`422 secret_required`), a new secret
 * keeps the old one for an hour, removing the secret switches the webhook off. Returns the routes for `mockApi` and the live state.
 */
export function fakeWebhook(seed: Partial<Status> = {}) {
  const state: Status = { ...WEBHOOK_STATUS, ...seed };
  const base = "/api/v1/integrations/kept/label-webhook";
  const routes = {
    [`GET ${base}`]: () => state,
    [`PUT ${base}`]: (init: RequestInit) => {
      const { enabled } = JSON.parse(String(init.body)) as { enabled: boolean };
      if (enabled && !state.secret_set) return new Response(JSON.stringify({ detail: { error_code: "secret_required", error_message: "Set a secret first." } }), { status: 422, headers: { "Content-Type": "application/json" } });
      state.enabled = enabled;
      return state;
    },
    [`PUT ${base}/secret`]: () => {
      const rotated = state.secret_set;
      state.previous_valid_until = rotated ? Math.floor(Date.now() / 1000) + 3600 : null;
      state.secret_set = true;
      state.secret_state = "ok";
      state.fingerprint = rotated ? "b81f06ac" : "9e4b27d1";
      state.secret_changed_at = Math.floor(Date.now() / 1000);
      return { fingerprint: state.fingerprint, previous_valid_until: state.previous_valid_until };
    },
    [`DELETE ${base}/secret`]: () => {
      Object.assign(state, { secret_set: false, secret_state: "not_set", fingerprint: null, secret_changed_at: null, previous_valid_until: null, enabled: false });
      return null;
    },
    [`DELETE ${base}/secret/previous`]: () => {
      state.previous_valid_until = null;
      return null;
    },
  };
  return { state, routes };
}
