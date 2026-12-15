// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { INTEGRATION_APPS, INTEGRATION_NAMES } from "./apps";
import { KEY_ADMIN, KEY_KEPT, mockApi, respond, settingsList } from "../../test-api";

// Only `Date` is frozen (promises, timers and react-query keep running): a minute that rolls over between building
// a fixture and rendering it would turn "2 min ago" into "3 min ago".
const NOW = new Date("2026-12-12T10:30:20Z");
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

// Aligned to the minute the relative-time hook counts in, so "2 min ago" is exact.
const minutesAgo = (n: number) => new Date(Math.floor(Date.now() / 60_000) * 60_000 - n * 60_000).toISOString();

type Row = { name: string; configured: boolean; state: string; http_status?: number | null; checked_at?: string | null; web_url_set?: boolean | null };
const row = (name: string, over: Partial<Row> = {}): Row => ({ name, configured: true, state: "connected", http_status: 200, checked_at: minutesAgo(2), web_url_set: false, ...over });

// A function, not a constant: the times are built under the frozen clock of the test, not at import.
const mixed = (): Row[] => {
  const special: Record<string, Partial<Row>> = {
    snipeit: { web_url_set: true },
    grocy: { state: "access_denied", http_status: 401, checked_at: minutesAgo(120), web_url_set: true },
    spoolman: { state: "not_reachable", http_status: null },
    kept: { configured: false, state: "not_configured", http_status: null, checked_at: null, web_url_set: false },
    paperless: { configured: false, state: "not_configured", http_status: null, checked_at: null, web_url_set: null },
  };
  return INTEGRATION_APPS.map((app) => row(app, special[app] ?? {}));
};

const open = async (status: Row[] | (() => Row[]) = mixed(), settings: Parameters<typeof settingsList>[0] = {}) => {
  const api = mockApi({
    "GET /api/v1/settings": settingsList(settings),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT],
    "GET /api/v1/settings/integrations/status": () => (typeof status === "function" ? status() : status),
  });
  const app = await renderApp({ path: "/settings/integrations" });
  const tiles = within(await screen.findByRole("region", { name: "Integrations" })).getByRole("list", { name: "Integrations" });
  return { ...api, ...app, tiles };
};

const tile = (tiles: HTMLElement, name: string) => within(tiles).getByRole("heading", { name }).closest("li") as HTMLElement;

