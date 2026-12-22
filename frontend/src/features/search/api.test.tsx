// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO_KEY } from "../../app/session";
import { INFO } from "../../test-utils";
import { mockApi } from "../test-api";
import { groupStatusOf, SEARCH_DEBOUNCE_MS, SEARCH_MAX_CHARS, SEARCH_MIN_CHARS, useIntegrationSearch, useSearchAll } from "./api";
import { INFO as BASE_INFO } from "../../test-utils";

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
    client.setQueryData(INFO_KEY, { ...BASE_INFO, integrations: BASE_INFO.integrations.map((i) => (i.name === "snipeit" ? { ...i, searchable: false, search: false } : i)) });
    renderHook(() => useIntegrationSearch("snipeit", "drill"), { wrapper });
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
    expect(groupStatusOf(result.current.data, "kept")).toBe("timeout");
    expect(groupStatusOf(result.current.data, "grocy")).toBe("unreachable");
    expect(groupStatusOf(result.current.data, "spoolman")).toBe("ok");
    expect(groupStatusOf(result.current.data, "snipeit")).toBeUndefined();
    expect(groupStatusOf(undefined, "kept")).toBeUndefined();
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

describe("round 1 (1.9.0 P4)", () => {
  it("a superseded search request is aborted when the text changes", async () => {
    const signals: AbortSignal[] = [];
    mockApi({
      "GET /api/v1/lookup/spoolman": (init: RequestInit) => {
        signals.push(init.signal as AbortSignal);
        return new Promise(() => {}); // never answers: only the abort can end it
      },
    });
    const { rerender } = renderHook(({ q }) => useIntegrationSearch("spoolman", q), { wrapper, initialProps: { q: "pl" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(signals).toHaveLength(1);
    expect(signals[0]?.aborted).toBe(false);
    rerender({ q: "pla" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);
  });

  it("the minimum and the cut count characters, not UTF-16 units", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/search": () => ({ exact: [], groups: [], query_is_exact_id: false }) });
    const { rerender } = renderHook(({ q }) => useSearchAll(q), { wrapper, initialProps: { q: "\u{1F600}" } });
    await settle(SEARCH_DEBOUNCE_MS * 2);
    expect(calls).toHaveLength(0); // one emoji is one character
    rerender({ q: "\u{1F600}\u{1F600}" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(calls).toHaveLength(1);

    rerender({ q: "\u{1F600}".repeat(SEARCH_MAX_CHARS + 5) });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    const sent = new URLSearchParams(calls[1]?.search).get("q") ?? "";
    expect([...sent]).toHaveLength(SEARCH_MAX_CHARS);
    expect(sent).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/); // no cut surrogate pair
  });

  it("the results stay while the next text loads", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": (_i: RequestInit, url: URL) => (url.searchParams.get("q") === "pl" ? page("first") : new Promise(() => {})) });
    const { result, rerender } = renderHook(({ q }) => useIntegrationSearch("spoolman", q), { wrapper, initialProps: { q: "pl" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("first");
    rerender({ q: "pla" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data?.items[0]?.name).toBe("first"); // not blank while "pla" is on its way
    expect(result.current.isPlaceholderData).toBe(true);
  });

  it("useSearchAll keeps the results between keystrokes too", async () => {
    mockApi({ "GET /api/v1/lookup/search": (_i: RequestInit, url: URL) => (url.searchParams.get("q") === "pl" ? { exact: [], groups: [group("kept", "ok")], query_is_exact_id: false } : new Promise(() => {})) });
    const { result, rerender } = renderHook(({ q }) => useSearchAll(q), { wrapper, initialProps: { q: "pl" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    rerender({ q: "pla" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data?.groups).toHaveLength(1);
  });

  it("useSearchAll does not re-render for fields the caller never reads", async () => {
    mockApi({ "GET /api/v1/lookup/search": () => ({ exact: [], groups: [group("kept", "ok")], query_is_exact_id: false }) });
    let renders = 0;
    renderHook(() => {
      renders += 1;
      return useSearchAll("pla").data; // reads data only
    }, { wrapper });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    const before = renders;
    await act(async () => void (await client.invalidateQueries({ queryKey: ["lookup-search-all"] }))); // a refetch flips the fetch status, the data stays equal
    await answered();
    expect(renders).toBe(before);
  });
});

describe("round 2: old results are kept only for the same app and a valid text (1.9.0 P4)", () => {
  it("clearing the text or going below two characters drops the old results", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": () => page("first") });
    const { result, rerender } = renderHook(({ q }) => useIntegrationSearch("spoolman", q), { wrapper, initialProps: { q: "pl" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("first");
    rerender({ q: "p" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data).toBeUndefined(); // one character: no list of an older text
    rerender({ q: "pl" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    rerender({ q: "" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data).toBeUndefined();
  });

  it("switching the app never shows the previous app's items", async () => {
    mockApi({
      "GET /api/v1/lookup/spoolman": () => page("a spool"),
      "GET /api/v1/lookup/grocy": () => new Promise(() => {}), // still on its way
    });
    const { result, rerender } = renderHook(({ app }) => useIntegrationSearch(app, "pl"), { wrapper, initialProps: { app: "spoolman" as "spoolman" | "grocy" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.data?.items[0]?.name).toBe("a spool");
    rerender({ app: "grocy" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data).toBeUndefined();
  });

  it("useSearchAll drops the old groups when the text becomes invalid", async () => {
    mockApi({ "GET /api/v1/lookup/search": () => ({ exact: [], groups: [group("kept", "ok")], query_is_exact_id: false }) });
    const { result, rerender } = renderHook(({ q }) => useSearchAll(q), { wrapper, initialProps: { q: "pl" } });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    await answered();
    expect(result.current.data?.groups).toHaveLength(1);
    rerender({ q: "p" });
    await settle(SEARCH_DEBOUNCE_MS + 10);
    expect(result.current.data).toBeUndefined();
  });
});
