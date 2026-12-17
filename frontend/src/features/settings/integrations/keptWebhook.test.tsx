// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../../test-api";
import { INTEGRATION_TABS, firstTab } from "./tabs";
import { pollInterval, useKeptWebhook, useSetKeptWebhookSecret, type KeptWebhook } from "./keptWebhook";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const STATUS = {
  enabled: true,
  url: "https://hub.example.invalid/api/v1/webhook/kept/label",
  secret_set: true,
  secret_state: "ok",
  fingerprint: "ab12cd34",
  previous_valid_until: null,
  last_call: { received_at: "2026-12-15T10:00:00Z", outcome: "ok", reason: null },
};

const wrapper = (client: QueryClient) =>
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };

describe("the Kept webhook client (1.9.0 P5a, #489)", () => {
  it("useKeptWebhook maps the answer", async () => {
    mockApi({ "GET /api/v1/integrations/kept/label-webhook": STATUS });
    const client = new QueryClient();
    const { result } = renderHook(() => useKeptWebhook(), { wrapper: wrapper(client) });
    await waitFor(() => expect(result.current.data).toEqual(STATUS));
    expect(result.current.data?.fingerprint).toBe("ab12cd34");
  });

  it("the secret mutation does not keep the secret in the query cache", async () => {
    const secret = "f".repeat(63) + "0";
    const { calls } = mockApi({
      "PUT /api/v1/integrations/kept/label-webhook/secret": { fingerprint: "ab12cd34", previous_valid_until: null },
      "GET /api/v1/integrations/kept/label-webhook": STATUS,
    });
    const client = new QueryClient();
    const { result } = renderHook(() => useSetKeptWebhookSecret(), { wrapper: wrapper(client) });
    let answer: unknown;
    await act(async () => {
      answer = await result.current.save(secret);
    });
    expect(calls.find((c) => c.method === "PUT")?.body).toBe(JSON.stringify({ secret }));
    // The page still has what it needs, and the hook is still mounted ...
    expect(answer).toEqual({ fingerprint: "ab12cd34", previous_valid_until: null });
    expect(result.current.result?.fingerprint).toBe("ab12cd34");
    // ... but no copy of the secret is left in the mutation cache or the query cache.
    await waitFor(() => expect(client.getMutationCache().getAll()).toHaveLength(0));
    expect(JSON.stringify(result.current)).not.toContain(secret);
    expect(JSON.stringify(client.getQueryCache().getAll().map((q) => q.state))).not.toContain(secret);
    expect(calls.every((c) => !c.path.includes(secret) && !c.search.includes(secret))).toBe(true);
    // The dialog forgets the answer on close: clear() takes it back to nothing.
    act(() => result.current.clear());
    expect(result.current.result).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it("a failed secret save does not keep the secret either, and still reports the error", async () => {
    const secret = "a".repeat(64);
    mockApi({
      "PUT /api/v1/integrations/kept/label-webhook/secret": () =>
        new Response(JSON.stringify({ detail: { error_code: "secret_invalid", error_message: "no" } }), { status: 422, headers: { "Content-Type": "application/json" } }),
    });
    const client = new QueryClient();
    const { result } = renderHook(() => useSetKeptWebhookSecret(), { wrapper: wrapper(client) });
    await act(async () => {
      await expect(result.current.save(secret)).rejects.toBeInstanceOf(Error);
    });
    expect(result.current.error).toBeInstanceOf(Error);
    expect(result.current.result).toBeNull();
    await waitFor(() => expect(client.getMutationCache().getAll()).toHaveLength(0));
    expect(JSON.stringify(result.current.error?.message)).not.toContain(secret);
    act(() => result.current.clear());
    expect(result.current.error).toBeNull();
    expect(result.current.result).toBeNull();
  });

  it("the state is re-read every minute only while a previous secret still works", () => {
    const now = Date.UTC(2026, 11, 15, 15, 0, 0);
    const at = (offsetS: number | null): KeptWebhook => ({ ...STATUS, secret_state: "ok", previous_valid_until: offsetS === null ? null : now / 1000 + offsetS });
    expect(pollInterval(at(600), now)).toBe(60_000);
    expect(pollInterval(at(-5), now)).toBe(false);
    expect(pollInterval(at(0), now)).toBe(false);
    expect(pollInterval(at(null), now)).toBe(false);
    expect(pollInterval(undefined, now)).toBe(false);
  });

  it("kept lists the tabs connection, labels and webhook and opens on connection", () => {
    expect(INTEGRATION_TABS.kept.map((tab) => tab.id)).toEqual(["connection", "labels", "webhook"]);
    expect(firstTab("kept")).toBe("connection");
  });

  it("an unknown tab of kept redirects to connection", async () => {
    mockApi({ "GET /api/v1/settings": settingsList({}), "GET /api/v1/admin/api-keys": [KEY_ADMIN] });
    const { router } = await renderApp({ path: "/settings/integrations/kept/nonsense" });
    await screen.findByRole("group", { name: "Kept" });
    expect(router.state.location.pathname).toBe("/settings/integrations/kept/connection");
  });

  it("/settings/integrations/kept/webhook resolves", async () => {
    mockApi({ "GET /api/v1/settings": settingsList({}), "GET /api/v1/admin/api-keys": [KEY_ADMIN] });
    const { router, container } = await renderApp({ path: "/settings/integrations/kept/webhook" });
    // The tab link also reads "Label webhook"; the tab carries its own test id.
    await waitFor(() => expect(container.querySelector('[data-testid="kept-webhook-tab"]')).not.toBeNull());
    expect(router.state.location.pathname).toBe("/settings/integrations/kept/webhook");
  });
});
