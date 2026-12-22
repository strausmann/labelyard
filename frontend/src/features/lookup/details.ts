// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { useInfo } from "../../app/session";
import type { LookupApp } from "./cart";

export type ItemDetails = components["schemas"]["ItemDetails"];
export type Fact = components["schemas"]["Fact"];

export const detailsKey = (app: string, id: string) => ["lookup", app, id, "details"] as const;

/** The 404 an integration without details answers; the page then shows no facts block instead of an error. */
export const isDetailsUnsupported = (error: unknown): boolean => error instanceof ApiError && error.code === "integration_details_unsupported";

/** The facts of an item page. Person facts arrive with `value: null` (ADR 0080); this renders what the API sends. */
export function useItemDetails(app: LookupApp, id: string) {
  const { data: info } = useInfo();
  const capable = info?.integrations.find((i) => i.name === app)?.details !== false;
  return useQuery({
    queryKey: detailsKey(app, id),
    queryFn: ({ signal }) => apiFetch<ItemDetails>(`/api/v1/lookup/${app}/${encodeURIComponent(id)}/details`, { signal }),
    enabled: capable,
    retry: false,
  });
}
