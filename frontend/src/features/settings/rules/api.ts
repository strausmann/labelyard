// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, apiFetchWithHeaders } from "../../../api/client";
import type { components } from "../../../api/schema.gen";
import { toDataUrl } from "../../lookup/api";
import { readKeptAnswer, type KeptStyleLayout } from "../../lookup/keptStyle";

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
export const usePrintRules = (enabled = true) => useQuery({ queryKey: printRulesKey, queryFn: () => apiFetch<PrintRules>("/api/v1/print-rules"), enabled });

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

/** What the tester is asked: extracted values, or the parsed body of a call (the server reads the values out of it). */
export type TesterInput = { integration: string; properties: Record<string, unknown> } | { integration: string; payload: unknown };

/** `POST /api/v1/print-rules/test` (writes nothing). The body is always built as an object and serialised, never assembled from text. */
export const useRuleTest = () =>
  useMutation({
    mutationFn: (input: TesterInput) => apiFetch<TesterResult>("/api/v1/print-rules/test", { method: "POST", json: input }),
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

export type TesterLabel = NonNullable<TesterResult["label"]>;

/**
 * The label the tester answered, drawn by the existing preview route (`POST /api/v1/render/preview`) from the data as the
 * hub gave it: no item is looked up, nothing is printed or stored. Same answer shape as `usePreviewImage`, so the same
 * `LabelPreview` shows it. A Kept decision's own layout (`kept`) goes with it, so the hub draws the style and direction the
 * decision names and answers the variant it drew in its two headers (`variant`, `directions`), read as they are.
 */
export function useLabelDataPreview(label: TesterLabel | null, contentType: string | null, tapeMm: number, enabled: boolean, kept?: KeptStyleLayout) {
  const query = useQuery({
    queryKey: ["tester-label-preview", contentType, tapeMm, JSON.stringify(label), JSON.stringify(kept ?? null)],
    queryFn: async () => {
      const { data, headers } = await apiFetchWithHeaders<Blob>("/api/v1/render/preview", {
        method: "POST",
        as: "blob",
        json: { content_type: contentType, tape_mm: tapeMm, data: label, ...(kept ? { kept_layout: kept } : {}) },
      });
      return { url: await toDataUrl(data), ...readKeptAnswer(headers) };
    },
    retry: false,
    staleTime: 60_000,
    enabled: enabled && label !== null && contentType !== null,
    placeholderData: keepPreviousData,
  });
  return { url: query.data?.url ?? null, variant: query.data?.variant ?? null, directions: query.data?.directions ?? null, isPending: query.isPending, isError: query.isError, error: query.error, isRefreshing: query.isPlaceholderData };
}
