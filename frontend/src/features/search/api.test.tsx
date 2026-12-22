// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO_KEY } from "../../app/session";
import { INFO } from "../../test-utils";
import { mockApi } from "../test-api";
import { SEARCH_DEBOUNCE_MS, SEARCH_MIN_CHARS, useIntegrationSearch, useSearchAll } from "./api";

const page = (name: string) => ({ app: "spoolman", items: [{ id: "1", name, image: false }], page: 1, page_size: 25, total: 1, truncated: false });
const group = (app: string, status: string) => ({ app, display_name: app, hits: [], more: false, status, total: 0 });

/** One client per test: a wrapper that built it per render would drop the cache on every rerender. */
let client: QueryClient;
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(INFO_KEY, INFO);
});
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** The answer reaches the hook a few timer ticks after the request left (the query client batches its notifications). */
const answered = () => settle(500);
const settle = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("useIntegrationSearch (1.9.0 P4)", () => {
  it("useIntegrationSearch waits 300 ms and ignores one character", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/spoolman": () => page("PLA") });
    const { result, rerender } = renderHook(({ q }) => useIntegrationSearch("spoolman", q), { wrapper, initialProps: { q: "p" } });
    await settle(SEARCH_DEBOUNCE_MS * 3);
    expect(calls).toHaveLength(0); // one character: never asked

    rerender({ q: "pl" });
    await settle(SEARCH_DEBOUNCE_MS - 50);
    expect(calls).toHaveLength(0); // still inside the debounce window
    await settle(100);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.search).toContain("q=pl");
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("PLA");
  });

  it("useIntegrationSearch drops a stale answer when the query changed", async () => {
    let release: (v: unknown) => void = () => {};
    mockApi({
      "GET /api/v1/lookup/spoolman": (_init: RequestInit, url: URL) =>
        url.searchParams.get("q") === "old" ? new Promise((resolve) => (release = resolve)) : page("new answer"),
    });
    const { result, rerender } = renderHook(({ q }) => useIntegrationSearch("spoolman", q), { wrapper, initialProps: { q: "old" } });
    await settle(SEARCH_DEBOUNCE_MS + 10); // "old" is in flight and stays there
    rerender({ q: "new" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("new answer");

    release(page("old answer")); // the slow answer arrives last
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("new answer");
  });

  it("useIntegrationSearch does not ask an integration that cannot list its items", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/snipeit": () => page("x") });
    renderHook(() => useIntegrationSearch("snipeit", "drill"), { wrapper }); // INFO: snipeit is not searchable
    await settle(SEARCH_DEBOUNCE_MS * 2);
    expect(calls).toHaveLength(0);
  });

  it("the minimum is two characters", () => {
    expect(SEARCH_MIN_CHARS).toBe(2);
  });
});

describe("useSearchAll (1.9.0 P4)", () => {
  it("useSearchAll maps a failed group to its status", async () => {
    mockApi({
      "GET /api/v1/lookup/search": () => ({ exact: [], groups: [group("spoolman", "ok"), group("kept", "timeout"), group("grocy", "unreachable")], query_is_exact_id: false }),
    });
    const { result } = renderHook(() => useSearchAll("pla"), { wrapper });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.isError).toBe(false); // a slow integration is a status, not an error of the request
    expect(result.current.groupStatus("kept")).toBe("timeout");
    expect(result.current.groupStatus("grocy")).toBe("unreachable");
    expect(result.current.groupStatus("spoolman")).toBe("ok");
    expect(result.current.groupStatus("snipeit")).toBeUndefined();
  });

  it("useSearchAll ignores one character and sends q and no echo of it in the key", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/search": () => ({ exact: [], groups: [], query_is_exact_id: false }) });
    const { rerender } = renderHook(({ q }) => useSearchAll(q), { wrapper, initialProps: { q: "a" } });
    await settle(SEARCH_DEBOUNCE_MS * 2);
    expect(calls).toHaveLength(0);
    rerender({ q: "ab" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.search).toContain("q=ab");
  });
});
