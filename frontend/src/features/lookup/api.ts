// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch, apiFetchWithHeaders } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { watchBatch } from "../jobs/printWatch";
import { PRESETS, useDebounced, type LayoutOptions, type Orientation, type Preset } from "../layout/ql";
import { isSpoolLabel, KEPT_STYLES, LOOKUP_CONTENT_TYPES, type KeptStyle } from "./apps";
import { readKeptAnswer, type KeptStyleLayout } from "./keptStyle";
import { MAX_COPIES, submitBatch, type CartItem, type ContentType, type LookupApp } from "./cart";

export type LookupResult = components["schemas"]["LookupResult"];

/** A data URL has no lifetime to manage (an object URL would need revoking at the right moment). */
export async function toDataUrl(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:${blob.type || "image/png"};base64,${btoa(binary)}`;
}

export const PREVIEW_DEBOUNCE_MS = 200;

export const lookupKey = (app: string, id: string) => ["lookup", app, id] as const;

export const useLookup = (app: LookupApp, id: string) =>
  useQuery({
    queryKey: lookupKey(app, id),
    queryFn: () => apiFetch<LookupResult>(`/api/v1/lookup/${app}/${encodeURIComponent(id)}`),
    retry: false,
  });

/** The spool label's data from a Spoolman lookup (`extra.swatch`), sent back as `data.swatch`; else undefined. */
export const swatchOf = (item: LookupResult): unknown | undefined => {
  const swatch = item.extra?.swatch;
  return swatch && typeof swatch === "object" ? swatch : undefined;
};

/** The kinds of item an integration's label rules tell apart (Kept: a box, a place, a thing). */
export type LabelKind = "container" | "place" | "thing";
const LABEL_KINDS: readonly string[] = ["container", "place", "thing"];

/** How the integration wants the item printed to start with (`extra.label_defaults`, the server's one rule). */
export interface LabelDefaults {
  /** The style of the kind's Kept label; a style this build does not know makes the whole set unusable. */
  style: KeptStyle;
  contentType: ContentType;
  preset: Preset;
  /** `null` is the hub's `auto`: no direction of the kind's own, so the printer's stored default or the tape decides. */
  orientation: Orientation | null;
  copies: number;
  /** Which of the integration's label rules the item follows; `null` when the answer names none this build knows. */
  kind: LabelKind | null;
  /** Where each part of the label comes from, with what it holds for this item (the hub's answer, rendered as is). */
  sources: LabelSource[];
  /** A key for a remark the hub wants shown with the sources (`place_left_off`); unknown keys are not shown. */
  note: string | null;
  /**
   * Whether the hub built Kept facts for the item (`has_facts`), so a style and a direction mean something. A thing whose
   * short ID is still pending has none and prints its generic label (spec 5.2, Task 13). An answer without the flag
   * counts as no facts: the dialog never asks the hub for a Kept label it cannot draw.
   */
  hasFacts: boolean;
}

export interface LabelSource {
  /** `qr`, `line_1`, `line_2` or `line_3`. */
  line: string;
  /** What the part holds: `address`, `name`, `brand_model`, `place_path`, `code` (others show as given). */
  source: string;
  value: string | null;
}

/**
 * The print defaults a lookup answered, or `null` when it gave none or something this build cannot use: a value that
 * is out of range makes the whole set unusable, so the dialog starts as it does for any item instead of half-applying.
 */
export function labelDefaultsOf(item: LookupResult): LabelDefaults | null {
  const raw = item.extra?.label_defaults;
  if (raw === null || typeof raw !== "object") return null;
  const d = raw as Record<string, unknown>;
  // P5b: the dialog still starts from the Classic values until its own style choice is built. `auto` is no direction:
  // a migrated install stores across or along (so it starts as rc.2 did), a new one leaves it to the printer and tape.
  const contentType = LOOKUP_CONTENT_TYPES.find((c) => c === d.classic_content_type);
  const preset = PRESETS.find((p) => p === d.classic_layout_preset);
  const orientation = d.orientation === "along" || d.orientation === "across" ? d.orientation : d.orientation === "auto" ? null : undefined;
  const copies = d.copies;
  const style = KEPT_STYLES.find((k) => k === d.style);
  if (!style || !contentType || !preset || orientation === undefined) return null;
  if (typeof copies !== "number" || !Number.isInteger(copies) || copies < 1 || copies > MAX_COPIES) return null;
  const kind = LABEL_KINDS.find((k) => k === d.kind);
  const sources = Array.isArray(d.sources)
    ? d.sources.flatMap((row: unknown): LabelSource[] => {
        const r = row as Record<string, unknown>;
        return r && typeof r.line === "string" && typeof r.source === "string" ? [{ line: r.line, source: r.source, value: typeof r.value === "string" ? r.value : null }] : [];
      })
    : [];
  const hasFacts = typeof d.has_facts === "boolean" ? d.has_facts : false;
  return { style, contentType, preset, orientation, copies, kind: (kind as LabelKind | undefined) ?? null, sources, note: typeof d.note === "string" ? d.note : null, hasFacts };
}

/** Why the integration cannot print this item yet (`extra.label_blocked`), or `null`. Only one reason exists today. */
export const labelBlockedOf = (item: LookupResult): "web_address_required" | null => (item.extra?.label_blocked === "web_address_required" ? "web_address_required" : null);

const secondaryOf = (item: LookupResult): string[] => {
  const s = item.extra?.secondary;
  return Array.isArray(s) ? s.filter((x): x is string => typeof x === "string") : [];
};

/**
 * The label as a PNG, drawn from what the lookup returned. The print itself looks the item
 * up again on the server, so the preview is a close picture, not a promise.
 *
 * A Kept label (`kept`: the style and direction a person chose, sent as `kept_layout`) also answers the variant the hub
 * drew and what each direction does on the tape; they are read as they are (`variant`, `directions`).
 */
export function usePreviewImage(item: LookupResult, contentType: ContentType, tapeMm: number, enabled = true, layout?: LayoutOptions, kept?: KeptStyleLayout) {
  // A run of clicks on the layout choice asks for one preview, not one per click.
  // The spool label is one fixed across image: no orientation or preset ever travels with it (#346).
  const wanted = JSON.stringify(isSpoolLabel(contentType) ? null : (layout ?? null));
  const settled = useDebounced(wanted, PREVIEW_DEBOUNCE_MS);
  const asked = JSON.parse(settled) as LayoutOptions | null;
  const swatch = swatchOf(item);
  const ownLines = labelDefaultsOf(item) !== null;
  const query = useQuery({
    queryKey: ["preview", item.app, item.id, item.name, contentType, tapeMm, settled, JSON.stringify(swatch ?? null), ownLines, JSON.stringify(kept ?? null)],
    queryFn: async () => {
      const { data: blob, headers } = await apiFetchWithHeaders<Blob>("/api/v1/render/preview", {
        method: "POST",
        as: "blob",
        json: {
          content_type: contentType,
          tape_mm: tapeMm,
          ...asked,
          ...(kept ? { kept_layout: kept } : {}),
          // An item that brings its own label (Kept: name, brand and model, code) is drawn from the hub's lookup: the
          // name and id this page holds would put the id first, which is not the label a print draws.
          data: ownLines
            ? {}
            : {
                title: item.name,
                primary_id: item.id,
                secondary: secondaryOf(item),
                ...(isSpoolLabel(contentType) && swatch !== undefined ? { swatch } : {}),
              },
          // #247: the hub looks the item up and draws the code a print of it carries; `item.url`
          // is only the public link and is null without a web address.
          item: { app: item.app, id: item.id },
        },
      });
      return { url: await toDataUrl(blob), ...readKeptAnswer(headers) };
    },
    retry: false,
    staleTime: 60_000,
    // Not while the choice is still moving (the debounce has not caught up): that request would be a wrong one.
    enabled: enabled && settled === wanted,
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
    /** A picture of an earlier choice is shown while the current one is drawn. */
    isRefreshing: query.isPlaceholderData || settled !== wanted,
  };
}

/** Print several items now, as one batch (the labels picked on a list page). */
export function usePrintMany() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ printerKey, items, layout }: { printerKey: string; items: CartItem[]; layout?: LayoutOptions }) => submitBatch(printerKey, items, layout),
    onSuccess: (accepted) => void watchBatch("item", accepted),
    onSettled: () => void client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}

/** Print one item now: a batch of one. */
export function usePrintNow() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ printerKey, item, layout }: { printerKey: string; item: CartItem; layout?: LayoutOptions }) =>
      submitBatch(printerKey, [item], layout),
    onSuccess: (accepted) => void watchBatch("item", accepted),
    onSettled: () => void client.invalidateQueries({ queryKey: ["jobs"] }),
  });
}
