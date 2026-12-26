// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { ambiguousLookup, type LookupCandidate } from "../../api/errorDetail";
import { queryString } from "../../api/queryString";
import type { components } from "../../api/schema.gen";

export type LocationAssetsPage = components["schemas"]["LocationAssetsPage"];

/** Assets a page shows; a longer list is paged (spec 8.4). */
export const LOCATION_PAGE_SIZE = 50;

/**
 * "Select all N" is offered for a list of at most this many assets, which is two pages: they come in one request of the
 * largest page the route allows (`LOOKUP_PAGE_SIZE_MAX`, 100 in the backend; a Select all at this bound is exercised
 * against the real route in `e2e/location.spec.ts`). Below a page the whole list is on screen already, and above two a
 * selection stays one page. #383 names no threshold (the upper bound of a bulk print and the confirmation above it are
 * open and belong to P5); until that sets one, this is the bound of what one click selects.
 */
export const BULK_SELECT_LIMIT = 2 * LOCATION_PAGE_SIZE;

/**
 * What the hub reads of one location per request (`include_sublocations` walks children): past these `truncated` is set.
 * The reads of Snipe-IT are bounded too (`_ASSET_READS` in the plugin), and a location that may hold assets is left unread.
 */
export const LOCATION_ASSET_BOUND = 1000;
export const LOCATION_CHILD_BOUND = 200;
export const LOCATION_READ_BOUND = 24;

export interface LocationAssetsAsk {
  page: number;
  size: number;
  includeSublocations: boolean;
}

/** Under `["lookup", "snipeit"]`, so what a changed person switch drops is dropped here too. */
export const locationAssetsKey = (code: string, ask: LocationAssetsAsk) =>
  ["lookup", "snipeit", "location-assets", code, ask.page, ask.size, ask.includeSublocations] as const;

export const fetchLocationAssets = (code: string, ask: LocationAssetsAsk, signal?: AbortSignal) =>
  apiFetch<LocationAssetsPage>(
    `/api/v1/lookup/snipeit/loc/${encodeURIComponent(code)}/assets${queryString({ page: ask.page, page_size: ask.size, include_sublocations: ask.includeSublocations })}`,
    signal ? { signal } : {},
  );

/** One page of the assets at a Snipe-IT location. The key holds code, page, size and switch: an answer for another one is another entry. */
export const useLocationAssets = (code: string, ask: LocationAssetsAsk) =>
  useQuery({
    queryKey: locationAssetsKey(code, ask),
    queryFn: ({ signal }) => fetchLocationAssets(code, ask, signal),
    // The rows of the page before stay on screen (inert, dimmed) while the next ones load, so the page does not jump.
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 30_000,
    // The list under a selection must not change by itself when the tab is entered again.
    refetchOnWindowFocus: false,
  });

/** What a refused or failed read of the location route means for the page: one calm state each, never mixed. */
export type LocationProblem =
  /** A real search found nothing (404 `location_not_found`). */
  | { kind: "not-found" }
  /** The text cannot be a location code; it was not sent to Snipe-IT (422 `location_code_invalid`). */
  | { kind: "invalid" }
  /** Several locations carry the code (409 `app-lookup-ambiguous`). */
  | { kind: "several"; candidates: LookupCandidate[]; total: number }
  /** The code is shorter than the hub can search for (422 `app-lookup-too-broad`). */
  | { kind: "too-broad" }
  | { kind: "not-set-up" }
  /** Snipe-IT did not answer (502 `integration_lookup_failed`). */
  | { kind: "down" }
  /** The hub itself could not be reached. */
  | { kind: "offline" }
  | { kind: "other" };

export function locationProblemOf(error: unknown): LocationProblem {
  if (!(error instanceof ApiError)) return { kind: "other" };
  if (error.status === 404 && error.code === "location_not_found") return { kind: "not-found" };
  if (error.status === 422 && error.code === "location_code_invalid") return { kind: "invalid" };
  const several = ambiguousLookup(error);
  if (several) return { kind: "several", ...several };
  if (error.status === 422 && error.code === "app-lookup-too-broad") return { kind: "too-broad" };
  if (error.status === 503 && error.code === "integration_not_configured") return { kind: "not-set-up" };
  if (error.code === "integration_lookup_failed") return { kind: "down" };
  if (error.status === 0 && error.code === "network_error") return { kind: "offline" };
  return { kind: "other" };
}