describe("the integrations overview", () => {
  it("shows one tile per integration in registry order", async () => {
    const { tiles } = await open();
    // The registry the page renders, not a list of four: a new app gets its tile and fails here until it has a row.
    const expected = INTEGRATION_APPS.map((a) => INTEGRATION_NAMES[a]);
    expect(expected.length).toBeGreaterThanOrEqual(4);
    expect(within(tiles).getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(expected);
  });

  it("says each state in words", async () => {
    const { tiles } = await open();
    await waitFor(() => expect(within(tile(tiles, "Snipe-IT")).getByText("Connected")).toBeVisible());
    expect(within(tile(tiles, "Grocy")).getByText("Access denied")).toBeVisible();
    expect(within(tile(tiles, "Spoolman")).getByText("Not reachable")).toBeVisible();
    expect(within(tile(tiles, "Paperless")).getByText("Not set up")).toBeVisible();
  });

  it("names an error state", async () => {
    const { tiles } = await open([row("snipeit", { state: "error", http_status: null }), ...mixed().slice(1)]);
    expect(await within(tile(tiles, "Snipe-IT")).findByText("Error")).toBeVisible();
  });

  it("shows the time of the last check, or None yet", async () => {
    const { tiles } = await open();
    expect(await within(tile(tiles, "Snipe-IT")).findByText("2 min ago")).toBeVisible();
    expect(within(tile(tiles, "Grocy")).getByText("2 h ago")).toBeVisible();
    expect(within(tile(tiles, "Paperless")).getByText("None yet")).toBeVisible();
  });

  it("a tile that is not set up offers Set up on its connection page; the others offer Settings", async () => {
    const { tiles } = await open();
    const setUp = await within(tile(tiles, "Paperless")).findByRole("link", { name: "Set up" });
    expect(setUp).toHaveAttribute("href", "/settings/integrations/paperless/connection");
    const settings = within(tile(tiles, "Grocy")).getByRole("link", { name: "Settings" });
    expect(settings).toHaveAttribute("href", "/settings/integrations/grocy/connection");
    expect(within(tile(tiles, "Grocy")).queryByRole("link", { name: "Set up" })).toBeNull();
  });

  it("Paperless says Not needed for the web address; others without one say no links are shown", async () => {
    const { tiles } = await open();
    expect(await within(tile(tiles, "Paperless")).findByText("Not needed")).toBeVisible();
    expect(within(tile(tiles, "Spoolman")).getByText("Not set. No links are shown")).toBeVisible();
  });

  it("shows the web address without its scheme and keeps the full address in the title", async () => {
    const { tiles } = await open(mixed(), { "integrations.snipeit.web_url": { value: "https://assets.example.invalid", is_set: true } });
    const shown = await within(tile(tiles, "Snipe-IT")).findByText("assets.example.invalid");
    expect(shown).toHaveAttribute("title", "https://assets.example.invalid");
  });

  it("keeps a long web address on one line with an ellipsis", async () => {
    const long = `https://${"very-long-subdomain-".repeat(8)}example.invalid/some/path`;
    const { tiles } = await open(mixed(), { "integrations.snipeit.web_url": { value: long, is_set: true } });
    const shown = await within(tile(tiles, "Snipe-IT")).findByTitle(long);
    expect(shown.className).toContain("truncate");
    expect(shown.className).toContain("min-w-0");
  });

  it("says when the address comes from an environment variable", async () => {
    const { tiles } = await open(mixed(), { "integrations.snipeit.url": { value: "https://assets.example.invalid", is_set: true, locked: true } });
    expect(await within(tile(tiles, "Snipe-IT")).findByText("Address set by LABELYARD_SNIPEIT_URL")).toBeVisible();
    expect(within(tile(tiles, "Grocy")).queryByText(/Address set by/)).toBeNull();
  });

  it("Check now asks the hub for a fresh check", async () => {
    const user = userEvent.setup();
    const { calls, tiles } = await open();
    await within(tiles.parentElement as HTMLElement).findByText("Connected");
    expect(calls.filter((c) => c.path.endsWith("/integrations/status")).every((c) => !c.search.includes("refresh"))).toBe(true);
    await user.click(screen.getByRole("button", { name: "Check now" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/integrations/status") && c.search === "?refresh=true")).toBe(true));
  });

  it("Check now says so when the check fails", async () => {
    const user = userEvent.setup();
    let fail = false;
    const { tiles } = await open(() => (fail ? (respond(500, { detail: "boom" }) as unknown as Row[]) : mixed()));
    await within(tiles.parentElement as HTMLElement).findByText("Connected");
    fail = true;
    await user.click(screen.getByRole("button", { name: "Check now" }));
    expect(await screen.findByText("The check could not be run.")).toBeVisible();
    expect(screen.getAllByRole("alert").some((a) => a.textContent === "The check could not be run.")).toBe(true);
  });

  it("keeps a neutral Open link while the states load, so a tile never flips from Settings to Set up", async () => {
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT],
      "GET /api/v1/settings/integrations/status": async () => {
        await gate;
        return mixed();
      },
    });
    await renderApp({ path: "/settings/integrations" });
    const tiles = within(await screen.findByRole("region", { name: "Integrations" })).getByRole("list", { name: "Integrations" });
    const paperless = tile(tiles, "Paperless");
    expect(within(paperless).getByText("Checking…")).toBeVisible();
    // The settings stay reachable while the answer is out, under a word that cannot flip.
    const neutral = within(paperless).getByRole("link", { name: "Open" });
    expect(neutral).toHaveAttribute("href", "/settings/integrations/paperless/connection");
    expect(within(paperless).queryByRole("link", { name: "Settings" })).toBeNull();
    expect(within(paperless).queryByRole("link", { name: "Set up" })).toBeNull();
    release();
    expect(await within(paperless).findByRole("link", { name: "Set up" })).toBeVisible();
    expect(within(paperless).queryByText("Checking…")).toBeNull();
    expect(within(tile(tiles, "Grocy")).getByRole("link", { name: "Settings" })).toBeVisible();
  });

  it("an error in loading the states leaves the tiles usable", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN, KEY_KEPT],
      "GET /api/v1/settings/integrations/status": () => respond(500, { detail: "boom" }),
    });
    await renderApp({ path: "/settings/integrations" });
    expect(await screen.findByText("The states could not be loaded.")).toBeVisible();
    const tiles = within(screen.getByRole("region", { name: "Integrations" })).getByRole("list", { name: "Integrations" });
    expect(within(tile(tiles, "Grocy")).getByRole("link", { name: "Settings" })).toBeVisible();
  });

  it("says Nothing connected yet in an info banner, only while every integration is not set up", async () => {
    const unset = ["snipeit", "grocy", "spoolman", "kept", "paperless"].map((name) => row(name, { configured: false, state: "not_configured", http_status: null, checked_at: null, web_url_set: null }));
    await open(unset);
    const note = await screen.findByRole("note");
    expect(within(note).getByText("Nothing connected yet")).toBeVisible();
    expect(within(note).getByText("Set up the apps your labels come from. Each one takes an address and, usually, a key.")).toBeVisible();
    expect(note.className).toContain("bg-info-soft");
  });

  it("shows no Nothing connected note once one integration works", async () => {
    await open();
    await screen.findAllByText("Not set up");
    expect(screen.queryByText("Nothing connected yet")).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("lists the clients below the tiles, unchanged", async () => {
    const { tiles } = await open();
    const clients = await screen.findByRole("region", { name: "Clients" });
    expect(await within(clients).findByText("Kept")).toBeVisible();
    expect(tiles.compareDocumentPosition(clients) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
