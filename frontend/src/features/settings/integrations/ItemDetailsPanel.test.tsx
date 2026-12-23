// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { QueryClient } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import capabilities from "../../../test-fixtures/info-capabilities.json";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const ALL = capabilities.map((c) => ({ ...c, configured: true }));
const KEY = (app: string) => `integrations.${app}.show_person_names`;

async function open(app: string, over: Parameters<typeof settingsList>[0] = {}, integrations: unknown[] = ALL, language: "en" | "de" = "en", seed?: (client: QueryClient) => void, failSave = false) {
  let saved = settingsList(over);
  const api = mockApi({
    "GET /api/v1/settings": () => saved,
    "PUT /api/v1/settings": (init: RequestInit) => {
      if (failSave) return respond(500, { detail: "lost" });
      const values = JSON.parse(String(init.body)).values as Record<string, unknown>;
      saved = saved.map((v) => (v.key in values ? { ...v, value: values[v.key] as never, is_set: true } : v));
      return saved;
    },
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
  });
  const rendered = await renderApp({ path: `/settings/integrations/${app}/connection`, info: { integrations: integrations as never }, language, seed });
  return { ...api, ...rendered };
}

const panel = () => screen.findByRole("region", { name: /Item details|Details zum Eintrag/ });
const putBodies = (calls: { method?: string; path: string; body?: string }[]) =>
  calls.filter((c) => c.path === "/api/v1/settings" && c.method === "PUT").map((c) => JSON.parse(c.body!).values);

