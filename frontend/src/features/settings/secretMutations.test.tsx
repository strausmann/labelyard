// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi, respond, settingsList } from "../test-api";
import { useCreateConnection, usePatchConnection, useProbeConnection, useSaveSettings, useTestIntegration } from "./api";

afterEach(() => vi.unstubAllGlobals());

/** An invented secret, built when the test runs: nothing in the repository looks like a credential. */
const TOKEN = ["tok", crypto.randomUUID()].join("-");
const ADDRESS = "https://paperless.example.invalid";

/** What a page reads of a request it made. */
interface Hook<V> {
  mutate: (variables: V) => void;
  reset: () => void;
  isPending: boolean;
  isSuccess: boolean;
  isError: boolean;
  data: unknown;
  error: unknown;
}

function request<V>(name: string, path: string, answer: () => unknown, useIt: () => Hook<V>, variables: V) {
  return { name, path, answer, useIt: useIt as () => Hook<unknown>, variables: variables as unknown };
}

/**
 * Every request of the settings that carries a secret goes through one hook shape (`useSecretMutation`): once the request has
 * ended, the mutation cache holds nothing of it, whichever editor sent it (Grocy, Snipe-IT, Spoolman, Kept, Paperless) and whether
 * it was saved, tested or refused. The answer stays readable to the page that asked.
 */
const REQUESTS = [
  request("a settings save", "PUT /api/v1/settings", () => settingsList(), useSaveSettings, { "integrations.grocy.api_key": TOKEN, "integrations.grocy.url": ADDRESS }),
  request(
    "a settings test (Grocy, Snipe-IT, Spoolman, Kept)",
    "POST /api/v1/settings/integrations/grocy/test",
    () => ({ ok: true, outcome: "connected", status: 200, detail: "" }),
    () => useTestIntegration("grocy"),
    { "integrations.grocy.api_key": TOKEN, "integrations.grocy.url": ADDRESS },
  ),
  request(
    "the test of a connection with typed values",
    "POST /api/v1/asn/connections/second/probe",
    () => ({ outcome: "connected", status: 200, visibility: "ok", detail: "" }),
    useProbeConnection,
    { id: "second", body: { url: ADDRESS, token: TOKEN } },
  ),
  request("a new connection", "POST /api/v1/asn/connections", () => ({ id: "third", name: "Third", url: ADDRESS }), useCreateConnection, { slug: "third", name: "Third", url: ADDRESS, token: TOKEN, prefix: "ASN", timeout: 5, stale_days: 30 }),
  request("a change of a connection", "PATCH /api/v1/asn/connections/second", () => ({ id: "second", name: "Second", url: ADDRESS }), () => usePatchConnection("second"), { url: ADDRESS, token: TOKEN }),
];

const wrapperOf = (client: QueryClient) =>
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };

/** What the cache holds of every request, as text: the variables, the answer and the error. */
const cacheText = (client: QueryClient) =>
  JSON.stringify(
    client
      .getMutationCache()
      .getAll()
      .map((m) => [m.state.variables ?? null, m.state.data ?? null, m.state.error ? String(m.state.error) : null]),
  );

describe("no secret stays in the mutation cache after a request that carried it", () => {
  for (const sent of REQUESTS) {
    for (const outcome of ["answered", "refused"] as const) {
      it(`${sent.name}, ${outcome}: nothing of it is kept, the answer is still readable`, async () => {
        const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
        mockApi({ "GET /api/v1/settings": settingsList(), [sent.path]: () => (outcome === "answered" ? sent.answer() : respond(500, { detail: "boom" })) });
        const hook = renderHook(sent.useIt, { wrapper: wrapperOf(client) });
        await act(async () => hook.result.current.mutate(sent.variables));
        await waitFor(() => expect(hook.result.current.isSuccess || hook.result.current.isError).toBe(true));
        // The cache drops a request on the next turn of the event loop; the page that asked keeps its own copy of the answer.
        await act(async () => void (await new Promise((r) => setTimeout(r, 50))));
        expect(cacheText(client)).not.toContain(TOKEN);
        expect(client.getMutationCache().getAll()).toHaveLength(0);
        const now = hook.result.current;
        if (outcome === "answered") expect([now.isSuccess, now.isError, now.data !== undefined]).toEqual([true, false, true]);
        else expect([now.isSuccess, now.isError, now.error instanceof Error]).toEqual([false, true, true]);
      });
    }
  }

  it("a request that is still out is pending, and the page can clear its answer", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    let release: (value: unknown) => void = () => {};
    const gate = new Promise((r) => (release = r));
    mockApi({ "POST /api/v1/settings/integrations/grocy/test": async () => (await gate, { ok: true, outcome: "connected", status: 200, detail: "" }) });
    const hook = renderHook(() => useTestIntegration("grocy"), { wrapper: wrapperOf(client) });
    act(() => hook.result.current.mutate({ "integrations.grocy.api_key": TOKEN }));
    await waitFor(() => expect(hook.result.current.isPending).toBe(true));
    release(null);
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    await act(async () => hook.result.current.reset());
    expect(hook.result.current.isSuccess).toBe(false);
    expect(hook.result.current.data).toBeUndefined();
  });
});
