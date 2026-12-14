// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LayoutOptions } from "../layout/ql";
import { PREVIEW_DEBOUNCE_MS } from "../lookup/api";
import { useSaveSettings } from "../settings/api";
import { apiErrorBody, mockApi, respond, settingsList } from "../test-api";
import { useInboxCheck } from "./useInboxCheck";

const ids = (n: number, from = 1) => Array.from({ length: n }, (_, i) => ({ id: `id-${from + i}`, version: 1 }));
type Body = { printer_key: string; items: { id: string; version: number }[] };
/** The check route as the server answers it: every line fine, in request order. */
const checkRoute = (extra: Record<string, unknown> = {}) => ({
  "POST /api/v1/inbox/check": (init: RequestInit) => ({ results: (JSON.parse(String(init.body)) as Body).items.map((i) => ({ item_id: i.id, ok: true })) }),
  ...extra,
});
const sent = (calls: { path: string; body?: string }[]) => calls.filter((c) => c.path === "/api/v1/inbox/check").map((c) => (JSON.parse(c.body!) as Body).items.map((i) => i.id));
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, PREVIEW_DEBOUNCE_MS + 80)));

function setup(initial: { id: string; version: number }[], printer: string | null = "p1", layout?: LayoutOptions, tape?: number) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const view = renderHook(({ lines, key, options, tapeMm }) => useInboxCheck(lines, key, options, tapeMm), {
    wrapper,
    initialProps: { lines: initial, key: printer, options: layout, tapeMm: tape },
  });
  return { client, wrapper, view };
}

afterEach(() => vi.unstubAllGlobals());

describe("useInboxCheck", () => {
  it("asks the server about the lines for the printer and answers one verdict per line id", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(3));
    await waitFor(() => expect(view.result.current.flags.size).toBe(3));
    expect([...view.result.current.flags.keys()]).toEqual(["id-1", "id-2", "id-3"]);
    expect(JSON.parse(calls[0]!.body!)).toMatchObject({ printer_key: "p1", items: [{ id: "id-1", version: 1 }, { id: "id-2", version: 1 }, { id: "id-3", version: 1 }] });
  });

  it("makes no request without a printer or without lines", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(2), null);
    await settle();
    expect(calls).toEqual([]);
    expect(view.result.current).toMatchObject({ isPending: false, isError: false });
    setup([]);
    await settle();
    expect(calls).toEqual([]);
  });

  it("sends 120 lines as chunks of 50 one after the other", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(120));
    await waitFor(() => expect(view.result.current.flags.size).toBe(120));
    expect(sent(calls).map((c) => c.length)).toEqual([50, 50, 20]);
  });

  it("a changed line (its version moved) is checked again, an unchanged set is not", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(2));
    await waitFor(() => expect(view.result.current.flags.size).toBe(2));
    view.rerender({ lines: ids(2), key: "p1", options: undefined, tapeMm: undefined });
    await settle();
    expect(sent(calls)).toHaveLength(1);
    view.rerender({ lines: [{ id: "id-1", version: 2 }, { id: "id-2", version: 1 }], key: "p1", options: undefined, tapeMm: undefined });
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
  });

  it("a failed check, a refused one included, answers isError and no flags, and is not tried again by itself", async () => {
    const { calls } = mockApi({ "POST /api/v1/inbox/check": respond(429, apiErrorBody("rate_limit_exceeded", "Slow down.")) });
    const { view } = setup(ids(2));
    await waitFor(() => expect(view.result.current.isError).toBe(true));
    expect(view.result.current.flags.size).toBe(0);
    await settle();
    expect(sent(calls)).toHaveLength(1);
  });

  it("sends the chosen direction and preset and asks again when the choice changes", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(1), "p1", { orientation: "across", layout_preset: "compact" });
    await waitFor(() => expect(view.result.current.flags.size).toBe(1));
    expect(JSON.parse(calls[0]!.body!)).toMatchObject({ orientation: "across", layout_preset: "compact" });
    view.rerender({ lines: ids(1), key: "p1", options: { orientation: "across", layout_preset: "standard" }, tapeMm: undefined });
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(JSON.parse(calls[1]!.body!)).toMatchObject({ layout_preset: "standard" });
  });

  // A verdict is "fits this tape": the same printer with another width loaded is another question.
  it("the same printer with another tape loaded asks again, the same tape does not", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(1), "p1", undefined, 12);
    await waitFor(() => expect(view.result.current.flags.size).toBe(1));
    view.rerender({ lines: ids(1), key: "p1", options: undefined, tapeMm: 12 });
    await settle();
    expect(sent(calls)).toHaveLength(1);
    view.rerender({ lines: ids(1), key: "p1", options: undefined, tapeMm: 24 });
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
  });

  it("another printer asks again", async () => {
    const { calls } = mockApi(checkRoute());
    const { view } = setup(ids(1));
    await waitFor(() => expect(view.result.current.flags.size).toBe(1));
    view.rerender({ lines: ids(1), key: "p2", options: undefined, tapeMm: undefined });
    await waitFor(() => expect(calls.map((c) => (JSON.parse(c.body!) as Body).printer_key)).toEqual(["p1", "p2"]));
  });

  // #247: the code a print carries follows the public web address, so a verdict under the old one says nothing now.
  it("saving the public web address checks the lines again", async () => {
    const { calls } = mockApi(checkRoute({ "PUT /api/v1/settings": () => settingsList() }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    const view = renderHook(() => ({ check: useInboxCheck(ids(2), "p1"), save: useSaveSettings() }), { wrapper });
    await waitFor(() => expect(view.result.current.check.flags.size).toBe(2));
    await act(async () => {
      view.result.current.save.mutate({ "integrations.snipeit.web_url": "https://assets.example.invalid" });
    });
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
  });

  it("chunks of lines that are gone are not sent after the inputs changed", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    let first = true;
    const { calls } = mockApi({
      "POST /api/v1/inbox/check": async (init: RequestInit) => {
        if (first) {
          first = false;
          await gate;
        }
        return { results: (JSON.parse(String(init.body)) as Body).items.map((i) => ({ item_id: i.id, ok: true })) };
      },
    });
    const { view } = setup(ids(120));
    await waitFor(() => expect(sent(calls)).toHaveLength(1));
    view.rerender({ lines: ids(50), key: "p1", options: undefined, tapeMm: undefined });
    await settle();
    release();
    await settle();
    expect(sent(calls).flat().map((id) => Number(id.slice(3))).filter((n) => n > 50)).toEqual([]);
  });
});
