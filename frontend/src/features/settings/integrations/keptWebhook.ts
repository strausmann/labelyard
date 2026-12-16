// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../../api/client";
import type { components } from "../../../api/schema.gen";

export type KeptWebhook = components["schemas"]["WebhookStatus"];
export type KeptWebhookRotation = components["schemas"]["RotationResult"];

const BASE = "/api/v1/integrations/kept/label-webhook";
export const keptWebhookKey = ["settings", "integrations", "kept", "label-webhook"] as const;

/** The state of the Kept label webhook. The hub answers with a fingerprint of the secret, never the secret itself. */
export const useKeptWebhook = () => useQuery({ queryKey: keptWebhookKey, queryFn: () => apiFetch<KeptWebhook>(BASE) });

/** Switches the webhook on or off; the answer is the new state. */
export function useSetKeptWebhookEnabled() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => apiFetch<KeptWebhook>(BASE, { method: "PUT", json: { enabled } }),
    onSuccess: (fresh) => client.setQueryData(keptWebhookKey, fresh),
  });
}

/**
 * Sets or rotates the shared secret. The secret is a mutation variable only: `gcTime: 0` drops it from the mutation
 * cache as soon as the call settles, and nothing here writes it to the query cache, storage, a log or an address. The
 * answer carries the fingerprint, which is all the page keeps.
 */
export function useSetKeptWebhookSecret() {
  const client = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (secret: string) => apiFetch<KeptWebhookRotation>(`${BASE}/secret`, { method: "PUT", json: { secret } }),
    onSuccess: () => client.invalidateQueries({ queryKey: keptWebhookKey }),
  });
}

/** Removes the shared secrets; the hub switches the webhook off with them. */
export function useRemoveKeptWebhookSecret() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<void>(`${BASE}/secret`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: keptWebhookKey }),
  });
}

/** Ends the hour of overlap after a rotation: the previous secret stops working at once. */
export function useDropPreviousSecret() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<void>(`${BASE}/secret/previous`, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: keptWebhookKey }),
  });
}
