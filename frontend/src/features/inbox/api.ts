// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { ApiError, apiFetch } from "../../api/client";
import { randomUuid } from "../../api/randomId";
import type { components } from "../../api/schema.gen";
import type { LayoutOptions } from "../layout/ql";
import { watchBatch, watchPrint } from "../jobs/printWatch";
import { statusKey } from "../printers/api";
import { SHEET_PREVIEW_KEY } from "../sheets/keys";
import { previewRetry, previewRetryDelay, sheetsListKey, typesListKey } from "../sheets/api";
import { defaultContentTypeFor, spoolLineContentType, useIsLookupApp } from "../lookup/apps";
import type { KeptStyleLayout } from "../lookup/keptStyle";
import type { AddItem, CartItem, ContentType, LookupApp } from "../lookup/cart";

export type InboxRead = components["schemas"]["InboxRead"];
export type InboxLine = components["schemas"]["InboxItemRead"];
export type InboxSummary = components["schemas"]["InboxSummaryResponse"];
export type InboxPrintResponse = components["schemas"]["InboxPrintResponse"];
export type InboxSheetRequest = components["schemas"]["InboxSheetRequest"];
export type InboxSheetPreview = components["schemas"]["InboxSheetPreview"];
export type InboxSheetPrintResponse = components["schemas"]["InboxSheetPrintResponse"];

/** The one query key of the inbox; `inbox.changed` events invalidate it (api/events.ts). */
export const INBOX_KEY = ["inbox"] as const;
/** The counts without the lines. A child of `INBOX_KEY`, so the same events (and every mutation) refresh it. */
export const INBOX_SUMMARY_KEY = [...INBOX_KEY, "summary"] as const;

/** The tagged layout reference the server stores for a content type. */
export const layoutOf = (contentType: ContentType) => ({ kind: "content_type", content_type: contentType });

/** A layout a line can be given: a generic content type, or a Kept style with a direction (`kept_style`). */
export type LineLayout = ContentType | KeptStyleLayout;
/** The tagged layout of either: a `kept_style` layout goes as it is. */
const layoutValueOf = (layout: LineLayout): Record<string, unknown> => (typeof layout === "string" ? layoutOf(layout) : { ...layout });

/**
 * A label line that the cart-shaped parts of the UI can show: it came from an integration (an `item_ref` and a known
 * source app), so the hub can look it up again. Manual and image lines have no such identity (printing them is a
 * later task).
 */
export function lineToCartItem(line: InboxLine, isLookupApp: (value: string) => value is LookupApp): CartItem | null {
  if (line.kind !== "label" || line.item_ref === null || !isLookupApp(line.source_app)) return null;
  const app = line.source_app;
  const stored = line.layout?.kind === "content_type" ? (line.layout.content_type as ContentType) : defaultContentTypeFor(app);
  return {
    app,
    id: line.item_ref,
    name: line.title ?? line.snapshot?.title ?? line.item_ref,
    content_type: spoolLineContentType(app, stored),
    copies: line.copies,
  };
}

export function useInbox() {
  return useQuery({ queryKey: INBOX_KEY, queryFn: () => apiFetch<InboxRead>("/api/v1/inbox") });
}

/** The counts and limits only (`GET /inbox/summary`): what the bell needs on every page, without up to 500 lines. */
export function useInboxSummary() {
  return useQuery({ queryKey: INBOX_SUMMARY_KEY, queryFn: () => apiFetch<InboxSummary>("/api/v1/inbox/summary") });
}

/** The lines the cart-shaped UI shows, with the server line each belongs to (for its `version`). */
export function useCartLines(): { item: CartItem; line: InboxLine }[] {
  const { data } = useInbox();
  const isLookupApp = useIsLookupApp();
  return useMemo(
    () =>
      (data?.items ?? []).flatMap((line) => {
        const item = lineToCartItem(line, isLookupApp);
        return item === null ? [] : [{ item, line }];
      }),
    [data, isLookupApp],
  );
}

const sameKey = (a: { app: string; id: string }, b: { app: string; id: string }) => a.app === b.app && a.id === b.id;

/** What the hub takes in one `POST /inbox/items` (`MAX_ITEMS_PER_REQUEST` in the backend). */
export const MAX_ADD_PER_REQUEST = 50;

const MAX_COPIES = 10;
const clamp = (n: number) => Math.min(MAX_COPIES, Math.max(1, Math.round(Number.isFinite(n) ? n : 1)));

/** A random key per user action: a retry of the same request is safe, a second click is a second copy. */
const newKey = randomUuid;

