// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PREVIEW_DEBOUNCE_MS } from "../lookup/api";
import { mockApi, pngResponse } from "../test-api";
import { useInboxPreview } from "./useInboxPreview";
import { useRefreshRender } from "./refresh/api";

const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, PREVIEW_DEBOUNCE_MS + 80)));
const wrap = () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
};

afterEach(() => vi.unstubAllGlobals());

describe("useInboxPreview", () => {
  it("draws again when the tape on the same printer changes", async () => {
    const { calls } = mockApi({ "POST /api/v1/inbox/preview": () => pngResponse() });
    const view = renderHook(({ tape }) => useInboxPreview({ id: "l1", version: 1 }, "p1", undefined, tape), { wrapper: wrap(), initialProps: { tape: 12 as number | null } });
    await waitFor(() => expect(view.result.current.url).not.toBeNull());
    expect(calls).toHaveLength(1);
    view.rerender({ tape: 24 });
    await waitFor(() => expect(calls).toHaveLength(2));
  });

  it("does not draw again for the same tape", async () => {
    const { calls } = mockApi({ "POST /api/v1/inbox/preview": () => pngResponse() });
    const view = renderHook(({ tape }) => useInboxPreview({ id: "l1", version: 1 }, "p1", undefined, tape), { wrapper: wrap(), initialProps: { tape: 12 as number | null } });
    await waitFor(() => expect(view.result.current.url).not.toBeNull());
    view.rerender({ tape: 12 });
    await settle();
    expect(calls).toHaveLength(1);
  });
});

describe("useRefreshRender", () => {
  it("draws again when the tape on the same printer changes", async () => {
    const { calls } = mockApi({ "GET /api/v1/inbox/refresh/r1/items/i1/render": () => pngResponse() });
    const view = renderHook(({ tape }) => useRefreshRender("r1", "i1", "after", { printer: "p1", sheetType: null, tape }), { wrapper: wrap(), initialProps: { tape: 12 as number | null } });
    await waitFor(() => expect(view.result.current.url).not.toBeNull());
    expect(calls).toHaveLength(1);
    view.rerender({ tape: 24 });
    await waitFor(() => expect(calls).toHaveLength(2));
  });
});
