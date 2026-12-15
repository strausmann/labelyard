// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { INFO_KEY } from "../../app/session";
import { INFO } from "../../test-utils";
import { inboxLine, inboxRead, mockApi, respond } from "../test-api";
import { BatchStatusError, TakeOutError, useCart, type CartItem } from "./cart";

const BATCH_ID = "cccccccc-0000-4000-8000-000000000001";
const PRINTER = "11111111-1111-4111-8111-111111111111";
/** A query client that already knows `/info`: which apps have item pages is data, and the cart lines need it. */
const clientWithInfo = () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(INFO_KEY, INFO);
  return client;
};
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={clientWithInfo()}>{children}</QueryClientProvider>;

const asset: CartItem = { app: "snipeit", id: "42", name: "Drill", content_type: "qr_two_lines", copies: 1 };
const addAnswer = { results: [{ index: 0, item_id: null, outcome: "parked", duplicate: false }], revision: 2 };

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

function batchRoutes(over: Record<string, unknown> = {}) {
  return {
    [`POST /api/v1/print/${PRINTER}/batch`]: { batch_id: BATCH_ID, printer_id: PRINTER, queued_at: "2026-11-04T10:00:00Z", job_ids: ["j1"] },
    [`GET /api/v1/batches/${BATCH_ID}`]: { id: BATCH_ID, printer_id: PRINTER, created_by: null, created_at: "2026-11-04T10:00:00Z", jobs: [], summary: { total: 1, queued: 1, printing: 0, done: 0, failed: 0, cancelled: 0, all_terminal: false } },
    ...over,
  };
}

