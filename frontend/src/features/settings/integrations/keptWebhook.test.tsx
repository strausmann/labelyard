// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../../test-api";
import { INTEGRATION_TABS, firstTab } from "./tabs";
import { useKeptWebhook, useSetKeptWebhookSecret } from "./keptWebhook";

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
    const { result, unmount } = renderHook(() => useSetKeptWebhookSecret(), { wrapper: wrapper(client) });
    await act(async () => {
      await result.current.mutateAsync(secret);
    });
    expect(calls.find((c) => c.method === "PUT")?.body).toBe(JSON.stringify({ secret }));
    // While the hook is mounted its observer holds the mutation; with gcTime 0 it is gone once the observer lets go.
    unmount();
    await waitFor(() => expect(client.getMutationCache().getAll()).toHaveLength(0));
    expect(JSON.stringify(client.getQueryCache().getAll().map((q) => q.state))).not.toContain(secret);
    expect(calls.every((c) => !c.path.includes(secret) && !c.search.includes(secret))).toBe(true);
  });

  it("kept lists the tabs connection and webhook and opens on connection", () => {
    expect(INTEGRATION_TABS.kept.map((tab) => tab.id)).toEqual(["connection", "webhook"]);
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
    const { router } = await renderApp({ path: "/settings/integrations/kept/webhook" });
    await screen.findAllByText("Label webhook");
    expect(router.state.location.pathname).toBe("/settings/integrations/kept/webhook");
  });
});
