// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetchWithHeaders } from "../../api/client";
import { useDebounced, type LayoutOptions } from "../layout/ql";
import { PREVIEW_DEBOUNCE_MS, toDataUrl } from "../lookup/api";
import { readKeptAnswer } from "../lookup/keptStyle";

/**
 * One line as the printer will draw it, from the line's stored snapshot (no lookup runs, so a manual line has a
 * preview too). The picture follows the line's version: a new layout or copies count draws again. The same shape as
 * the item view's preview, so `LabelPreview` shows both. The server draws for the tape the printer reports now, so the
 * loaded tape is part of the key: after a tape change the picture is drawn again, not shown from the old width.
 *
 * A Kept label also answers the variant that was drawn (with its size) and what each direction does on the medium, in
 * two headers; they are read as they are (`variant`, `directions`), never worked out here. A page printer draws one cell
 * of `sheetType`.
 */
export function useInboxPreview(line: { id: string; version: number }, printerKey: string | null, layout?: LayoutOptions, tape?: string | number | null, sheetType?: string | null) {
  // A run of clicks on the direction choice asks for one preview, not one per click.
  const wanted = JSON.stringify(layout ?? null);
  const settled = useDebounced(wanted, PREVIEW_DEBOUNCE_MS);
  const asked = JSON.parse(settled) as LayoutOptions | null;
  const query = useQuery({
    queryKey: ["inbox-preview", line.id, line.version, printerKey, tape ?? null, sheetType ?? null, settled],
    queryFn: async () => {
      const { data, headers } = await apiFetchWithHeaders<Blob>("/api/v1/inbox/preview", {
        method: "POST",
        as: "blob",
        json: { item_id: line.id, printer_key: printerKey, ...(sheetType ? { sheet_type: sheetType } : {}), ...asked },
      });
      return { url: await toDataUrl(data), ...readKeptAnswer(headers) };
    },
    // Not while the choice is still moving (the debounce has not caught up): that request would be a wrong one.
    enabled: printerKey !== null && settled === wanted,
    retry: false,
    staleTime: 60_000,
    // The old picture stays (dimmed) while the new one is drawn, so the preview does not flash empty.
    placeholderData: keepPreviousData,
  });
  return {
    url: query.data?.url ?? null,
    variant: query.data?.variant ?? null,
    directions: query.data?.directions ?? null,
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    isRefreshing: query.isPlaceholderData || settled !== wanted,
  };
}
