// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { inboxLine, inboxRead, mockApi, respond } from "../test-api";
import type { LookupApp } from "../lookup/cart";
import { INBOX_KEY, lineToCartItem, useInbox, useInboxMutations } from "./api";

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{children}</QueryClientProvider>
);
afterEach(() => vi.unstubAllGlobals());

const addAnswer = { results: [{ index: 0, item_id: null, outcome: "parked", duplicate: false }], revision: 2 };

describe("useInbox", () => {
  it("reads the inbox under the key [inbox]", async () => {
    mockApi({ "GET /api/v1/inbox": inboxRead([inboxLine("7")]) });
    const { result } = renderHook(() => useInbox(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(INBOX_KEY).toEqual(["inbox"]);
    expect(result.current.data?.items).toHaveLength(1);
  });
});

describe("useInboxMutations", () => {
  it("two clicks on the same item add two copies: every add carries a fresh idempotency key", async () => {
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead(), "POST /api/v1/inbox/items": addAnswer });
    const { result } = renderHook(() => useInboxMutations(), { wrapper });
    const item = { app: "grocy" as const, id: "7", name: "Milk", content_type: "qr_two_lines" as const, copies: 1 };
    await act(async () => {
      await result.current.add(item);
      await result.current.add(item);
    });
    const keys = calls.filter((c) => c.method === "POST").map((c) => (JSON.parse(c.body ?? "{}") as { items: { idempotency_key: string }[] }).items[0]?.idempotency_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[0]).not.toBe(keys[1]);
  });

  it("add posts the lookup and the tagged layout", async () => {
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead(), "POST /api/v1/inbox/items": addAnswer });
    const { result } = renderHook(() => useInboxMutations(), { wrapper });
    await act(async () => {
      await result.current.add({ app: "snipeit", id: "42", name: "Drill", content_type: "qr_two_lines", copies: 3 });
    });
    const body = JSON.parse(calls.find((c) => c.method === "POST")?.body ?? "{}") as { items: Record<string, unknown>[] };
    expect(body.items[0]).toMatchObject({
      copies: 3,
      lookup: { app: "snipeit", identifier: "42" },
      layout: { kind: "content_type", content_type: "qr_two_lines" },
    });
  });

  it("a 409 on copies refetches and rejects", async () => {
    const line = inboxLine("7");
    let reads = 0;
    const { calls } = mockApi({
      "GET /api/v1/inbox": () => (reads++, inboxRead([line])),
      [`PATCH /api/v1/inbox/items/${line.id}`]: () => respond(409, { detail: { code: "inbox_item_changed" } }),
    });
    const { result } = renderHook(() => ({ inbox: useInbox(), m: useInboxMutations() }), { wrapper });
    await waitFor(() => expect(result.current.inbox.isSuccess).toBe(true));
    await act(async () => {
      await expect(result.current.m.setCopies(line, 4)).rejects.toBeInstanceOf(ApiError);
    });
    await waitFor(() => expect(reads).toBeGreaterThanOrEqual(2));
    const patch = calls.find((c) => c.method === "PATCH");
    expect(JSON.parse(patch?.body ?? "{}")).toEqual({ copies: 4, version: 1 });
  });

  it("setLayout sends a PATCH with the tagged layout and the version", async () => {
    const line = inboxLine("7", { version: 5 });
    const { calls } = mockApi({
      "GET /api/v1/inbox": inboxRead([line]),
      [`PATCH /api/v1/inbox/items/${line.id}`]: line,
    });
    const { result } = renderHook(() => ({ inbox: useInbox(), m: useInboxMutations() }), { wrapper });
    await waitFor(() => expect(result.current.inbox.isSuccess).toBe(true));
    await act(async () => {
      await result.current.m.setLayout(line, "qr_one_line");
    });
    const patch = calls.find((c) => c.method === "PATCH");
    expect(JSON.parse(patch?.body ?? "{}")).toEqual({ layout: { kind: "content_type", content_type: "qr_one_line" }, version: 5 });
  });

  it("remove sends the line's version and clear sends the revision", async () => {
    const line = inboxLine("7", { version: 3 });
    const { calls } = mockApi({
      "GET /api/v1/inbox": inboxRead([line], { revision: 9 }),
      [`DELETE /api/v1/inbox/items/${line.id}`]: { removed: [line.id], revision: 10 },
      "DELETE /api/v1/inbox": { removed: [], revision: 11 },
    });
    const { result } = renderHook(() => ({ inbox: useInbox(), m: useInboxMutations() }), { wrapper });
    await waitFor(() => expect(result.current.inbox.isSuccess).toBe(true));
    await act(async () => {
      await result.current.m.remove(line);
      await result.current.m.clear();
    });
    expect(calls.find((c) => c.path.endsWith(`/items/${line.id}`))?.search).toBe("?version=3");
    expect(JSON.parse(calls.find((c) => c.method === "DELETE" && c.path === "/api/v1/inbox")?.body ?? "{}")).toEqual({ revision: 9 });
  });
});

describe("idempotency keys outside a secure context", () => {
  it("an add still works and carries distinct keys when crypto.randomUUID is missing", async () => {
    vi.stubGlobal("crypto", { getRandomValues: globalThis.crypto.getRandomValues.bind(globalThis.crypto) });
    const { calls } = mockApi({ "GET /api/v1/inbox": inboxRead(), "POST /api/v1/inbox/items": addAnswer });
    const { result } = renderHook(() => useInboxMutations(), { wrapper });
    const item = { app: "grocy" as const, id: "7", name: "Milk", content_type: "qr_two_lines" as const, copies: 1 };
    await act(async () => {
      await result.current.add(item);
      await result.current.add(item);
    });
    const keys = calls.filter((c) => c.method === "POST").map((c) => (JSON.parse(c.body ?? "{}") as { items: { idempotency_key: string }[] }).items[0]?.idempotency_key);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[0]).not.toBe(keys[1]);
  });
});

describe("lineToCartItem", () => {
  const isApp = (value: string): value is LookupApp => value === "grocy" || (value as string) === "kept";

  it("takes the apps the guard names, as /info lists them", () => {
    expect(lineToCartItem(inboxLine("7", { source_app: "grocy" }), isApp)?.app).toBe("grocy");
    expect(lineToCartItem(inboxLine("8", { source_app: "kept" }), isApp)?.app).toBe("kept");
  });

  it("drops a line of an app the guard does not name", () => {
    expect(lineToCartItem(inboxLine("9", { source_app: "paperless" }), isApp)).toBeNull();
  });
});