describe("the Item details panel (ADR 0080, #244)", () => {
  it.each([["snipeit", "Snipe-IT", true], ["grocy", "Grocy", true], ["spoolman", "Spoolman", false], ["kept", "Kept", false]] as const)(
    "the panel for %s is shown: %s",
    async (app, name, shown) => {
      await open(app);
      await screen.findByRole("group", { name });
      if (shown) expect(await panel()).toBeVisible();
      else expect(screen.queryByRole("region", { name: "Item details" })).toBeNull();
    },
  );

  it("follows person_facts of /info, not the name of the app", async () => {
    const without = ALL.map((c) => (c.name === "snipeit" ? { ...c, person_facts: [] } : c));
    await open("snipeit", {}, without);
    await screen.findByRole("group", { name: "Snipe-IT" });
    expect(screen.queryByRole("region", { name: "Item details" })).toBeNull();
  });

  it("draws no switch for a key the hub has no setting for, even when /info lists a person fact", async () => {
    const withIt = ALL.map((c) => (c.name === "spoolman" ? { ...c, person_facts: ["owner"] } : c));
    await open("spoolman", {}, withIt);
    await screen.findByRole("group", { name: "Spoolman" });
    expect(screen.queryByRole("region", { name: "Item details" })).toBeNull();
    expect(screen.queryByRole("switch", { name: "Show person names" })).toBeNull();
  });

  it("the switch is off by default and says what off does", async () => {
    await open("snipeit");
    const region = await panel();
    const toggle = within(region).getByRole("switch", { name: "Show person names" });
    expect(toggle).not.toBeChecked();
    // what the switch really does (ADR 0080): item pages, and what a search finds; a result row never shows a person
    expect(within(region).getByText(/Off: item pages hide who an asset is checked out to, and the search does not look at who has an asset\. Names are personal data\./)).toBeVisible();
    expect(within(region).getByText(/Pages that are already open follow when they load again\./)).toBeVisible();
    expect(within(region).queryByText(/search results/)).toBeNull();
  });

  it("the description is the accessible description of the switch", async () => {
    await open("snipeit");
    const toggle = within(await panel()).getByRole("switch", { name: "Show person names" });
    expect(toggle).toHaveAccessibleDescription(/Off: item pages hide who an asset is checked out to/);
  });

  it("saving the switch through the page drops the names the browser cached for that app", async () => {
    let client!: { getQueryData: (key: unknown[]) => unknown };
    await open("snipeit", { [KEY("snipeit")]: { value: true, is_set: true } }, ALL, "en", (queryClient) => {
      client = queryClient;
      queryClient.setQueryData(["lookup", "snipeit", "AT-42", "details"], { fields: [{ key: "assigned_to", value: "Sam Example" }] });
      queryClient.setQueryData(["lookup-search", "snipeit", "sam", 1], { items: [{ name: "Laptop" }] });
      queryClient.setQueryData(["lookup", "grocy", "7", "details"], { fields: [{ key: "assigned_to", value: "Anna B." }] });
    });
    const card = await screen.findByRole("group", { name: "Snipe-IT" });
    expect(client.getQueryData(["lookup", "snipeit", "AT-42", "details"])).toBeDefined();
    await userEvent.click(within(await panel()).getByRole("switch", { name: "Show person names" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(client.getQueryData(["lookup", "snipeit", "AT-42", "details"])).toBeUndefined());
    expect(client.getQueryData(["lookup-search", "snipeit", "sam", 1])).toBeUndefined();
    // another integration's answers stay
    expect(client.getQueryData(["lookup", "grocy", "7", "details"])).toBeDefined();
  });

  it("turning it on changes the words and marks the page unsaved", async () => {
    await open("snipeit");
    const region = await panel();
    await userEvent.click(within(region).getByRole("switch", { name: "Show person names" }));
    expect(within(region).getByText(/On: item pages show who an asset is checked out to, and searching for a person's name finds their assets\./)).toBeVisible();
    expect(within(region).getByText(/Pages that are already open follow when they load again\./)).toBeVisible();
    expect(screen.getByText("Unsaved")).toBeVisible();
  });

  it.each([["snipeit", "Snipe-IT"], ["grocy", "Grocy"]] as const)("saving writes integrations.%s.show_person_names with the page's Save button", async (app, name) => {
    const { calls } = await open(app);
    const card = await screen.findByRole("group", { name });
    await userEvent.click(within(await panel()).getByRole("switch", { name: "Show person names" }));
    expect(putBodies(calls)).toEqual([]);
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(putBodies(calls)).toEqual([{ [KEY(app)]: true }]));
    await waitFor(() => expect(screen.queryByText("Unsaved")).toBeNull());
    expect(within(await panel()).getByRole("switch", { name: "Show person names" })).toBeChecked();
  });

  it("a failed save (500) leaves the switch where it was set, the page unsaved and Save usable", async () => {
    const { calls } = await open("snipeit", {}, ALL, "en", undefined, true);
    const card = await screen.findByRole("group", { name: "Snipe-IT" });
    const toggle = within(await panel()).getByRole("switch", { name: "Show person names" });
    await userEvent.click(toggle);
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(putBodies(calls)).toEqual([{ [KEY("snipeit")]: true }]));
    await waitFor(() => expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled());
    expect(toggle).toBeChecked();
    expect(screen.getByText("Unsaved")).toBeVisible();
    // and a second try goes through with the same value
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(putBodies(calls)).toHaveLength(2));
  });

  it("turning it off again after it was on saves false", async () => {
    const { calls } = await open("snipeit", { [KEY("snipeit")]: { value: true, is_set: true } });
    const card = await screen.findByRole("group", { name: "Snipe-IT" });
    const toggle = within(await panel()).getByRole("switch", { name: "Show person names" });
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(putBodies(calls)).toEqual([{ [KEY("snipeit")]: false }]));
  });

  it("changing only the switch does not count as a changed connection", async () => {
    const { calls } = await open("snipeit");
    const card = await screen.findByRole("group", { name: "Snipe-IT" });
    await userEvent.click(within(await panel()).getByRole("switch", { name: "Show person names" }));
    await userEvent.click(within(card).getByRole("button", { name: "Test connection" }));
    const test = calls.find((c) => c.path === "/api/v1/settings/integrations/snipeit/test");
    expect(test && JSON.parse(test.body!).values).toEqual({});
  });

  it("leaving with an unsaved switch change asks first, and Discard drops it", async () => {
    const { router } = await open("snipeit");
    await userEvent.click(within(await panel()).getByRole("switch", { name: "Show person names" }));
    await userEvent.click(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole("link", { name: "Integrations" }));
    const ask = await screen.findByRole("alertdialog", { name: "Leave without saving?" });
    expect(router.state.location.pathname).toBe("/settings/integrations/snipeit/connection");
    await userEvent.click(within(ask).getByRole("button", { name: "Discard changes" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/integrations"));
  });

  it("Grocy's wording talks about chores, not assets", async () => {
    await open("grocy");
    const region = await panel();
    expect(within(region).getByText(/Off: chore pages hide who is next up for a chore\. Names are personal data\./)).toBeVisible();
    expect(within(region).queryByText(/asset|search|next run/)).toBeNull();
  });

  it("is in German with the German words", async () => {
    await open("snipeit", {}, ALL, "de");
    const region = await panel();
    expect(within(region).getByRole("heading", { name: "Details zum Eintrag" })).toBeVisible();
    expect(within(region).getByRole("switch", { name: "Personennamen anzeigen" })).toBeVisible();
    expect(within(region).getByText(/Aus: Eintragsseiten verbergen, an wen ein Asset ausgegeben ist, und die Suche schaut nicht darauf, wer ein Asset hat\./)).toBeVisible();
    expect(within(region).getByText(/Bereits geöffnete Seiten ziehen beim nächsten Laden nach\./)).toBeVisible();
  });

  it("a non-admin sees no panel and no settings request", async () => {
    const api = mockApi({});
    await renderApp({ path: "/settings/integrations/snipeit/connection", session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { level: 1, name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Item details" })).toBeNull();
    expect(api.calls.filter((c) => c.path.startsWith("/api/v1/settings"))).toEqual([]);
  });
});
