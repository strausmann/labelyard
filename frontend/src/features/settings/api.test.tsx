// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useLookup } from "../lookup/api";
import { webAddressVersion } from "../inbox/useInboxCheck";
import { detailsKey, useItemDetails } from "../lookup/details";
import { mockApi, respond, settingsList } from "../test-api";
import { useSaveSettings } from "./api";

afterEach(() => vi.unstubAllGlobals());

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  // What an open item and the cart hold: the lookup, its preview and the cart's render check, for two apps.
  for (const app of ["snipeit", "grocy"]) {
    client.setQueryData(["lookup", app, "42"], { id: "42" });
    client.setQueryData(["lookup-list", app, ""], { items: [] });
    client.setQueryData(["preview", app, "42", "Drill", "qr_two_lines", 12, "null", "null"], "data:image/png;base64,AA==");
  }
  client.setQueryData(["render-check", 12, "x", []], {});
  client.setQueryData(["grocy-object", "battery", "4"], {});
  mockApi({ "PUT /api/v1/settings": () => settingsList() });
  const hook = renderHook(() => useSaveSettings(), { wrapper });
  const stale = (key: unknown[]) => client.getQueryState(key)?.isInvalidated;
  return { client, hook, stale };
}

describe("saving a public web address (#247)", () => {
  it("makes the lookup and the preview of that integration stale and bumps the cart's version", async () => {
    const { client, hook, stale } = setup();
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.web_url": "https://assets.example.com" }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(stale(["lookup", "snipeit", "42"])).toBe(true);
    expect(stale(["preview", "snipeit", "42", "Drill", "qr_two_lines", 12, "null", "null"])).toBe(true);
    // The cart's verdicts follow a counter the save bumps (useInboxCheck.test covers what that does to a cart).
    expect(webAddressVersion(client)).toBe(1);
    // Another integration's items are untouched.
    expect(stale(["lookup", "grocy", "42"])).toBe(false);
    expect(stale(["preview", "grocy", "42", "Drill", "qr_two_lines", 12, "null", "null"])).toBe(false);
  });

  it("makes the cached item lists of that integration stale, whether the address is set or cleared", async () => {
    for (const value of ["https://assets.example.com", ""]) {
      const { hook, stale } = setup();
      await act(async () => hook.result.current.mutate({ "integrations.snipeit.web_url": value }));
      await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
      expect(stale(["lookup-list", "snipeit", ""])).toBe(true);
      expect(stale(["lookup-list", "grocy", ""])).toBe(false);
    }
  });

  it("also covers Grocy's own object pages when Grocy's web address is saved", async () => {
    const { hook, stale } = setup();
    await act(async () => hook.result.current.mutate({ "integrations.grocy.web_url": "" }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(stale(["grocy-object", "battery", "4"])).toBe(true);
    expect(stale(["lookup", "grocy", "42"])).toBe(true);
    expect(stale(["lookup", "snipeit", "42"])).toBe(false);
  });

  it("leaves them alone when another setting is saved", async () => {
    const { client, hook, stale } = setup();
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.timeout": 9 }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(stale(["lookup", "snipeit", "42"])).toBe(false);
    expect(stale(["lookup-list", "snipeit", ""])).toBe(false);
    expect(stale(["preview", "snipeit", "42", "Drill", "qr_two_lines", 12, "null", "null"])).toBe(false);
    expect(webAddressVersion(client)).toBe(0);
  });
});

describe("saving the person switch (ADR 0080, #244)", () => {
  /** What can hold a person's name or the day they got an item: the item and its details, the lists and the searches. */
  function withNames() {
    const s = setup();
    for (const app of ["snipeit", "grocy"]) {
      s.client.setQueryData(["lookup", app, "42", "details"], { fields: [{ key: "assigned_to", value: "Sam Example" }] });
      s.client.setQueryData(["lookup-search", app, "sam", 1], { items: [{ name: "Sam Example's laptop" }] });
    }
    s.client.setQueryData(["lookup-search-all", "sam"], { groups: [], exact: [] });
    return s;
  }
  const cached = (client: ReturnType<typeof setup>["client"], key: unknown[]) => client.getQueryData(key);

  it("drops every cached answer of that integration that can hold a name, not only marks it stale", async () => {
    const { client, hook } = withNames();
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.show_person_names": false }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(cached(client, ["lookup", "snipeit", "42", "details"])).toBeUndefined();
    expect(cached(client, ["lookup", "snipeit", "42"])).toBeUndefined();
    expect(cached(client, ["lookup-list", "snipeit", ""])).toBeUndefined();
    expect(cached(client, ["lookup-search", "snipeit", "sam", 1])).toBeUndefined();
    // a search across the apps may hold this app's hits: gone as well
    expect(cached(client, ["lookup-search-all", "sam"])).toBeUndefined();
  });

  it("leaves another integration's answers alone", async () => {
    const { client, hook } = withNames();
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.show_person_names": true }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(cached(client, ["lookup", "grocy", "42", "details"])).toBeDefined();
    expect(cached(client, ["lookup-list", "grocy", ""])).toBeDefined();
    expect(cached(client, ["lookup-search", "grocy", "sam", 1])).toBeDefined();
  });

  it("covers Grocy's own object pages when Grocy's switch is saved", async () => {
    const { client, hook } = withNames();
    await act(async () => hook.result.current.mutate({ "integrations.grocy.show_person_names": false }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(cached(client, ["grocy-object", "battery", "4"])).toBeUndefined();
    expect(cached(client, ["lookup", "grocy", "42", "details"])).toBeUndefined();
  });

  it("drops the names also when the answer of the save is lost (the hub may have committed it)", async () => {
    const { client, hook } = withNames();
    mockApi({ "PUT /api/v1/settings": () => respond(500, { detail: "lost" }) });
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.show_person_names": false }));
    await waitFor(() => expect(hook.result.current.isError).toBe(true));
    expect(cached(client, ["lookup", "snipeit", "42", "details"])).toBeUndefined();
    expect(cached(client, ["lookup-search", "snipeit", "sam", 1])).toBeUndefined();
  });

  it("an answer that arrives after the reset does not put the name back, and an open page asks again", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    const named = { title: "Laptop", kind: "asset", image: false, restricted: [], fields: [{ key: "assigned_to", label: "Assigned to", kind: "text", person: true, value: "Sam Example" }] };
    const masked = { ...named, restricted: ["assigned_to"], fields: [{ key: "assigned_to", label: "Assigned to", kind: "text", person: true, value: null }] };
    let asked = 0;
    let release: (body: unknown) => void = () => undefined;
    mockApi({
      // the first request is still open when the switch is saved; the second one is the page asking again
      "GET /api/v1/lookup/snipeit/42/details": () => (++asked === 1 ? new Promise((resolve) => (release = resolve)) : masked),
      "PUT /api/v1/settings": () => settingsList(),
    });
    const { result } = renderHook(() => ({ details: useItemDetails("snipeit", "42"), save: useSaveSettings() }), { wrapper });
    await waitFor(() => expect(asked).toBe(1));
    await act(async () => result.current.save.mutate({ "integrations.snipeit.show_person_names": false }));
    await waitFor(() => expect(result.current.save.isSuccess).toBe(true));
    release(named); // the answer that was asked for under the old setting, arriving late
    await waitFor(() => expect(asked).toBe(2));
    await waitFor(() => expect(result.current.details.data?.restricted).toEqual(["assigned_to"]));
    expect(JSON.stringify(client.getQueryData(detailsKey("snipeit", "42")))).not.toContain("Sam Example");
    expect(JSON.stringify(result.current.details.data)).not.toContain("Sam Example");
  });

  it("is not triggered by another setting", async () => {
    const { client, hook } = withNames();
    await act(async () => hook.result.current.mutate({ "integrations.snipeit.timeout": 9 }));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
    expect(cached(client, ["lookup", "snipeit", "42", "details"])).toBeDefined();
    expect(cached(client, ["lookup-search-all", "sam"])).toBeDefined();
  });
});

describe("an open item after saving its web address (#247)", () => {
  it("asks the lookup again, so the link follows the new address", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
    let url: string | null = null;
    const { calls } = mockApi({
      "GET /api/v1/lookup/snipeit/42": () => ({ app: "snipeit", id: "42", name: "Drill", url, extra: {} }),
      "PUT /api/v1/settings": () => settingsList(),
    });
    const { result } = renderHook(() => ({ lookup: useLookup("snipeit", "42"), save: useSaveSettings() }), { wrapper });
    await waitFor(() => expect(result.current.lookup.data?.url).toBeNull());
    url = "https://assets.example.com/42";
    await act(async () => result.current.save.mutate({ "integrations.snipeit.web_url": "https://assets.example.com" }));
    await waitFor(() => expect(result.current.lookup.data?.url).toBe("https://assets.example.com/42"));
    expect(calls.filter((c) => c.path === "/api/v1/lookup/snipeit/42")).toHaveLength(2);
  });
});
