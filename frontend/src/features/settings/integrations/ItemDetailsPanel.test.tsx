// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import capabilities from "../../../test-fixtures/info-capabilities.json";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../../test-api";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const ALL = capabilities.map((c) => ({ ...c, configured: true }));
const KEY = (app: string) => `integrations.${app}.show_person_names`;

async function open(app: string, over: Parameters<typeof settingsList>[0] = {}, integrations: unknown[] = ALL, language: "en" | "de" = "en") {
  let saved = settingsList(over);
  const api = mockApi({
    "GET /api/v1/settings": () => saved,
    "PUT /api/v1/settings": (init: RequestInit) => {
      const values = JSON.parse(String(init.body)).values as Record<string, unknown>;
      saved = saved.map((v) => (v.key in values ? { ...v, value: values[v.key] as never, is_set: true } : v));
      return saved;
    },
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
  });
  const rendered = await renderApp({ path: `/settings/integrations/${app}/connection`, info: { integrations: integrations as never }, language });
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
    expect(within(region).getByText(/Off: item pages and search results hide who an asset is checked out to/)).toBeVisible();
  });

  it("turning it on changes the words and marks the page unsaved", async () => {
    await open("snipeit");
    const region = await panel();
    await userEvent.click(within(region).getByRole("switch", { name: "Show person names" }));
    expect(within(region).getByText(/On: item pages and search results show who an asset is checked out to/)).toBeVisible();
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
    expect(within(region).getByText(/Off: chore pages hide who the next run is assigned to/)).toBeVisible();
    expect(within(region).queryByText(/asset/)).toBeNull();
  });

  it("is in German with the German words", async () => {
    await open("snipeit", {}, ALL, "de");
    const region = await panel();
    expect(within(region).getByRole("heading", { name: "Details zum Eintrag" })).toBeVisible();
    expect(within(region).getByRole("switch", { name: "Personennamen anzeigen" })).toBeVisible();
    expect(within(region).getByText(/Aus: Eintragsseiten und Suchergebnisse verbergen, an wen ein Asset ausgegeben ist/)).toBeVisible();
  });

  it("a non-admin sees no panel and no settings request", async () => {
    const api = mockApi({});
    await renderApp({ path: "/settings/integrations/snipeit/connection", session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { level: 1, name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Item details" })).toBeNull();
    expect(api.calls.filter((c) => c.path.startsWith("/api/v1/settings"))).toEqual([]);
  });
});