export interface InboxMutations {
  add(item: AddItem): Promise<void>;
  /** Several lines in one request (at most `MAX_ADD_PER_REQUEST`), all or none. */
  addMany(items: readonly AddItem[]): Promise<void>;
  setCopies(target: { id: string; version: number } | { app: string; id: string }, copies: number): Promise<void>;
  setLayout(target: { id: string; version: number } | { app: string; id: string }, layout: LineLayout): Promise<void>;
  remove(target: { id: string; version: number } | { app: string; id: string }): Promise<void>;
  removeMany(targets: readonly ({ id: string; version: number } | { app: string; id: string })[]): Promise<void>;
  /**
   * Takes out what a print took, no more: a line that was raised meanwhile keeps the copies that were never sent,
   * a line left with nothing goes (the lines are read from the inbox as it is now, not as the print saw it).
   */
  takeOut(sent: readonly { app: string; id: string; copies: number }[]): Promise<void>;
  clear(): Promise<void>;
}

/**
 * The writes of the inbox. A change names the line's `version` as this browser last saw it; a 409 means another
 * device or tab changed the line first, so the inbox is read again before the error goes on to the caller.
 */
export function useInboxMutations(): InboxMutations {
  const client = useQueryClient();
  const cached = () => client.getQueryData<InboxRead>(INBOX_KEY);

  /** The line a target means: a server line as it is, or the line of an app and id in the cached inbox. */
  const lineOf = (target: { id: string; version: number } | { app: string; id: string }): { id: string; version: number } => {
    if ("version" in target) return { id: target.id, version: target.version };
    const found = cached()?.items.find((l) => l.item_ref !== null && sameKey({ app: l.source_app, id: l.item_ref }, target));
    if (!found) throw new Error("This line is not in the print inbox.");
    return found;
  };

  const settle = async <T,>(work: () => Promise<T>): Promise<T> => {
    try {
      return await work();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) await client.invalidateQueries({ queryKey: INBOX_KEY });
      throw error;
    }
  };
  const refresh = () => client.invalidateQueries({ queryKey: INBOX_KEY });

  const patch = (target: Parameters<InboxMutations["setCopies"]>[0], body: { copies?: number; layout?: Record<string, unknown> }) =>
    settle(async () => {
      const line = lineOf(target);
      await apiFetch(`/api/v1/inbox/items/${encodeURIComponent(line.id)}`, { method: "PATCH", json: { ...body, version: line.version } });
      await refresh();
    });

  /** One request for up to `MAX_ADD_PER_REQUEST` lines: the hub stores all of them or none (its own rule), in the order given. */
  const addMany = (items: readonly AddItem[]) =>
    settle(async () => {
      if (items.length > MAX_ADD_PER_REQUEST) throw new Error(`At most ${MAX_ADD_PER_REQUEST} lines go into the print inbox in one request.`);
      await apiFetch("/api/v1/inbox/items", {
        method: "POST",
        json: {
          items: items.map((item) => ({
            lookup: { app: item.app, identifier: item.id },
            // Left out, the hub applies the integration's default for the item (Kept: the format of its kind).
            ...(item.copies !== undefined ? { copies: clamp(item.copies) } : {}),
            // A Kept item from the dialog brings the look a person chose; otherwise a chosen content type.
            ...(item.layout !== undefined ? { layout: item.layout } : item.content_type !== undefined ? { layout: layoutOf(item.content_type) } : {}),
            // Display data for the case the source cannot be reached: the line is then parked with this name.
            data: { title: item.name, primary_id: item.id },
            idempotency_key: item.idempotency_key ?? newKey(),
          })),
        },
      });
      await refresh();
    });

  return {
    add: (item) => addMany([item]),
    addMany,
    setCopies: (target, copies) => patch(target, { copies: clamp(copies) }),
    setLayout: (target, layout) => patch(target, { layout: layoutValueOf(layout) }),
    remove: (target) =>
      settle(async () => {
        const line = lineOf(target);
        await apiFetch(`/api/v1/inbox/items/${encodeURIComponent(line.id)}?version=${line.version}`, { method: "DELETE" });
        await refresh();
      }),
    removeMany: (targets) =>
      settle(async () => {
        if (targets.length === 0) return;
        const lines = targets.map(lineOf);
        await apiFetch("/api/v1/inbox/remove", { method: "POST", json: { items: lines.map((l) => ({ id: l.id, version: l.version })) } });
        await refresh();
      }),
    takeOut: (sent) =>
      settle(async () => {
        const lines = cached()?.items ?? [];
        const gone: { id: string; version: number }[] = [];
        const lowered: { id: string; version: number; copies: number }[] = [];
        for (const line of lines) {
          if (line.item_ref === null) continue;
          const took = sent.filter((s) => sameKey(s, { app: line.source_app, id: line.item_ref! })).reduce((sum, s) => sum + s.copies, 0);
          if (took === 0) continue;
          const left = line.copies - took;
          if (left <= 0) gone.push({ id: line.id, version: line.version });
          else lowered.push({ id: line.id, version: line.version, copies: clamp(left) });
        }
        for (const l of lowered) {
          await apiFetch(`/api/v1/inbox/items/${encodeURIComponent(l.id)}`, { method: "PATCH", json: { copies: l.copies, version: l.version } });
        }
        if (gone.length > 0) await apiFetch("/api/v1/inbox/remove", { method: "POST", json: { items: gone } });
        await refresh();
      }),
    clear: () =>
      settle(async () => {
        await apiFetch("/api/v1/inbox", { method: "DELETE", json: { revision: cached()?.revision ?? 0 } });
        await refresh();
      }),
  };
}

