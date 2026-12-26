// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { apiFetch } from "../../api/client";
import type { components } from "../../api/schema.gen";
import { watchBatch } from "../jobs/printWatch";
import type { LayoutOptions } from "../layout/ql";
import { useCartLines, useInboxMutations } from "../inbox/api";
import { migrateOnFirstLoad } from "../inbox/migrate";
import { isSpoolLabel } from "./apps";
import type { KeptStyleLayout } from "./keptStyle";

export type BatchRead = components["schemas"]["BatchRead"];
export type BatchResponse = components["schemas"]["BatchResponse"];
export type ContentType = components["schemas"]["ContentType"];
export type LookupApp = components["schemas"]["LookupResult"]["app"];

export interface CartItem {
  app: LookupApp;
  id: string;
  name: string;
  content_type: ContentType;
  copies: number;
  /** The style and direction a person chose for a Kept item (the print dialog); sent with a lookup print, stored with an added line. */
  layout?: KeptStyleLayout;
}

/**
 * An item to put into the print inbox. Without `content_type` and `copies` the hub applies the integration's own
 * default for the item (Kept: the format and copies of its kind); the client sends them only when a person chose.
 */
export type AddItem = Omit<CartItem, "content_type" | "copies" | "layout"> & {
  content_type?: ContentType;
  copies?: number;
  layout?: KeptStyleLayout;
  /**
   * The key of one press of an add button. A page that retries the same press passes the same key again, so the hub
   * stores the line once even when the first request got through but its answer did not arrive. Left out, each call is its own press.
   */
  idempotency_key?: string;
};

/** Which entry of the cart: the same id can exist in two apps (Snipe-IT asset 7, Spoolman spool 7). */
export type CartKey = Pick<CartItem, "app" | "id">;

export const MAX_COPIES = 10;

/** A line as a print took it: the key and the copies that were sent (labels, for a sheet print as well). */
export type SubmittedLine = CartKey & Pick<CartItem, "copies">;

export const clampCopies = (n: number) => Math.min(MAX_COPIES, Math.max(1, Math.round(Number.isFinite(n) ? n : 1)));

/** The body item the batch endpoint takes: the server looks the item up again when it prints. */
export const toBatchItem = (item: CartItem, layout?: LayoutOptions) => ({
  content_type: item.content_type,
  // The spool label ignores every direction; it is sent without one, so a mixed batch never conflicts (#346). A Kept
  // label takes its own direction from the style it was given, so no batch-wide one goes with it either.
  options: { copies: item.copies, ...(isSpoolLabel(item.content_type) || item.layout ? {} : layout) },
  lookup: { app: item.app, identifier: item.id },
  ...(item.layout ? { kept_layout: item.layout } : {}),
});

/** The chosen QL layout goes on every item: a batch prints in one direction. */
export function submitBatch(printerKey: string, list: CartItem[], layout?: LayoutOptions): Promise<BatchResponse> {
  return apiFetch<BatchResponse>(`/api/v1/print/${encodeURIComponent(printerKey)}/batch`, {
    method: "POST",
    json: { items: list.map((item) => toBatchItem(item, layout)) },
  });
}

/**
 * The batch was accepted (the labels are queued), but the lines could not be taken out of the print inbox afterwards.
 * They stay there and would print again: the page says so instead of hiding it.
 */
export class TakeOutError extends Error {
  /** The accepted batch, or null when its status could not be read either. */
  readonly batch: BatchRead | null;
  constructor(batch: BatchRead | null, cause: unknown) {
    super("The batch was sent, but its lines could not be taken out of the print inbox.", { cause });
    this.name = "TakeOutError";
    this.batch = batch;
  }
}

/** The labels are queued but their status could not be read: the cart is already empty. */
export class BatchStatusError extends Error {
  readonly batchId: string;
  constructor(batchId: string, cause: unknown) {
    super("The batch was sent, but its status could not be read.", { cause });
    this.name = "BatchStatusError";
    this.batchId = batchId;
  }
}

export interface Cart {
  items: CartItem[];
  /** Puts one more of the item into the print inbox (a fresh idempotency key per call, unless the call brings its press's key). */
  add(item: AddItem): Promise<void>;
  /** Up to 50 lines in one request, all or none. */
  addMany(items: readonly AddItem[]): Promise<void>;
  remove(key: CartKey): Promise<void>;
  /** Takes out the lines a print took; lines added meanwhile stay. */
  removeItems(list: readonly SubmittedLine[]): Promise<void>;
  setCopies(key: CartKey, copies: number): Promise<void>;
  /** What one line prints (#383): its layout, as the item view picks it. */
  setContentType(key: CartKey, contentType: ContentType): Promise<void>;
  clear(): Promise<void>;
  /** Sends every item as ONE batch to the printer. The lines leave the inbox only once the server accepted it. */
  print(printerKey: string, layout?: LayoutOptions): Promise<BatchRead>;
}

/**
 * The print inbox as the old cart: the lines that came from an integration, in the cart's shape, so the pages that
 * only add, count or print keep their calls. The state lives on the server (`useInbox`); nothing is kept in the browser.
 */
export function useCart(): Cart {
  const lines = useCartLines();
  const mutations = useInboxMutations();
  const client = useQueryClient();
  const items = lines.map((l) => l.item);
  // `print` reads the inbox as it is when it runs, not as it was when this render made the function: a line another
  // device added in between is then printed and taken out with the rest, and a line it removed is not printed.
  const latest = useRef(items);
  useEffect(() => {
    latest.current = items;
  });
  // The first page that uses the cart moves a browser's old local cart into the inbox (once per page load).
  useEffect(() => {
    migrateOnFirstLoad(client);
  }, [client]);

  const removeItems = (list: readonly SubmittedLine[]) => mutations.takeOut(list);
  const print = async (printerKey: string, layout?: LayoutOptions): Promise<BatchRead> => {
    const items = latest.current;
    if (items.length === 0) throw new Error("The print inbox is empty.");
    const accepted = await submitBatch(printerKey, items, layout);
    // Only now: a rejected batch leaves the inbox as it was. Lines added meanwhile stay.
    let takeOutError: unknown = null;
    try {
      await removeItems(items);
    } catch (error) {
      takeOutError = error;
    }
    watchBatch("cart", accepted);
    void client.invalidateQueries({ queryKey: ["jobs"] });
    let batch: BatchRead | null = null;
    let statusError: unknown = null;
    try {
      batch = await apiFetch<BatchRead>(`/api/v1/batches/${encodeURIComponent(accepted.batch_id)}`);
    } catch (error) {
      statusError = error;
    }
    if (takeOutError !== null) throw new TakeOutError(batch, takeOutError);
    if (batch === null) throw new BatchStatusError(accepted.batch_id, statusError);
    return batch;
  };
  return {
    items,
    add: mutations.add,
    addMany: mutations.addMany,
    remove: (key) => mutations.remove(key),
    removeItems,
    setCopies: (key, copies) => mutations.setCopies(key, copies),
    setContentType: (key, type) => mutations.setLayout(key, type),
    // Only the lines this page lists: manual, image and parked lines are not shown here yet, so they are not its to remove.
    clear: () => mutations.removeMany(items.map(({ app, id }) => ({ app, id }))),
    print,
  };
}
