// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../../api/client";
import type { components } from "../../../api/schema.gen";

export type IntegrationStatus = components["schemas"]["IntegrationStatus"];

/** Every query of the integration states shares this prefix, so one invalidation reaches the overview and the page headers. */
export const integrationStatusKey = ["settings", "integrations", "status"] as const;

const fetchStatus = (refresh: boolean) =>
  apiFetch<IntegrationStatus[]>(`/api/v1/settings/integrations/status${refresh ? "?refresh=true" : ""}`);

/** The state of every integration (the hub caches it for a minute). `refresh` makes the hub probe again instead of answering from its cache. */
export const useIntegrationStatus = (refresh = false) =>
  useQuery({ queryKey: [...integrationStatusKey, refresh], queryFn: () => fetchStatus(refresh) });

/** The state of one integration, `undefined` until the list has arrived. */
export const useStatusOf = (app: string): IntegrationStatus | undefined => useIntegrationStatus().data?.find((s) => s.name === app);

/** Asks the hub to probe every integration now and shows the answer where the cached one was. */
export function useCheckNow() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => fetchStatus(true),
    onSuccess: (fresh) => {
      client.setQueryData([...integrationStatusKey, false], fresh);
    },
  });
}