/**
 * Prints the listed lines (id and version as this browser read them) as one batch on a tape printer. The hub takes
 * the printed lines out of the inbox; the answer says which stayed (`kept_changed`) and which could not be taken out
 * (`unsettled`). `layout` is the direction and arrangement the user picked for this print (the printer's stored default when absent). A refusal that means the inbox moved (a stale version, a line another device holds) reads the inbox
 * again before it goes on to the caller, so the page shows the real state.
 */
export function usePrintInbox(): (printerKey: string, lines: readonly { id: string; version: number }[], layout?: LayoutOptions) => Promise<InboxPrintResponse> {
  const client = useQueryClient();
  return async (printerKey, lines, layout) => {
    let accepted: InboxPrintResponse;
    try {
      accepted = await apiFetch<InboxPrintResponse>(`/api/v1/inbox/print/${encodeURIComponent(printerKey)}`, {
        method: "POST",
        json: { items: lines.map(({ id, version }) => ({ id, version })), ...layout },
      });
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) await client.invalidateQueries({ queryKey: INBOX_KEY });
      throw error;
    }
    watchBatch("cart", accepted);
    void client.invalidateQueries({ queryKey: ["jobs"] });
    await client.invalidateQueries({ queryKey: INBOX_KEY });
    return accepted;
  };
}

/** Stands in for the request while there is none: the query is off then and never sends it. */
export const NO_SHEET_REQUEST: InboxSheetRequest = { items: [], placements: [], expected_cells: null, tray: null };

/**
 * The selected lines placed onto one sheet, drawn by the hub; nothing is written. The key sits under the sheet previews'
 * (`sheet.updated` refreshes it when a placement names that sheet) and carries the lines' versions, so a changed line
 * asks again. Only `too-many-previews` is retried.
 */
export const useInboxSheetPreview = (printerId: string, request: InboxSheetRequest, enabled = true) =>
  useQuery({
    queryKey: [SHEET_PREVIEW_KEY, printerId, request, "inbox"],
    queryFn: () => apiFetch<InboxSheetPreview>(`/api/v1/inbox/sheet/preview/${encodeURIComponent(printerId)}`, { method: "POST", json: request }),
    enabled,
    retry: previewRetry,
    retryDelay: previewRetryDelay,
    refetchOnWindowFocus: false,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

/**
 * Prints the planned sheet. The hub takes the printed lines out of the inbox itself (`kept_changed` and `unsettled` say
 * what it could not). A refusal that means the inbox moved reads the inbox again before it reaches the caller.
 */
export function usePrintInboxSheet(printerId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (request: InboxSheetRequest) =>
      apiFetch<InboxSheetPrintResponse>(`/api/v1/inbox/sheet/print/${encodeURIComponent(printerId)}`, { method: "POST", json: request }),
    onSuccess: (response) => void watchPrint({ kind: "sheet", printerId, jobIds: response.pages.map((p) => p.job_id) }),
    onError: (error) => {
      const jobs = error instanceof ApiError && Array.isArray(error.errorDetail?.job_ids) ? (error.errorDetail.job_ids as string[]) : [];
      if (jobs.length > 0) watchPrint({ kind: "sheet", printerId, jobIds: jobs });
      if (error instanceof ApiError && error.status === 409) void client.invalidateQueries({ queryKey: INBOX_KEY });
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: INBOX_KEY });
      void client.invalidateQueries({ queryKey: sheetsListKey });
      void client.invalidateQueries({ queryKey: typesListKey });
      void client.invalidateQueries({ queryKey: [SHEET_PREVIEW_KEY] });
      void client.invalidateQueries({ queryKey: ["jobs"] });
      void client.invalidateQueries({ queryKey: ["printers", printerId, "queue"] });
      void client.invalidateQueries({ queryKey: statusKey(printerId) });
    },
  });
}
