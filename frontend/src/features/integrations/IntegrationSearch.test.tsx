// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO_KEY, SESSION_KEY } from "../../app/session";
import { initI18n } from "../../i18n";
import { INFO, SIGNED_IN, widenAppWaits } from "../../test-utils";
import type { LookupApp } from "../lookup/cart";
import { reloadRecent } from "../lookup/recent";
import { mockApi, respond, seedCart, storedCart } from "../test-api";
import { IntegrationSearch } from "./IntegrationSearch";

widenAppWaits();

beforeEach(() => {
  localStorage.clear();
  seedCart();
  reloadRecent();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const hit = (id: string, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  kind: "asset",
  image: true,
  detail: "Dell Latitude 5440",
  location: "Office · Desk 4",
  url: null,
  facts: [
    { key: "tag", label: "Asset tag", value: id, kind: "text", person: false },
    { key: "model", label: "Model", value: "Dell Latitude 5440", kind: "text", person: false },
    { key: "serial", label: "Serial", value: "SN 7XK2Q93", kind: "text", person: false },
    { key: "status", label: "Status", value: "Deployed", kind: "badge", person: false },
    { key: "location", label: "Location", value: "Office · Desk 4", kind: "text", person: false },
  ],
  ...over,
});

const HITS = [
  hit("AT-0107", "Laptop, 14 in"),
  hit("AT-0113", "Monitor, 27 in", { image: false }),
  hit("AT-0121", "Docking station"),
];
const PRECISION = [hit("AT-0200", "Precision 5680")];
const page = (items: unknown[], total = items.length) => ({ app: "snipeit", items, page: 1, page_size: 25, total, truncated: false });

interface Options {
  app?: LookupApp;
  initialQuery?: string;
  routes?: Record<string, unknown>;
  searchable?: boolean;
  session?: typeof SIGNED_IN;
}

async function renderSearch(o: Options = {}) {
  await initI18n("en");
  const api = mockApi({ "GET /api/v1/lookup/snipeit": (_init: RequestInit, url: URL) => {
      const q = url.searchParams.get("q") ?? "";
      return /dell/i.test(q) ? page(HITS) : /precision/i.test(q) ? page(PRECISION) : page([]);
    }, ...o.routes });
  const root = createRootRoute({ component: () => (<><button type="button">outside</button><IntegrationSearch app={o.app ?? "snipeit"} {...(o.searchable === false ? { searchable: false } : { hint: "Type at least 2 characters. An asset tag, number or label link opens that item directly." })} {...(o.initialQuery ? { initialQuery: o.initialQuery } : {})} /></>) });
  const item = createRoute({ getParentRoute: () => root, path: "/lookup/$app/$id", component: () => <p>item view</p> });
  const router = createRouter({ routeTree: root.addChildren([item]), history: createMemoryHistory({ initialEntries: ["/"] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(INFO_KEY, INFO);
  client.setQueryData(SESSION_KEY, o.session ?? SIGNED_IN);
  render(
    <QueryClientProvider client={client}>
      <I18nProvider i18n={i18n}>
        <RouterProvider router={router} />
      </I18nProvider>
    </QueryClientProvider>,
  );
  await act(async () => {
    await router.load();
  });
  return { ...api, router };
}

const field = () => screen.getByRole("searchbox", { name: "Search or enter an ID" });
const hits = async () => within(await screen.findByRole("list", { name: "Snipe-IT results" })).getAllByRole("listitem");
const isActive = (row: HTMLElement) => within(row).getByRole("link").getAttribute("aria-current") === "true";

describe("IntegrationSearch", () => {
  it("an ID-looking input opens the item directly", async () => {
    const { router, calls } = await renderSearch();
    await userEvent.type(field(), "AT-0042{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0042");
    // No list was asked for: the text is an ID, not a search.
    expect(calls.some((c) => c.path === "/api/v1/lookup/snipeit")).toBe(false);
  });

  it("a printed label link names its own app", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "https://hub.example.invalid/asset/AT-0042{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0042");
  });

  it("typing Dell shows hits with kind, decision line and thumbnail", async () => {
    const { calls } = await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    expect(rows).toHaveLength(3);
    const first = rows[0]!;
    expect(within(first).getByText("Laptop, 14 in")).toBeVisible();
    expect(within(first).getByText("Asset")).toBeVisible();
    // The tag is set in mono like the mockup; model and serial follow in the text face.
    expect(within(first).getByText("AT-0107").tagName).toBe("CODE");
    expect(within(first).getByText("AT-0107").parentElement!.parentElement).toHaveTextContent("AT-0107 · Dell Latitude 5440 · SN 7XK2Q93");
    expect(within(first).getByText("Deployed")).toBeVisible();
    expect(within(first).getByText("Office · Desk 4")).toBeVisible();
    expect(first.querySelector("img")).toHaveAttribute("src", "/api/v1/lookup/snipeit/AT-0107/image?size=thumb");
    expect(screen.getByText("3 results for “Dell”")).toBeVisible();
    // Typing is debounced: one request for the whole word.
    expect(calls.filter((c) => c.path === "/api/v1/lookup/snipeit")).toHaveLength(1);
  });

  it("Enter opens the first hit, which is active from the start", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    expect(isActive(rows[0]!)).toBe(true);
    expect(field()).toHaveAttribute("aria-activedescendant", within(rows[0]!).getByRole("link").id);
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0107");
  });

  it("arrow keys move the active hit and Enter opens it", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    await userEvent.keyboard("{ArrowDown}");
    expect(isActive(rows[1]!)).toBe(true);
    expect(isActive(rows[0]!)).toBe(false);
    await userEvent.keyboard("{ArrowDown}{ArrowDown}");
    expect(isActive(rows[0]!)).toBe(true); // wraps
    await userEvent.keyboard("{ArrowUp}");
    expect(isActive(rows[2]!)).toBe(true);
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0121");
  });

  it("no results shows the neutral panel", async () => {
    await renderSearch();
    await userEvent.type(field(), "dlel");
    const panel = await screen.findByRole("heading", { name: "No results for “dlel”" });
    expect(panel).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("an upstream error shows a calm message and Search again", async () => {
    let fail = true;
    const { calls } = await renderSearch({
      routes: { "GET /api/v1/lookup/snipeit": () => (fail ? respond(502, { error_code: "app-lookup-failed" }) : page(HITS)) },
    });
    await userEvent.type(field(), "Dell");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Snipe-IT could not be reached.");
    // The query text is not echoed, and nothing claims "not found".
    expect(alert).not.toHaveTextContent("Dell");
    expect(screen.queryByText(/No results/)).toBeNull();
    fail = false;
    const before = calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Search again" }));
    expect((await hits()).length).toBe(3);
    expect(calls.length).toBeGreaterThan(before);
  });

  it.each([
    ["the hub itself does not answer", () => Promise.reject(new TypeError("Failed to fetch")), "The server cannot be reached.", "Check your network, then search again."],
    ["the app is not set up", () => respond(503, { error_code: "integration_not_configured" }), "Snipe-IT is not set up.", "Ask an admin to set it up."],
    ["the hub fails on its own", () => respond(500, { error_code: "internal_error" }), "The search could not be completed.", "Try again in a moment."],
  ])("names the real cause when %s", async (_name, answer, headline, way) => {
    await renderSearch({ session: { ...SIGNED_IN, scope: "print" }, routes: { "GET /api/v1/lookup/snipeit": answer } });
    await userEvent.type(field(), "Dell");
    const alert = await screen.findByRole("alert", undefined, { timeout: 12_000 });
    expect(alert).toHaveTextContent(headline);
    expect(alert).toHaveTextContent(way);
    expect(alert).not.toHaveTextContent("Snipe-IT could not be reached.");
    expect(alert).not.toHaveTextContent("Check the connection in Settings");
  });

  it("sends only an admin to the settings when the app does not answer", async () => {
    await renderSearch({ session: { ...SIGNED_IN, scope: "print" }, routes: { "GET /api/v1/lookup/snipeit": () => respond(502, { error_code: "integration_lookup_failed" }) } });
    await userEvent.type(field(), "Dell");
    const alert = await screen.findByRole("alert", undefined, { timeout: 12_000 });
    expect(alert).toHaveTextContent("Snipe-IT could not be reached.");
    expect(alert).toHaveTextContent("Ask an admin to check the connection.");
    expect(alert).not.toHaveTextContent("in Settings");
  });

  it("the add button shows the words the app uses elsewhere and its name contains them", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    const add = within((await hits())[0]!).getByRole("button", { name: "Add to print inbox: Laptop, 14 in" });
    expect(within(add).getByText("Add to print inbox")).toBeInTheDocument();
    expect(screen.queryByText("Add to inbox")).toBeNull();
  });

  it("Enter right after a new text never opens a hit of the old text", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    await userEvent.clear(field());
    await userEvent.type(field(), "Precision{Enter}");
    // The list on screen still belongs to "Dell": nothing opens, and the page says it is waiting.
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByText("Searching…")).toBeVisible();
    // The first hit of the new text opens as soon as it arrives.
    await waitFor(() => expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0200"));
  });

  it("Enter on a text that has no hits opens nothing and says so once the search is back", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "dlel{Enter}");
    expect(await screen.findByRole("heading", { name: "No results for “dlel”" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/");
  });

  it("typing after Enter cancels the wait", async () => {
    const { router } = await renderSearch();
    await userEvent.type(field(), "Precision{Enter}");
    await userEvent.type(field(), "x");
    await new Promise((r) => setTimeout(r, 700));
    expect(router.state.location.pathname).toBe("/");
  });

  it("a live region names the active hit and follows the arrows", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    const live = screen.getByText("Laptop, 14 in, 1 of 3");
    expect(live.closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByText("Monitor, 27 in, 2 of 3")).toBeInTheDocument();
    expect(screen.queryByText("Laptop, 14 in, 1 of 3")).toBeNull();
  });

  it("an app that cannot search takes any text as an ID", async () => {
    await initI18n("en");
    const { router, calls } = await renderSearch({ searchable: false });
    await userEvent.type(field(), "Dell{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/Dell");
    expect(calls.some((c) => c.path === "/api/v1/lookup/snipeit")).toBe(false);
    expect(field()).toHaveAccessibleDescription("An ID opens that item directly.");
  });

  it("add to inbox posts the hit id and keeps focus", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    const add = within(rows[0]!).getByRole("button", { name: "Add to print inbox: Laptop, 14 in" });
    await userEvent.click(add);
    expect(await screen.findByText("Added Laptop, 14 in to the print inbox.")).toBeVisible();
    expect((storedCart() as { app: string; id: string }[]).map((i) => `${i.app}:${i.id}`)).toEqual(["snipeit:AT-0107"]);
    expect(add).toHaveFocus();
    // The list stays and the item view was not opened.
    expect(screen.queryByText("item view")).toBeNull();
    expect(await hits()).toHaveLength(3);
  });

  it("a failed add says so and changes nothing else", async () => {
    await renderSearch({ routes: { "POST /api/v1/inbox/items": () => respond(409, { error_code: "inbox_full" }) } });
    await userEvent.type(field(), "Dell");
    await userEvent.click(within((await hits())[0]!).getByRole("button", { name: /^Add to print inbox: Laptop/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The print inbox is full.");
  });

  it("a hit without image shows the placeholder", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    expect(within(rows[1]!).getByTestId("item-image-placeholder")).toBeInTheDocument();
    expect(rows[1]!.querySelector("img")).toBeNull();
  });

  it("closes the hits when the field loses focus and shows them again on return", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    await userEvent.click(screen.getByRole("button", { name: "outside" })); // away from the whole search
    await waitFor(() => expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull());
    expect(field()).toHaveValue("Dell");
    field().focus();
    expect(await hits()).toHaveLength(3);
  });

  it("a press on a hit keeps the list open (the field is not blurred by it)", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    const rows = await hits();
    await userEvent.click(within(rows[0]!).getByRole("button", { name: /^Add to print inbox: Laptop/ }));
    expect(await hits()).toHaveLength(3);
  });

  it("the clear button empties the field, drops the hits and returns the focus", async () => {
    await renderSearch();
    expect(screen.queryByRole("button", { name: "Clear the search" })).toBeNull();
    await userEvent.type(field(), "Dell");
    await hits();
    await userEvent.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(field()).toHaveValue("");
    expect(field()).toHaveFocus();
    expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Clear the search" })).toBeNull();
  });

  it("the clear button reached by keyboard also hands the focus back to the field", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Clear the search" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(field()).toHaveValue("");
    expect(field()).toHaveFocus();
  });

  it("Escape closes the hits and a second Escape empties the field", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull();
    expect(field()).toHaveValue("Dell");
    await userEvent.keyboard("{Escape}");
    expect(field()).toHaveValue("");
  });

  it("initialQuery seeds the field and runs the search", async () => {
    const { calls } = await renderSearch({ initialQuery: "Dell" });
    expect(field()).toHaveValue("Dell");
    expect(await hits()).toHaveLength(3);
    expect(calls.some((c) => new URLSearchParams(c.search).get("q") === "Dell")).toBe(true);
  });

  it("one character is not searched", async () => {
    const { calls } = await renderSearch();
    await userEvent.type(field(), "D");
    await new Promise((r) => setTimeout(r, 400));
    expect(calls.some((c) => c.path === "/api/v1/lookup/snipeit")).toBe(false);
    expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull();
  });

  it("says when it shows only the first hits of many, without a list to lead to", async () => {
    await renderSearch({ routes: { "GET /api/v1/lookup/snipeit": () => page(HITS, 120) } });
    await userEvent.type(field(), "Dell");
    await hits();
    expect(screen.getByText("Only the first 3 are shown here.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("says nothing about a cut when every hit is shown", async () => {
    await renderSearch();
    await userEvent.type(field(), "Dell");
    await hits();
    expect(screen.queryByText(/Only the first/)).toBeNull();
  });

  it("an app that does not count its matches says a lower bound", async () => {
    await renderSearch({ app: "kept", routes: { "GET /api/v1/lookup/kept": () => page(HITS, 4) } });
    await userEvent.type(field(), "Dell");
    await screen.findByRole("list", { name: "Kept results" });
    expect(screen.getByText("4+ results for “Dell”")).toBeVisible();
  });

  it("says when the search read only a part of the items, without saying which part", async () => {
    await renderSearch({ routes: { "GET /api/v1/lookup/snipeit": () => ({ ...page(HITS), truncated: true }) } });
    await userEvent.type(field(), "Dell");
    await hits();
    // Grocy reads by name and Snipe-IT can read locations first: "the newest" would be untrue for them.
    expect(screen.getByText("Only a part of the items was searched. To open one that is missing here, enter its ID.")).toBeVisible();
    expect(screen.queryByText(/newest/)).toBeNull();
  });
});
