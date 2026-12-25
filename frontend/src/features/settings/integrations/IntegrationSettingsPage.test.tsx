// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";
import { INTEGRATION_TABS, firstTab } from "./tabs";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const base = (extra: Record<string, unknown> = {}, over: Parameters<typeof settingsList>[0] = {}) =>
  mockApi({ "GET /api/v1/settings": settingsList(over), "GET /api/v1/admin/api-keys": [KEY_ADMIN], "PUT /api/v1/settings": () => settingsList(over), ...extra });

const open = async (path: string, over: Parameters<typeof settingsList>[0] = {}, extra: Record<string, unknown> = {}) => {
  const api = base(extra, over);
  const app = await renderApp({ path });
  return { ...api, ...app };
};

describe("the tab registry", () => {
  it("lists exactly the tabs of each integration, Connection first", () => {
    expect(Object.fromEntries(Object.entries(INTEGRATION_TABS).map(([app, tabs]) => [app, tabs.map((t) => t.id)]))).toEqual({
      snipeit: ["connection"],
      grocy: ["connection", "labels"],
      spoolman: ["connection", "labels"],
      kept: ["connection", "labels", "webhook"],
      paperless: ["connection"],
    });
    expect(firstTab("grocy")).toBe("connection");
  });
});

describe("routes", () => {
  it("/settings/integrations/grocy redirects to the first tab", async () => {
    const { router } = await open("/settings/integrations/grocy");
    expect(await screen.findByRole("group", { name: "Grocy" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/settings/integrations/grocy/connection");
  });

  it("an unknown tab opens the first tab", async () => {
    const { router } = await open("/settings/integrations/spoolman/nonsense");
    expect(await screen.findByRole("group", { name: "Spoolman" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/settings/integrations/spoolman/connection");
  });

  it("a tab the integration does not have opens the first tab (Snipe-IT has no Labels)", async () => {
    const { router } = await open("/settings/integrations/snipeit/labels");
    expect(await screen.findByRole("group", { name: "Snipe-IT" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/settings/integrations/snipeit/connection");
  });

  it("an unknown app is not found, and so is its tab", async () => {
    await open("/settings/integrations/nope");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
  });

  it("an unknown app with a tab is not found", async () => {
    await open("/settings/integrations/nope/connection");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
  });
});

describe("the page", () => {
  it.each([["snipeit"], ["paperless"]])("%s has one tab and shows no tab bar", async (app) => {
    await open(`/settings/integrations/${app}/connection`);
    await screen.findByRole("heading", { level: 2 });
    expect(screen.queryByRole("navigation", { name: "Integration tabs" })).toBeNull();
    // The breadcrumb still ends in Connection.
    expect(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByText("Connection")).toHaveAttribute("aria-current", "page");
  });

  it.each([["grocy"], ["spoolman"]])("%s shows the tabs Connection and Labels", async (app) => {
    await open(`/settings/integrations/${app}/connection`);
    const tabs = await screen.findByRole("navigation", { name: "Integration tabs" });
    expect(within(tabs).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Connection", `/settings/integrations/${app}/connection`],
      ["Labels", `/settings/integrations/${app}/labels`],
    ]);
    expect(within(tabs).getByRole("link", { name: "Connection" })).toHaveAttribute("data-status", "active");
  });

  it("the breadcrumb of the Labels tab reads Settings › Integrations › Grocy › Labels", async () => {
    await open("/settings/integrations/grocy/labels");
    const crumbs = await screen.findByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumbs).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Settings", "Integrations", "Grocy", "Labels"]);
    expect(within(crumbs).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(within(crumbs).getByRole("link", { name: "Integrations" })).toHaveAttribute("href", "/settings/integrations");
    expect(within(crumbs).getByText("Labels")).toHaveAttribute("aria-current", "page");
  });

  it("the link to the work page reads 'Open Grocy page'; Paperless has none", async () => {
    await open("/settings/integrations/grocy/connection");
    expect(await screen.findByRole("link", { name: "Open Grocy page" })).toHaveAttribute("href", "/integrations/grocy");
  });

  it("Paperless has no work page to link to", async () => {
    await open("/settings/integrations/paperless/connection");
    await screen.findByRole("heading", { level: 2, name: "Paperless" });
    expect(screen.queryByRole("link", { name: /^Open .* page$/ })).toBeNull();
  });

  it("the Labels tab of Grocy holds the label settings, the one of Spoolman the label fields without a collapse", async () => {
    await open("/settings/integrations/grocy/labels");
    expect(await screen.findByRole("group", { name: "Grocy labels" })).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Address the hub uses" })).toBeNull();
  });

  it("a moved field keeps its lock and its sealed display", async () => {
    await open("/settings/integrations/grocy/connection", {
      "integrations.grocy.url": { value: "http://grocy.example.invalid", is_set: true, locked: true },
      "integrations.grocy.api_key": { is_set: true },
    });
    const card = await screen.findByRole("group", { name: "Grocy" });
    const url = within(card).getByRole("textbox", { name: "Address the hub uses" });
    expect(url).toHaveAttribute("readonly");
    expect(within(card).getByText("Set by LABELYARD_GROCY_URL")).toBeVisible();
    const key = within(card).getByLabelText("API key");
    expect(key).toHaveValue("");
    expect(key).toHaveAttribute("placeholder", "Saved — enter a new value to replace");
  });
});

describe("the connection form", () => {
  it("the web address help says it never changes the address the hub itself uses", async () => {
    await open("/settings/integrations/grocy/connection");
    const card = await screen.findByRole("group", { name: "Grocy" });
    const field = within(card).getByRole("textbox", { name: "Public web address" });
    const help = document.getElementById(field.getAttribute("aria-describedby")!.split(" ")[0]!)!;
    expect(help.textContent).toContain("It never changes the address the hub itself uses.");
  });

  it("Kept's web address help says that no label is printed without it", async () => {
    await open("/settings/integrations/kept/connection");
    const card = await screen.findByRole("group", { name: "Kept" });
    const field = within(card).getByRole("textbox", { name: "Public web address" });
    const help = document.getElementById(field.getAttribute("aria-describedby")!.split(" ")[0]!)!;
    expect(help.textContent).toContain("no Kept label is printed");
    expect(help.textContent).not.toContain("printed codes keep working as they do now");
    expect(help.textContent).toContain("this setting never changes it.");
  });

  it("an edit made while a save is in flight survives the save", async () => {
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    await open("/settings/integrations/grocy/connection", {}, {
      "PUT /api/v1/settings": async () => {
        await gate;
        return settingsList();
      },
    });
    const card = await screen.findByRole("group", { name: "Grocy" });
    const url = within(card).getByRole("textbox", { name: "Address the hub uses" });
    const web = within(card).getByRole("textbox", { name: "Public web address" });
    await userEvent.type(url, "https://grocy.example.invalid");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    // The save is out; the admin keeps typing in another field.
    await userEvent.type(web, "https://grocy-public.example.invalid");
    release();
    await waitFor(() => expect(url).toHaveValue(""));
    expect(web).toHaveValue("https://grocy-public.example.invalid");
    expect(within(card).getByText("Unsaved")).toBeVisible();
  });
});

const INTEGRATION_NAMES_BY_APP = { grocy: "Grocy", snipeit: "Snipe-IT", kept: "Kept" } as const;

describe("the secret typed in a connection form is not kept after a test or a save", () => {
  /** An invented secret, built when the test runs. */
  const SECRET = ["key", crypto.randomUUID()].join("-");
  const cases = [
    ["grocy", "API key"],
    ["snipeit", "API key"],
    ["kept", "Token"],
  ] as const;
  for (const [app, label] of cases) {
    it(`${app}: after Test connection and after Save the mutation cache holds none of it, and the result is still shown`, async () => {
      const testPath = `/api/v1/settings/integrations/${app}/test`;
      const { queryClient, calls } = await open(`/settings/integrations/${app}/connection`, {}, { [`POST ${testPath}`]: { ok: true, status: 200, detail: "x", outcome: "connected" } });
      const card = await screen.findByRole("group", { name: INTEGRATION_NAMES_BY_APP[app] });
      await userEvent.type(within(card).getByRole("textbox", { name: "Address the hub uses" }), "https://example.invalid");
      await userEvent.type(within(card).getByLabelText(label), SECRET);
      await userEvent.click(within(card).getByRole("button", { name: "Test connection" }));
      await waitFor(() => expect(calls.filter((c) => c.path === testPath)).toHaveLength(1));
      expect(await within(card).findByText("Connected")).toBeVisible();
      const text = () => JSON.stringify(queryClient.getMutationCache().getAll().map((m) => [m.state.variables ?? null, m.state.data ?? null]));
      await new Promise((r) => setTimeout(r, 60));
      expect(text()).not.toContain(SECRET);
      await userEvent.click(within(card).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(calls.filter((c) => c.method === "PUT" && c.path === "/api/v1/settings")).toHaveLength(1));
      await new Promise((r) => setTimeout(r, 60));
      expect(text()).not.toContain(SECRET);
      // No request that carried the secret is left (the page's other requests, such as the status check, are not its business).
      expect(queryClient.getMutationCache().getAll().filter((m) => m.state.variables !== undefined && m.state.variables !== null)).toHaveLength(0);
    });
  }
});

describe("the connection test in words", () => {
  const cases = [
    ["connected", true, "Connected"],
    ["access_denied", false, "Access denied — check username/password or key"],
    ["not_reachable", false, "Not reachable"],
    ["error", false, "Error"],
  ] as const;
  it.each(cases)("outcome %s reads %s", async (outcome, ok, words) => {
    await open("/settings/integrations/spoolman/connection", {}, { "POST /api/v1/settings/integrations/spoolman/test": { ok, status: null, detail: "x", outcome } });
    const card = await screen.findByRole("group", { name: "Spoolman" });
    await userEvent.click(within(card).getByRole("button", { name: "Test connection" }));
    const result = (await within(card).findByText(words, { selector: "[role=status] span" })).closest<HTMLElement>("[role=status]")!;
    expect(result).toBeVisible();
    // The words replace the old Works / Failed.
    expect(within(card).queryByText(/^(Works|Failed)$/)).toBeNull();
  });
});

describe("unsaved edits", () => {
  const editAddress = async (text = "https://elsewhere.example.invalid") => {
    const card = await screen.findByRole("group", { name: "Spoolman" });
    const url = within(card).getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.type(url, text);
    return { card, url };
  };
  const dialog = () => screen.findByRole("alertdialog", { name: "Leave without saving?" });

  it("asks nothing while nothing changed", async () => {
    await open("/settings/integrations/spoolman/connection");
    await screen.findByRole("group", { name: "Spoolman" });
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    expect(await screen.findByRole("group", { name: "Label fields" })).toBeVisible();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("blocks a tab click; Keep editing keeps the edit", async () => {
    const { router } = await open("/settings/integrations/spoolman/connection");
    const { url } = await editAddress();
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    const ask = await dialog();
    expect(within(ask).getByRole("button", { name: "Discard changes" })).toBeVisible();
    expect(within(ask).getByRole("button", { name: "Save and leave" })).toBeVisible();
    await userEvent.click(within(ask).getByRole("button", { name: "Keep editing" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(router.state.location.pathname).toBe("/settings/integrations/spoolman/connection");
    expect(url).toHaveValue("https://elsewhere.example.invalid");
  });

  it("Discard changes navigates and drops the edit", async () => {
    const { router } = await open("/settings/integrations/spoolman/connection");
    await editAddress();
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByRole("group", { name: "Label fields" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/settings/integrations/spoolman/labels");
    await userEvent.click(screen.getByRole("link", { name: "Connection" }));
    const url = await screen.findByRole("textbox", { name: "Address the hub uses" });
    expect(url).toHaveValue("");
  });

  it.each([
    ["the sidebar", () => within(screen.getAllByRole("navigation", { name: "Main" })[0]!).getByRole("link", { name: "Jobs" }), "/jobs"],
    ["the settings navigation", () => within(screen.getByRole("navigation", { name: "Settings sections" })).getByRole("link", { name: "Printers" }), "/settings/printers"],
    ["the breadcrumb", () => within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole("link", { name: "Integrations" }), "/settings/integrations"],
  ] as const)("blocks leaving through %s", async (_name, link, target) => {
    const { router } = await open("/settings/integrations/spoolman/connection");
    await editAddress();
    await userEvent.click(link());
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Discard changes" }));
    await waitFor(() => expect(router.state.location.pathname).toBe(target));
  });

  // The browser's back button is not unit-testable: the in-memory history of the test app blocks only pushes and
  // replaces, a real history blocks pops too. It is covered in e2e/integration-settings.spec.ts.

  it("Save and leave saves, then navigates", async () => {
    const { router, calls } = await open("/settings/integrations/spoolman/connection");
    await editAddress("https://s.example.invalid");
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Save and leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/integrations/spoolman/labels"));
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.spoolman.url": "https://s.example.invalid" } });
  });

  it("a failed Save and leave stays on the page and keeps the edit", async () => {
    const { router } = await open("/settings/integrations/spoolman/connection", {}, { "PUT /api/v1/settings": () => { throw new Error("offline"); } });
    const { url } = await editAddress("https://s.example.invalid");
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Save and leave" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(router.state.location.pathname).toBe("/settings/integrations/spoolman/connection");
    expect(url).toHaveValue("https://s.example.invalid");
  });

  it("a saved edit is no longer unsaved", async () => {
    await open("/settings/integrations/spoolman/connection");
    const { card } = await editAddress("https://s.example.invalid");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await within(card).findByText("Saved");
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    expect(await screen.findByRole("group", { name: "Label fields" })).toBeVisible();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("the Labels tab guards its own edits", async () => {
    await open("/settings/integrations/spoolman/labels");
    const field = await screen.findByRole("textbox", { name: "Pressure advance field" });
    await userEvent.type(field, "x");
    await userEvent.click(screen.getByRole("link", { name: "Connection" }));
    expect(await dialog()).toBeVisible();
  });

  it("the Grocy label settings guard their edits too", async () => {
    await open("/settings/integrations/grocy/labels");
    await userEvent.click(await screen.findByRole("switch", { name: "Print Grocy's labels" }));
    await userEvent.click(screen.getByRole("link", { name: "Connection" }));
    expect(await dialog()).toBeVisible();
  });
});

const minuteAligned = (minutesAgo: number) => new Date(Math.floor(Date.now() / 60_000) * 60_000 - minutesAgo * 60_000).toISOString();
const STATUS = (state: string, checked_at: string | null = minuteAligned(2)) =>
  ["snipeit", "grocy", "spoolman", "paperless"].map((name) => ({ name, configured: true, state, http_status: 200, checked_at, web_url_set: false }));
const headerOf = (name: string) => within(screen.getByRole("heading", { level: 2, name }).closest("header")!);

describe("the state in the page header", () => {
  // Only `Date` is frozen: a minute that rolls over between building the fixture and rendering it would read "3 min ago".
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-12T10:30:20Z"));
  });
  afterEach(() => vi.useRealTimers());

  it("shows the badge and when the last check was, on every tab", async () => {
    await open("/settings/integrations/spoolman/connection", {}, { "GET /api/v1/settings/integrations/status": STATUS("connected") });
    await screen.findByRole("group", { name: "Spoolman" });
    expect(await headerOf("Spoolman").findByText("Connected")).toBeVisible();
    expect(headerOf("Spoolman").getByText(/Last checked/)).toHaveTextContent("Last checked 2 min ago");
    await userEvent.click(screen.getByRole("link", { name: "Labels" }));
    await screen.findByRole("group", { name: "Label fields" });
    expect(await headerOf("Spoolman").findByText("Connected")).toBeVisible();
    expect(headerOf("Spoolman").getByText(/Last checked/)).toBeVisible();
  });

  it("names a refused sign-in and an integration that was never checked", async () => {
    await open("/settings/integrations/grocy/connection", {}, { "GET /api/v1/settings/integrations/status": STATUS("access_denied", null) });
    expect(await headerOf("Grocy").findByText("Access denied")).toBeVisible();
    expect(headerOf("Grocy").getByText(/Last checked/)).toHaveTextContent("Last checked: none yet");
  });

  it("a save asks for the states again", async () => {
    let states = STATUS("access_denied");
    const { calls } = await open("/settings/integrations/spoolman/connection", {}, { "GET /api/v1/settings/integrations/status": () => states });
    expect(await headerOf("Spoolman").findByText("Access denied")).toBeVisible();
    const before = calls.filter((c) => c.path.endsWith("/integrations/status")).length;
    states = STATUS("connected");
    const card = await screen.findByRole("group", { name: "Spoolman" });
    await userEvent.type(within(card).getByRole("textbox", { name: "Address the hub uses" }), "https://s.example.invalid");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    expect(await headerOf("Spoolman").findByText("Connected")).toBeVisible();
    expect(calls.filter((c) => c.path.endsWith("/integrations/status")).length).toBeGreaterThan(before);
  });

  it("a successful connection test makes the hub check again", async () => {
    const { calls } = await open("/settings/integrations/spoolman/connection", {}, {
      "GET /api/v1/settings/integrations/status": STATUS("not_reachable"),
      "POST /api/v1/settings/integrations/spoolman/test": { ok: true, status: 200, detail: "x", outcome: "connected" },
    });
    expect(await headerOf("Spoolman").findByText("Not reachable")).toBeVisible();
    await userEvent.click(within(await screen.findByRole("group", { name: "Spoolman" })).getByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/integrations/status") && c.search === "?refresh=true")).toBe(true));
  });

  it("a failed connection test does not ask again", async () => {
    const { calls } = await open("/settings/integrations/spoolman/connection", {}, {
      "GET /api/v1/settings/integrations/status": STATUS("not_reachable"),
      "POST /api/v1/settings/integrations/spoolman/test": { ok: false, status: null, detail: "x", outcome: "not_reachable" },
    });
    await headerOf("Spoolman").findByText("Not reachable");
    await userEvent.click(within(await screen.findByRole("group", { name: "Spoolman" })).getByRole("button", { name: "Test connection" }));
    await screen.findByText("Not reachable", { selector: "[role=status] span" });
    expect(calls.some((c) => c.search === "?refresh=true")).toBe(false);
  });
});

describe("the settings admin gate", () => {
  it("a non-admin on a tab address sees the gate, no form and no settings request", async () => {
    const api = mockApi({});
    await renderApp({ path: "/settings/integrations/grocy/labels", session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { level: 1, name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("group")).toBeNull();
    expect(api.calls.filter((c) => c.path.startsWith("/api/v1/settings"))).toEqual([]);
  });
});

describe("a refusal of the hub is shown at the field it names", () => {
  const refuse = (key: string, why: string) => () => respond(422, { detail: { error_code: "invalid_value", error_message: `${key}: ${why}`, keys: [key] } });
  const cases = [
    ["grocy", "Grocy", "url", "Address the hub uses", "must be an http(s) URL"],
    ["grocy", "Grocy", "timeout", "Timeout (seconds)", "must be greater than 0 and at most 300"],
    ["spoolman", "Spoolman", "url", "Address the hub uses", "not a valid URL"],
    ["grocy", "Grocy", "web_url", "Public web address", "a web address has no query or fragment"],
  ] as const;
  it.each(cases)("%s %s: %s", async (app, name, suffix, label, why) => {
    await open(`/settings/integrations/${app}/connection`, {}, { "PUT /api/v1/settings": refuse(`integrations.${app}.${suffix}`, why) });
    const card = await screen.findByRole("group", { name });
    const field = within(card).getByRole("textbox", { name: label });
    await userEvent.type(field, suffix === "timeout" ? "9" : "https://x.example.invalid");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(field).toHaveAccessibleDescription(expect.stringContaining(why)));
    expect(field).toBeInvalid();
  });
});
