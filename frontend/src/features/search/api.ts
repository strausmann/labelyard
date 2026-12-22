// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import { queryString } from "../../api/queryString";
import type { components } from "../../api/schema.gen";
import { useInfo } from "../../app/session";
import { useDebounced } from "../layout/ql";
import type { LookupApp } from "../lookup/cart";

export type LookupPage = components["schemas"]["LookupPage"];
export type AggregateSearch = components["schemas"]["AggregateSearch"];
export type SearchGroup = components["schemas"]["SearchGroup"];

/** How long the text must rest before it is sent: typing fast must not ask an integration per key. */
export const SEARCH_DEBOUNCE_MS = 300;
/** The API takes 2 to 200 characters; one character is never sent. */
export const SEARCH_MIN_CHARS = 2;
export const SEARCH_MAX_CHARS = 200;

/** The text a query runs on for `q`, or null while it is too short (no waiting). */
export function searchTextOf(q: string): string | null {
  // Characters, not UTF-16 units: the API counts characters, and a cut must not split a surrogate pair.
  const chars = [...q.trim()].slice(0, SEARCH_MAX_CHARS);
  return chars.length >= SEARCH_MIN_CHARS ? chars.join("") : null;
}

/** The text the query runs on: `searchTextOf` of what has rested for the debounce time. The raw text stays out of the query key's logs by being the only variable part. */
export function useSearchText(q: string): string | null {
  return searchTextOf(useDebounced(q.trim(), SEARCH_DEBOUNCE_MS));
}

/** One integration's items matching `q` (`GET /lookup/{app}`); only for an integration that can list its items. */
export function useIntegrationSearch(app: LookupApp, q: string, page = 1) {
  const text = useSearchText(q);
  const { data: info } = useInfo();
  const capable = info?.integrations.find((i) => i.name === app)?.searchable !== false;
  return useQuery({
    queryKey: ["lookup-search", app, text, page] as const,
    queryFn: ({ signal }) => apiFetch<LookupPage>(`/api/v1/lookup/${app}${queryString({ q: text, page })}`, { signal }),
    enabled: text !== null && capable,
    // No blank list between keystrokes, but only for the same app and a text that is still valid: another app's items, or the list of a cleared search, are never shown.
    placeholderData: (previous, previousQuery) => (text !== null && previousQuery?.queryKey[1] === app ? previous : undefined),
    retry: false,
  });
}

/** Every searchable integration at once (`GET /lookup/search`); a slow or failing one is a group with a status, never an error. */
export function useSearchAll(q: string) {
  const text = useSearchText(q);
  return useQuery({
    queryKey: ["lookup-search-all", text] as const,
    queryFn: ({ signal }) => apiFetch<AggregateSearch>(`/api/v1/lookup/search${queryString({ q: text })}`, { signal }),
    enabled: text !== null,
    placeholderData: (previous) => (text !== null ? previous : undefined),
    retry: false,
  });
}

/** The status of one integration's group, undefined when it has none (not searchable, not asked). A pure helper, so the hook returns the query itself and keeps TanStack's tracked props. */
export const groupStatusOf = (data: AggregateSearch | undefined, app: string): SearchGroup["status"] | undefined => data?.groups.find((g) => g.app === app)?.status;

/** The aggregate with one integration's group replaced by a fresh answer for that integration alone; the other groups are untouched. */
export function mergeGroup(current: AggregateSearch, fresh: AggregateSearch, app: string): AggregateSearch {
  const groups = current.groups.map((g) => (g.app === app ? (fresh.groups.find((f) => f.app === app) ?? g) : g));
  const exact = [...current.exact.filter((e) => e.app !== app), ...fresh.exact.filter((e) => e.app === app)];
  // Keep the order of the first answer: the app's exact hit may now be there, the list order of the groups stays.
  const order = new Map(current.exact.map((e, index) => [e.app, index]));
  exact.sort((a, b) => (order.get(a.app) ?? Infinity) - (order.get(b.app) ?? Infinity));
  return { ...current, groups, exact, query_is_exact_id: current.query_is_exact_id || fresh.query_is_exact_id };
}

/** Asks one integration again (`apps=<app>`) and puts its group into the shown answer; no other integration is asked. */
export function useSearchAgain(text: string | null) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (app: string) => apiFetch<AggregateSearch>(`/api/v1/lookup/search${queryString({ q: text, apps: app })}`),
    onSuccess: (fresh, app) => {
      client.setQueryData<AggregateSearch>(["lookup-search-all", text], (current) => (current ? mergeGroup(current, fresh, app) : current));
    },
  });
}
