// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { ApiError, apiFetch } from "../../../api/client";
import type { components } from "../../../api/schema.gen";
import { toDataUrl } from "../../lookup/api";
import { CHECK_KEY } from "../useInboxCheck";
import { INBOX_KEY } from "../api";

export type RefreshResult = components["schemas"]["InboxRefreshRead"];
export type RefreshItem = components["schemas"]["RefreshItemRead"];
export type RefreshChange = components["schemas"]["RefreshChange"];

/** Where a refresh error belongs: the bar above the list, or the open detail of one line. */
export type RefreshFailure = { where: "bar" | string; kind: "refresh" | "accept"; error: unknown };

/** The key of the inbox line previews (`useInboxPreview`); an accepted line draws again under its new version. */
const PREVIEW_KEY = "inbox-preview";

/** A refusal that only a new refresh can cure: the lines moved on, or the refresh is gone. */
export function needsNewRefresh(error: unknown): boolean {
  return error instanceof ApiError && (error.code === "inbox_item_changed" || error.code === "refresh_expired" || error.code === "refresh_not_found");
}

/**
 * The picture of one refreshed line, as the hub draws it: `before` is the stored data, `after` what accepting would
 * store. The answer has the shape of the preview hooks', so it can be shown like them.
 */
/** What the pictures are drawn for: a printer, and for a page printer the sheet type whose first cell is drawn. */
export interface RenderTarget {
  printer: string;
  sheetType: string | null;
  /** The tape the printer reports now (a tape printer's pictures are drawn for it); null for a page printer. */
  tape: string | number | null;
}

export function useRefreshRender(refreshId: string, itemId: string, side: "before" | "after", target: RenderTarget | null) {
  const printerKey = target?.printer ?? null;
  const query = useQuery({
    queryKey: ["inbox-refresh-render", refreshId, itemId, side, target],
    queryFn: () => {
      const sheet = target?.sheetType ? `&sheet_type=${encodeURIComponent(target.sheetType)}` : "";
      return apiFetch<Blob>(`/api/v1/inbox/refresh/${encodeURIComponent(refreshId)}/items/${encodeURIComponent(itemId)}/render?side=${side}&printer=${encodeURIComponent(printerKey ?? "")}${sheet}`, { as: "blob" }).then(toDataUrl);
    },
    enabled: target !== null,
    retry: false,
    staleTime: 60_000,
  });
  return { url: query.data ?? null, isPending: query.isPending && target !== null, isError: query.isError, error: query.error };
}

export interface RefreshFlow {
  result: RefreshResult | null;
  /** The changed lines nobody has decided yet (not accepted, not kept). */
  pending: readonly RefreshItem[];
  /** What each line of the inbox shows as its badge, by line id. */
  badges: ReadonlyMap<string, "changed" | "unavailable" | "ambiguous" | "too_broad" | "deleted">;
  busy: boolean;
  failure: RefreshFailure | null;
  refresh(): Promise<void>;
  /** Accept the named lines (`ids`), or every pending line (`"all"`: `all:true` when nothing was decided yet). */
  accept(target: readonly string[] | "all", where: "bar" | string): Promise<void>;
  /** Keep the stored data: nothing is sent, the line is only no longer offered. */
  keep(ids: readonly string[]): void;
  dismiss(): void;
}

/**
 * One refresh of the print inbox and what the user does with it. A refresh only looks: nothing changes until a line is
 * accepted, and keeping is a decision of this browser alone (the refresh expires on the server by itself).
 */
export function useRefreshFlow(): RefreshFlow {
  const client = useQueryClient();
  const [result, setResult] = useState<RefreshResult | null>(null);
  const [decided, setDecided] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<RefreshFailure | null>(null);

  const pending = useMemo(() => (result?.items ?? []).filter((i) => i.status === "changed" && !decided.has(i.item_id)), [result, decided]);
  const badges = useMemo(() => {
    const map = new Map<string, "changed" | "unavailable" | "ambiguous" | "too_broad" | "deleted">();
    for (const i of result?.items ?? []) {
      if (i.status === "changed" && !decided.has(i.item_id)) map.set(i.item_id, "changed");
      else if (i.status === "unavailable") {
        // The source answered but the code needs fixing there: its own badge, not "unreachable".
        map.set(i.item_id, i.reason === "app-lookup-ambiguous" ? "ambiguous" : i.reason === "app-lookup-too-broad" ? "too_broad" : "unavailable");
      } else if (i.status === "deleted") map.set(i.item_id, i.status);
    }
    return map;
  }, [result, decided]);

  const refresh = useCallback(async () => {
    setBusy(true);
    setFailure(null);
    try {
      const next = await apiFetch<RefreshResult>("/api/v1/inbox/refresh", { method: "POST", json: {} });
      setResult(next);
      setDecided(new Set());
    } catch (error) {
      setFailure({ where: "bar", kind: "refresh", error });
    } finally {
      setBusy(false);
    }
  }, []);

  const accept = useCallback(
    async (target: readonly string[] | "all", where: "bar" | string) => {
      if (result === null) return;
      const named = target === "all" ? pending : pending.filter((i) => target.includes(i.item_id));
      if (named.length === 0) return;
      // `all:true` takes exactly the lines the server holds as changed; once one was kept or accepted that would take it
      // (again), so the remaining lines are named.
      const body = target === "all" && decided.size === 0 ? { all: true } : { items: named.map((i) => ({ item_id: i.item_id, item_version: i.item_version })) };
      setBusy(true);
      setFailure(null);
      try {
        await apiFetch(`/api/v1/inbox/refresh/${encodeURIComponent(result.refresh_id)}/accept`, { method: "POST", json: body });
        setDecided((before) => new Set([...before, ...named.map((i) => i.item_id)]));
        // The accepted lines carry a new version: the line previews and checks are drawn again under it.
        void client.invalidateQueries({ queryKey: [PREVIEW_KEY] });
        void client.invalidateQueries({ queryKey: [CHECK_KEY] });
        await client.invalidateQueries({ queryKey: INBOX_KEY });
      } catch (error) {
        setFailure({ where, kind: "accept", error });
        if (error instanceof ApiError && error.status === 409) void client.invalidateQueries({ queryKey: INBOX_KEY });
      } finally {
        setBusy(false);
      }
    },
    [client, decided, pending, result],
  );

  const keep = useCallback((ids: readonly string[]) => {
    setFailure(null);
    setDecided((before) => new Set([...before, ...ids]));
  }, []);
  const dismiss = useCallback(() => {
    setResult(null);
    setDecided(new Set());
    setFailure(null);
  }, []);

  return { result, pending, badges, busy, failure, refresh, accept, keep, dismiss };
}
