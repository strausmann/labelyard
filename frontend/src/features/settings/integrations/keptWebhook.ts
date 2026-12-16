// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { apiFetch } from "../../../api/client";
import type { components } from "../../../api/schema.gen";

export type KeptWebhook = components["schemas"]["WebhookStatus"];
export type KeptWebhookRotation = components["schemas"]["RotationResult"];

const BASE = "/api/v1/integrations/kept/label-webhook";
export const keptWebhookKey = ["settings", "integrations", "kept", "label-webhook"] as const;

/** How long to wait before reading the state again: a minute while a previous secret still works, else not at all. */
export const pollInterval = (status: KeptWebhook | undefined, nowMs: number): number | false => {
  const until = status?.previous_valid_until;
  return until && until * 1000 > nowMs ? 60_000 : false;
};

/** The state of the Kept label webhook. The hub answers with a fingerprint of the secret, never the secret itself. */
export const useKeptWebhook = () =>
  useQuery({
    queryKey: keptWebhookKey,
    queryFn: () => apiFetch<KeptWebhook>(BASE),
    // While a previous secret still works its end is near: re-read every minute, so the box goes when the hub stops accepting it.
    // Once its time has passed there is nothing left to wait for, whether or not the hub has cleared the field yet.
    refetchInterval: (query) => pollInterval(query.state.data, Date.now()),
  });

/** Switches the webhook on or off; the answer is the new state. */
export function useSetKeptWebhookEnabled() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => apiFetch<KeptWebhook>(BASE, { method: "PUT", json: { enabled } }),
    onSuccess: (fresh) => client.setQueryData(keptWebhookKey, fresh),
  });
}

/**
 * Sets or rotates the shared secret. The secret is a mutation variable, and React Query keeps variables on the hook
 * result and in the mutation cache until the mutation is reset. So the hook resets it itself as soon as the call
 * settles, on success and on error, while the component stays mounted: callers cannot forget. What the page needs is
 * kept apart from the variables: `save` resolves with the answer (the fingerprint), and `error` / `isPending` / `result`
 * describe the last save until `clear()`. Nothing here writes the secret to the query cache, storage, a log or an address.
 */
export function useSetKeptWebhookSecret() {
  const client = useQueryClient();
  const [result, setResult] = useState<KeptWebhookRotation | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const mutation = useMutation({
    gcTime: 0,
    mutationFn: (secret: string) => apiFetch<KeptWebhookRotation>(`${BASE}/secret`, { method: "PUT", json: { secret } }),
    onSuccess: () => client.invalidateQueries({ queryKey: keptWebhookKey }),
  });
  const { mutateAsync, reset, isPending } = mutation;
  const save = useCallback(
    async (secret: string): Promise<KeptWebhookRotation> => {
      setError(null);
      setResult(null);
      try {
        const answer = await mutateAsync(secret);
        setResult(answer);
        return answer;
      } catch (caught) {
        setError(caught instanceof Error ? caught : new Error("save failed"));
        throw caught;
      } finally {
        reset();
      }
    },
    [mutateAsync, reset],
  );
  /** Forgets the last answer and error (the dialog calls it on open and on close). */
  const clear = useCallback(() => {
    setError(null);
    setResult(null);
  }, []);
  return { save, clear, isPending, error, result };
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
