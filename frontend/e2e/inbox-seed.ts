// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { randomUUID } from "node:crypto";
import type { APIRequestContext } from "@playwright/test";
import { expect, mainKey } from "./fixtures";

/** The print inbox lives on the hub: specs seed and clean it through the API with the hub's key (no CSRF token needed). */
const keyHeader = (key?: string) => ({ "X-Label-Hub-Key": key ?? mainKey() });

/** One inbox line the way `POST /api/v1/inbox/items` takes it: a layout, the data to draw and a copy count. */
export type SeedLine = {
  /** An integration app and the item's id there: the line then carries a lookup, so it can be refreshed. */
  app?: string;
  ref?: string;
  title: string;
  primaryId?: string;
  /** The text of the QR code; longer than a tape holds makes the line flagged. */
  qrPayload?: string;
  contentType?: string;
  copies?: number;
};

/** Empties the inbox: the hub clears against the revision the caller last saw, so the helper reads it first. */
export async function clearInbox(request: APIRequestContext, key?: string): Promise<void> {
  const current = await request.get("/api/v1/inbox", { headers: keyHeader(key) });
  expect(current.ok(), await current.text()).toBe(true);
  const { revision } = (await current.json()) as { revision: number };
  const response = await request.delete("/api/v1/inbox", { headers: keyHeader(key), data: { revision } });
  expect(response.ok(), await response.text()).toBe(true);
}

/** The hub takes at most this many lines in one add request. */
const PER_REQUEST = 50;

/** Replaces the inbox by `lines` and returns the stored line ids in order. `key` is the hub's key when it is not the main e2e hub (the screenshot hub has its own). */
export async function seedInbox(request: APIRequestContext, lines: SeedLine[], key?: string): Promise<string[]> {
  await clearInbox(request, key);
  const ids: string[] = [];
  for (let from = 0; from < lines.length; from += PER_REQUEST) {
    const response = await request.post("/api/v1/inbox/items", {
      headers: keyHeader(key),
      data: {
        items: lines.slice(from, from + PER_REQUEST).map((l) => ({
          ...(l.app ? { lookup: { app: l.app, identifier: l.ref ?? l.primaryId ?? "7" } } : {}),
          layout: { kind: "content_type", content_type: l.contentType ?? "qr_two_lines" },
          data: { title: l.title, primary_id: l.primaryId ?? "7", ...(l.qrPayload ? { qr_payload: l.qrPayload } : {}) },
          copies: l.copies ?? 1,
          // A key of its own: an identical keyless add within seconds is answered as a duplicate of the first and writes nothing,
          // which would swallow a second seed of the same lines after a clear.
          idempotency_key: randomUUID(),
        })),
      },
    });
    expect(response.ok(), await response.text()).toBe(true);
    const body = (await response.json()) as { results: Array<{ item_id: string | null }> };
    ids.push(...body.results.map((r) => r.item_id ?? ""));
  }
  return ids;
}

/** `count` printable lines of one label each, for specs that need an inbox of some size. */
export const numberedLines = (count: number): SeedLine[] =>
  Array.from({ length: count }, (_, i) => ({ title: `Item ${i + 1}`, primaryId: String(i + 1), qrPayload: `https://example.invalid/grocy/${i + 1}`, copies: 1 }));
