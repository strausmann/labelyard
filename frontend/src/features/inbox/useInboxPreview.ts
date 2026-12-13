// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch } from "../../api/client";
import { toDataUrl } from "../lookup/api";

/**
 * One line as the printer will draw it, from the line's stored snapshot (no lookup runs, so a manual line has a
 * preview too). The picture follows the line's version: a new layout or copies count draws again. The same shape as
 * the item view's preview, so `LabelPreview` shows both.
 */
export function useInboxPreview(line: { id: string; version: number }, printerKey: string | null) {
  const query = useQuery({
    queryKey: ["inbox-preview", line.id, line.version, printerKey],
    queryFn: () =>
      apiFetch<Blob>("/api/v1/inbox/preview", { method: "POST", as: "blob", json: { item_id: line.id, printer_key: printerKey } }).then(toDataUrl),
    enabled: printerKey !== null,
    retry: false,
    staleTime: 60_000,
    // The old picture stays (dimmed) while the new one is drawn, so the preview does not flash empty.
    placeholderData: keepPreviousData,
  });
  return {
    url: query.data ?? null,
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    isRefreshing: query.isPlaceholderData,
  };
}