describe("useCart on the print inbox", () => {
  it("shows the refreshable label lines as cart items", async () => {
    const lines = [
      inboxLine("7", { source_app: "snipeit", copies: 2, title: "Drill" }),
      inboxLine("8", { refreshable: false, item_ref: null }),
      inboxLine("9", { kind: "image", item_ref: null, layout: null, source_app: "image" }),
    ];
    mockApi({ "GET /api/v1/inbox": inboxRead(lines) });
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    expect(result.current.items[0]).toEqual({ app: "snipeit", id: "7", name: "Drill", content_type: "qr_two_lines", copies: 2 });
  });

  it("useCart().add posts to the server and no longer writes lph.cart", async () => {
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead(), "POST /api/v1/inbox/items": addAnswer });
    const { result } = renderHook(() => useCart(), { wrapper });
    await act(async () => result.current.add(asset));
    expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")).toBe(true);
    expect(localStorage.getItem("lph.cart")).toBeNull();
  });

  it("two clicks on the same item add two copies", async () => {
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead(), "POST /api/v1/inbox/items": addAnswer });
    const { result } = renderHook(() => useCart(), { wrapper });
    await act(async () => {
      await result.current.add(asset);
      await result.current.add(asset);
    });
    const keys = calls.filter((c) => c.method === "POST").map((c) => (JSON.parse(c.body ?? "{}") as { items: { idempotency_key: string }[] }).items[0]?.idempotency_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).not.toBe(keys[1]);
  });

  it("setContentType sends a PATCH with the layout and the version", async () => {
    const line = inboxLine("42", { source_app: "snipeit", version: 4 });
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead([line]), [`PATCH /api/v1/inbox/items/${line.id}`]: line });
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => result.current.setContentType(asset, "qr_one_line"));
    const patch = calls.find((c) => c.method === "PATCH");
    expect(JSON.parse(patch?.body ?? "{}")).toEqual({ layout: { kind: "content_type", content_type: "qr_one_line" }, version: 4 });
  });

  it("setCopies clamps and sends the version; remove deletes the line at its version", async () => {
    const line = inboxLine("42", { source_app: "snipeit", version: 2 });
    const { calls } = mockApi({
      "GET /api/v1/inbox": inboxRead([line]),
      [`PATCH /api/v1/inbox/items/${line.id}`]: line,
      [`DELETE /api/v1/inbox/items/${line.id}`]: { removed: [line.id], revision: 3 },
    });
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => {
      await result.current.setCopies(asset, 99);
      await result.current.remove(asset);
    });
    expect(JSON.parse(calls.find((c) => c.method === "PATCH")?.body ?? "{}")).toEqual({ copies: 10, version: 2 });
    expect(calls.find((c) => c.method === "DELETE")?.search).toBe("?version=2");
  });

  it("print sends one batch with every item and takes the lines out on success", async () => {
    const line = inboxLine("42", { source_app: "snipeit", version: 2 });
    const { calls } = mockApi(
      batchRoutes({
        "GET /api/v1/inbox": inboxRead([line]),
        "POST /api/v1/inbox/remove": { removed: [line.id], revision: 3 },
      }),
    );
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => {
      await result.current.print(PRINTER);
    });
    const batch = JSON.parse(calls.find((c) => c.path.endsWith("/batch"))?.body ?? "{}") as { items: unknown[] };
    expect(batch.items).toHaveLength(1);
    expect(JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/remove")?.body ?? "{}")).toEqual({ items: [{ id: line.id, version: 2 }] });
  });

  it("print sends the inbox as it is now, also from a print function taken before a line arrived", async () => {
    const first = inboxLine("42", { source_app: "snipeit", version: 2 });
    const second = inboxLine("43", { source_app: "grocy", version: 1 });
    let current = [first];
    const { calls } = mockApi(
      batchRoutes({
        "GET /api/v1/inbox": () => inboxRead(current),
        "POST /api/v1/inbox/remove": { removed: [first.id, second.id], revision: 4 },
      }),
    );
    const client = clientWithInfo();
    const withClient = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    const { result } = renderHook(() => useCart(), { wrapper: withClient });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    const earlier = result.current.print;
    // Another device adds a line; this page reads it, but the print function in hand is from before.
    current = [first, second];
    await act(async () => client.invalidateQueries({ queryKey: ["inbox"] }));
    await waitFor(() => expect(result.current.items).toHaveLength(2));
    await act(async () => {
      await earlier(PRINTER);
    });
    const batch = JSON.parse(calls.find((c) => c.path.endsWith("/batch"))?.body ?? "{}") as { items: unknown[] };
    expect(batch.items).toHaveLength(2);
    expect((JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/remove")?.body ?? "{}") as { items: unknown[] }).items).toHaveLength(2);
  });

  it("keeps the lines when the batch is rejected", async () => {
    const line = inboxLine("42", { source_app: "snipeit" });
    const { calls } = mockApi(
      batchRoutes({ "GET /api/v1/inbox": inboxRead([line]), [`POST /api/v1/print/${PRINTER}/batch`]: () => respond(503, { detail: "down" }) }),
    );
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => {
      await expect(result.current.print(PRINTER)).rejects.toBeInstanceOf(ApiError);
    });
    expect(calls.some((c) => c.path === "/api/v1/inbox/remove")).toBe(false);
  });

  it("clear removes only the lines this page lists, never the whole inbox", async () => {
    const shown = inboxLine("42", { source_app: "snipeit", version: 2 });
    const hidden = inboxLine("9", { item_ref: null, refreshable: false, source_app: "manual" });
    const { calls } = mockApi({
      "GET /api/v1/inbox": inboxRead([shown, hidden]),
      "POST /api/v1/inbox/remove": { removed: [shown.id], revision: 3 },
    });
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => result.current.clear());
    expect(JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/remove")?.body ?? "{}")).toEqual({ items: [{ id: shown.id, version: 2 }] });
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  });

  it("a failed take-out after an accepted print is reported with the batch, not swallowed", async () => {
    const line = inboxLine("42", { source_app: "snipeit" });
    mockApi(batchRoutes({ "GET /api/v1/inbox": inboxRead([line]), "POST /api/v1/inbox/remove": () => respond(500, { detail: "boom" }) }));
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => {
      const failure = await result.current.print(PRINTER).then(() => null, (e: unknown) => e);
      expect(failure).toBeInstanceOf(TakeOutError);
      expect((failure as TakeOutError).batch?.id).toBe(BATCH_ID);
    });
  });

  it("printing an empty cart sends nothing", async () => {
    const { calls } = mockApi(batchRoutes({ "GET /api/v1/inbox": inboxRead() }));
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/inbox")).toBe(true));
    await act(async () => {
      await expect(result.current.print(PRINTER)).rejects.toThrow("empty");
    });
    expect(calls.some((c) => c.path.endsWith("/batch"))).toBe(false);
  });

  it("still takes the lines out when only the batch status cannot be read", async () => {
    const line = inboxLine("42", { source_app: "snipeit" });
    const { calls } = mockApi(
      batchRoutes({
        "GET /api/v1/inbox": inboxRead([line]),
        "POST /api/v1/inbox/remove": { removed: [line.id], revision: 3 },
        [`GET /api/v1/batches/${BATCH_ID}`]: () => respond(500, { detail: "boom" }),
      }),
    );
    const { result } = renderHook(() => useCart(), { wrapper });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    await act(async () => {
      await expect(result.current.print(PRINTER)).rejects.toBeInstanceOf(BatchStatusError);
    });
    expect(calls.some((c) => c.path === "/api/v1/inbox/remove")).toBe(true);
  });
});
