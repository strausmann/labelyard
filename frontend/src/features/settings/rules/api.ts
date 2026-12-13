// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../../api/client";
import type { components } from "../../../api/schema.gen";

type Schemas = components["schemas"];
export type PrintRules = Schemas["PrintRulesRead"];
export type IntegrationRules = Schemas["IntegrationRulesRead"];
export type RuleRead = Schemas["RuleRead"];
export type RuleBody = Schemas["RuleBody"];
/** A new rule as the editor sends it: appended (no position). */
export type NewRule = Omit<RuleBody, "position">;
export type RulePatchBody = Schemas["RulePatchBody"];
export type Decision = Schemas["Decision"];
export type Condition = Schemas["Condition"];
export type Outcome = RuleRead["outcome"];
export type PropertyRead = Schemas["PropertyRead"];

export const printRulesKey = ["print-rules"] as const;

/** `GET /api/v1/print-rules` answers the whole page: every integration with its vocabulary, default and rules. */
export const usePrintRules = () => useQuery({ queryKey: printRulesKey, queryFn: () => apiFetch<PrintRules>("/api/v1/print-rules") });

const base = (integration: string) => `/api/v1/print-rules/${encodeURIComponent(integration)}`;

/** Every write answers the integration as it is now; it replaces that integration in the cached page. */
function useRuleWrite<V>(run: (v: V) => Promise<IntegrationRules>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: run,
    onSuccess: (fresh) => {
      client.setQueryData<PrintRules>(printRulesKey, (old) => (old ? { ...old, integrations: old.integrations.map((i) => (i.integration === fresh.integration ? fresh : i)) } : old));
    },
  });
}

export const useSetOrder = () =>
  useRuleWrite(({ integration, version, ids }: { integration: string; version: number; ids: string[] }) =>
    apiFetch<IntegrationRules>(`${base(integration)}/order`, { method: "PUT", json: { version, ids } }),
  );

export const useCreateRule = () =>
  useRuleWrite(({ integration, version, rule }: { integration: string; version: number; rule: NewRule }) =>
    apiFetch<IntegrationRules>(`${base(integration)}/rules`, { method: "POST", json: { version, rule } }),
  );

export const usePatchRule = () =>
  useRuleWrite(({ integration, id, version, rule }: { integration: string; id: string; version: number; rule: Partial<RulePatchBody> }) =>
    apiFetch<IntegrationRules>(`${base(integration)}/rules/${encodeURIComponent(id)}`, { method: "PATCH", json: { version, rule } }),
  );

export const useDeleteRule = () =>
  useRuleWrite(({ integration, id, version }: { integration: string; id: string; version: number }) =>
    apiFetch<IntegrationRules>(`${base(integration)}/rules/${encodeURIComponent(id)}?version=${version}`, { method: "DELETE" }),
  );

/** The rule set changed since it was read (`409 rules_changed`): the answer is a reload, never an overwrite. */
export const isRulesChanged = (error: unknown): boolean => error instanceof ApiError && error.status === 409 && error.code === "rules_changed";

/** Where the server pointed: a field path of the write (`rule.conditions[1]`, `rule.outcome.decisions[0].printer`), as dotted segments. */
export function errorFields(error: unknown): string[] {
  if (!(error instanceof ApiError) || error.status !== 422) return [];
  const detail = error.errorDetail;
  const raw: unknown[] = [];
  if (detail && typeof detail.field === "string") raw.push(detail.field);
  if (detail && Array.isArray(detail.errors)) raw.push(...detail.errors);
  return raw.filter((p): p is string => typeof p === "string").map((p) => p.replace(/\[(\d+)\]/g, ".$1"));
}

export type TesterResult = Schemas["TesterResultRead"];
export type TesterRule = Schemas["TesterRuleRead"];
export type TesterDecision = Schemas["TesterDecisionRead"];
export type TesterWarning = Schemas["TesterWarningRead"];
export type WebhookCallSummary = Schemas["WebhookCallSummary"];
export type WebhookCallDetail = Schemas["WebhookCallDetail"];

/** What the tester is asked: extracted values, or the raw text of a body the server reads (never parsed here). */
export type TesterInput = { integration: string; properties: Record<string, unknown> } | { integration: string; payloadText: string };

/**
 * `POST /api/v1/print-rules/test` (writes nothing). A pasted payload goes to the server as the text it is: the body is
 * assembled around it, so the server's extraction (and its refusals: not JSON, too large) is the only reader.
 */
export const useRuleTest = () =>
  useMutation({
    mutationFn: (input: TesterInput) =>
      "payloadText" in input
        ? apiFetch<TesterResult>("/api/v1/print-rules/test", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: `{"integration":${JSON.stringify(input.integration)},"payload":${input.payloadText}}`,
          })
        : apiFetch<TesterResult>("/api/v1/print-rules/test", { method: "POST", json: { integration: input.integration, properties: input.properties } }),
  });

/** The stored (projected) payload of one recorded call: what the tester reads for "From call log". */
export const fetchWebhookCall = (id: string) => apiFetch<WebhookCallDetail>(`/api/v1/admin/webhook-calls/${encodeURIComponent(id)}`);

export const useWebhookCalls = (integration: string, limit: number, enabled = true) =>
  useQuery({
    queryKey: ["webhook-calls", integration, limit],
    enabled,
    queryFn: () => apiFetch<WebhookCallSummary[]>(`/api/v1/admin/webhook-calls?integration=${encodeURIComponent(integration)}&limit=${limit}`),
  });

export const usePutDefault = () =>
  useRuleWrite(({ integration, version, decision }: { integration: string; version: number; decision: Decision }) =>
    apiFetch<IntegrationRules>(`${base(integration)}/default`, { method: "PUT", json: { version, decision } }),
  );

/** The tester's refusal of an input, as one sentence for the field: the server's own words, never a guess. */
export const refusalText = (error: unknown): string | null => (error instanceof ApiError && error.status !== 0 ? error.detail : null);
