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
import { INFO, renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { reloadRecent } from "../lookup/recent";
import { mockApi, PRINTER_A, seedCart } from "../test-api";
import { useState } from "react";
import { AllResults } from "./AllResults";

widenAppWaits();
// A wait that fails says what it waited for only when the test outlives it.
vi.setConfig({ testTimeout: 20_000 });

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
  image: false,
  detail: null,
  location: null,
  url: null,
  facts: [{ key: "tag", label: "Asset tag", value: id, kind: "text", person: false }],
  ...over,
});
const group = (app: string, display_name: string, hits: ReturnType<typeof hit>[], over: Record<string, unknown> = {}) => ({
  app,
  display_name,
  hits,
  total: hits.length,
  more: false,
  status: "ok",
  ...over,
});
const answer = (groups: ReturnType<typeof group>[], exact: (ReturnType<typeof hit> & { app: string })[] = []) => ({
  groups,
  exact,
  query_is_exact_id: exact.length > 0,
});

const SNIPE = group("snipeit", "Snipe-IT", [hit("AT-0188", "Teal USB-C cable, 2 m")]);
const GROCY = group("grocy", "Grocy", [hit("12", "Tea towel, teal", { kind: "product" }), hit("14", "Teal tea blend", { kind: "product" })]);
const SPOOLMAN = group("spoolman", "Spoolman", [hit("41", "PETG Teal 1.75 mm", { kind: "spool" })], { total: 12 });
/** A fact as a plugin sends it. */
const fact = (key: string, label: string, value: string, kind = "text") => ({ key, label, value, kind, person: false });
// The shapes the Kept plugin builds: a container and a place, each with its place as `location` and as the fact `place_path`.
const KEPT_BOX = hit("BOX-031-002", "Teal storage box", { kind: "container", location: "Cellar › Rack 2", facts: [fact("place_path", "Where", "Cellar › Rack 2"), fact("tags", "Tags", "textiles")] });
const KEPT_PLACE = hit("place:1", "Teal shelf", { kind: "place", location: "Cellar", facts: [fact("place_kind", "Kind", "shelf"), fact("place_path", "Where", "Cellar")] });
const KEPT = group("kept", "Kept", [KEPT_BOX], { total: 1, more: true });
const FAILED_GROCY = group("grocy", "Grocy", [], { status: "timeout" });

interface Options {
  query?: string;
  onHits?: (report: { items: { app: string; id: string }[]; fresh: boolean }) => void;
  routes?: Record<string, unknown>;
  language?: "en" | "de";
  scope?: "admin" | "print";
  /** Kept is a lookup app too: without it the hits of its group get no rows. */
  withKept?: boolean;
}

async function renderAll(o: Options = {}) {
  await initI18n(o.language ?? "en");
  const api = mockApi({ ...o.routes });
  const onNavigate = vi.fn();
  let setQuery: (query: string) => void = () => undefined;
  const Host = () => {
    const [query, set] = useState(o.query ?? "teal");
    setQuery = set;
    return <AllResults query={query} onNavigate={onNavigate} {...(o.onHits ? { onHits: o.onHits } : {})} />;
  };
  const root = createRootRoute({ component: Host });
  const item = createRoute({ getParentRoute: () => root, path: "/lookup/$app/$id", component: () => <p>item view</p> });
  const list = createRoute({ getParentRoute: () => root, path: "/integrations/$app", component: () => <p>integration page</p> });
  const router = createRouter({ routeTree: root.addChildren([item, list]), history: createMemoryHistory({ initialEntries: ["/"] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const kept = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: true, asn: false, label_defaults: true };
  client.setQueryData(INFO_KEY, o.withKept ? { ...INFO, integrations: [...INFO.integrations, kept] } : INFO);
  client.setQueryData(SESSION_KEY, { ...SIGNED_IN, scope: o.scope ?? "admin" });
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
  return { ...api, router, onNavigate, setQuery: (query: string) => act(async () => setQuery(query)) };
}

const SEARCH = "GET /api/v1/lookup/search";
const groupBox = (name: string) => screen.getByRole("region", { name });
const summary = () => screen.getByTestId("all-results-summary");

describe("AllResults", () => {
  it("groups show their honest counts", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, GROCY, SPOOLMAN, KEPT]) } });
    expect(await screen.findByRole("region", { name: "Snipe-IT" })).toBeVisible();
    expect(within(groupBox("Snipe-IT")).getByText("1 result")).toBeVisible();
    expect(within(groupBox("Grocy")).getByText("2 results")).toBeVisible();
    // The total of the integration, not the number of rows shown.
    expect(within(groupBox("Spoolman")).getByText("12 results")).toBeVisible();
    expect(within(groupBox("Spoolman")).getByRole("link", { name: "Show all 12" })).toBeVisible();
    // Kept does not count: a lower bound is never written as an exact number.
    expect(within(groupBox("Kept")).getByText("1+ results")).toBeVisible();
    expect(within(groupBox("Kept")).queryByText("1 result")).toBeNull();
    expect(within(groupBox("Kept")).getByRole("link", { name: "Show all 1+" })).toBeVisible();
    expect(summary()).toHaveTextContent("16+ results in 4 integrations");
    // A group that shows everything it found has nothing to open.
    expect(within(groupBox("Snipe-IT")).queryByRole("link", { name: /Show all/ })).toBeNull();
  });

  it("an exact match is listed first and not repeated in its group", async () => {
    const exact = { app: "snipeit", ...hit("AT-0107", "Laptop, 14 in") };
    const snipe = group("snipeit", "Snipe-IT", [hit("AT-0108", "Laptop dock")]);
    await renderAll({ query: "AT-0107", routes: { [SEARCH]: answer([snipe, GROCY], [exact]) } });
    const section = await screen.findByRole("region", { name: "Exact match" });
    expect(within(section).getByText("Laptop, 14 in")).toBeVisible();
    // Which integration it is from, and that it is the exact one.
    expect(within(section).getByText("Asset · Snipe-IT")).toBeVisible();
    expect(within(section).getByText("AT-0107").tagName).toBe("CODE");
    const names = screen.getAllByRole("listitem").map((row) => row.textContent ?? "");
    expect(names[0]).toContain("Laptop, 14 in");
    expect(screen.getAllByText("Laptop, 14 in")).toHaveLength(1);
    expect(within(groupBox("Snipe-IT")).getByText("Laptop dock")).toBeVisible();
    expect(summary()).toHaveTextContent("1 exact match · 3 more results");
  });

  it("an exact match that a group still lists is shown once, in the exact section", async () => {
    const exact = { app: "snipeit", ...hit("AT-0107", "Laptop, 14 in") };
    const snipe = group("snipeit", "Snipe-IT", [hit("AT-0107", "Laptop, 14 in"), hit("AT-0108", "Laptop dock")], { total: 2 });
    await renderAll({ query: "AT-0107", routes: { [SEARCH]: answer([snipe], [exact]) } });
    await screen.findByRole("region", { name: "Exact match" });
    expect(screen.getAllByText("Laptop, 14 in")).toHaveLength(1);
    expect(within(groupBox("Snipe-IT")).getByText("1 result")).toBeVisible();
  });

  it("two exact matches are both shown", async () => {
    const one = { app: "grocy", ...hit("12", "Tea towel, teal", { kind: "product" }) };
    const two = { app: "spoolman", ...hit("12", "PETG Teal 1.75 mm", { kind: "spool" }) };
    await renderAll({ query: "12", routes: { [SEARCH]: answer([group("grocy", "Grocy", []), group("spoolman", "Spoolman", [])], [one, two]) } });
    const section = await screen.findByRole("region", { name: "Exact match" });
    expect(within(section).getAllByRole("listitem")).toHaveLength(2);
    expect(within(section).getByText("Product · Grocy")).toBeVisible();
    expect(within(section).getByText("Spool · Spoolman")).toBeVisible();
    expect(summary()).toHaveTextContent("2 exact matches");
    // Groups without anything left stay out.
    expect(screen.queryByRole("region", { name: "Grocy" })).toBeNull();
  });

  it("a timed-out group shows the notice and the others stay", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, FAILED_GROCY, SPOOLMAN]) } });
    const notice = await screen.findByRole("note");
    expect(notice).toHaveTextContent("Grocy did not answer in time.");
    expect(notice).toHaveTextContent("The other integrations are shown.");
    expect(within(notice).getByRole("button", { name: "Search Grocy again" })).toBeVisible();
    expect(within(groupBox("Snipe-IT")).getByText("Teal USB-C cable, 2 m")).toBeVisible();
    expect(within(groupBox("Spoolman")).getByText("PETG Teal 1.75 mm")).toBeVisible();
    // The failed group says it was not searched; that is not "no results".
    expect(within(groupBox("Grocy")).getByText("no answer")).toBeVisible();
    expect(within(groupBox("Grocy")).getByText("Not searched this time. This is not “no results”.")).toBeVisible();
    expect(summary()).toHaveTextContent("13 results in 2 of 3 integrations");
  });

  it("a timed-out group lists the hits it had found, marked as partial", async () => {
    const slow = group("grocy", "Grocy", [hit("12", "Tea towel, teal", { kind: "product" })], { status: "timeout" });
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, slow]) } });
    const box = await screen.findByRole("region", { name: "Grocy" });
    expect(within(box).getByText("partial")).toBeVisible();
    expect(within(box).getByText("Tea towel, teal")).toBeVisible();
    expect(within(box).getByText("Only the hits found so far are shown. This is not everything.")).toBeVisible();
    expect(within(box).queryByText("Not searched this time. This is not “no results”.")).toBeNull();
    expect(screen.getByRole("note")).toHaveTextContent("Grocy did not answer in time.");
  });

  it("an unreachable group and one with an error each say what happened", async () => {
    await renderAll({
      routes: { [SEARCH]: answer([SNIPE, group("grocy", "Grocy", [], { status: "unreachable" }), group("spoolman", "Spoolman", [], { status: "error" })]) },
    });
    const notices = await screen.findAllByRole("note");
    expect(notices.map((n) => n.textContent)).toEqual([
      expect.stringContaining("Grocy could not be reached."),
      expect.stringContaining("Spoolman answered with an error."),
    ]);
  });

  it("all groups failed says so", async () => {
    const down = (app: string, name: string) => group(app, name, [], { status: "unreachable" });
    await renderAll({ routes: { [SEARCH]: answer([down("snipeit", "Snipe-IT"), down("grocy", "Grocy")]) } });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No integration answered.");
    expect(alert).toHaveTextContent("Nothing was searched this time.");
    expect(within(alert).getByRole("link", { name: /Open Settings/ })).toHaveAttribute("href", "/settings/integrations");
    expect(summary()).toHaveTextContent("No integration answered");
    expect(screen.queryByRole("region")).toBeNull();
  });

  it("nothing found says which integrations were asked", async () => {
    await renderAll({ query: "zqx", routes: { [SEARCH]: answer([group("snipeit", "Snipe-IT", []), group("grocy", "Grocy", [])]) } });
    expect(await screen.findByRole("heading", { name: "No results for “zqx”" })).toBeVisible();
    expect(screen.getByText(/Nothing in Snipe-IT and Grocy\./)).toBeVisible();
    expect(summary()).toHaveTextContent("No results in 2 integrations");
  });

  it("sends only an admin to the settings when no integration answered; anyone else is told to ask one", async () => {
    const down = (app: string, name: string) => group(app, name, [], { status: "unreachable" });
    await renderAll({ scope: "print", routes: { [SEARCH]: answer([down("snipeit", "Snipe-IT"), down("grocy", "Grocy")]) } });
    const alert = await screen.findByRole("alert");
    expect(within(alert).queryByRole("link", { name: /Open Settings/ })).toBeNull();
    expect(alert).toHaveTextContent("Ask an admin to check the integrations.");
    expect(within(alert).getByRole("button", { name: "Search again" })).toBeVisible();
  });

  it("joins the names of the integrations in the language of the app, not of the browser", async () => {
    await renderAll({ language: "de", query: "zqx", routes: { [SEARCH]: answer([group("snipeit", "Snipe-IT", []), group("grocy", "Grocy", [])]) } });
    expect(await screen.findByText(/Snipe-IT und Grocy/)).toBeVisible();
    // The word the rest of the app uses for an asset tag.
    expect(screen.getByText(/Snipe-IT und Grocy/)).toHaveTextContent("oder eine Inventarnummer.");
  });

  it("says a Kept hit's place once and names what a container and a place are", async () => {
    await renderAll({ language: "de", withKept: true, routes: { [SEARCH]: answer([group("kept", "Kept", [KEPT_BOX, KEPT_PLACE])]) } });
    const [box, place] = await screen.findAllByRole("listitem");
    expect(box!.textContent!.split("Cellar › Rack 2")).toHaveLength(2);
    expect(within(box!).getByText("Kiste")).toBeVisible();
    expect(within(box!).getByText("textiles")).toBeVisible();
    expect(place!.textContent!.split("Cellar")).toHaveLength(2);
    expect(place).toHaveTextContent("Regal");
    // Neither Kept's raw word nor its English label.
    expect(place).not.toHaveTextContent("Kind:");
  });

  it("labels the facts of a hit in the language of the app", async () => {
    const towel = hit("12", "Tea towel", { kind: "product", facts: [fact("stock", "Stock", "3 Stück", "quantity")] });
    const spool = hit("41", "PETG", { kind: "spool", facts: [fact("remaining", "Remaining", "850 g", "quantity")] });
    const shelf = hit("7", "Store room", { kind: "location", facts: [fact("asset_count", "Assets", "3", "quantity")] });
    await renderAll({ language: "de", routes: { [SEARCH]: answer([group("grocy", "Grocy", [towel]), group("spoolman", "Spoolman", [spool]), group("snipeit", "Snipe-IT", [shelf])]) } });
    expect(await screen.findByText("Bestand: 3 Stück")).toBeVisible();
    expect(screen.getByText("Restmenge: 850 g")).toBeVisible();
    expect(screen.getByText("Assets: 3")).toBeVisible();
    expect(screen.queryByText(/Stock:|Remaining:/)).toBeNull();
  });

  it("asks nothing for a text of one character and says nothing", async () => {
    const { calls } = await renderAll({ query: "t", routes: { [SEARCH]: answer([SNIPE]) } });
    expect(screen.queryByTestId("all-results-summary")).toBeNull();
    expect(calls).toHaveLength(0);
  });

  it("while it waits it shows one placeholder per integration", async () => {
    let release: (value: unknown) => void = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    await renderAll({ routes: { [SEARCH]: () => gate.then(() => answer([SNIPE])) } });
    expect(await screen.findByTestId("all-results-summary")).toHaveTextContent("Searching 3 integrations…");
    expect(screen.getAllByTestId("all-results-placeholder")).toHaveLength(3);
    release(null);
    expect(await screen.findByRole("region", { name: "Snipe-IT" })).toBeVisible();
  });

  it("Search again re-runs only the failed group", async () => {
    const { calls } = await renderAll({
      routes: {
        [SEARCH]: (_init: RequestInit, url: URL) =>
          url.searchParams.get("apps") === "grocy" ? answer([GROCY]) : answer([SNIPE, FAILED_GROCY, SPOOLMAN]),
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Search Grocy again" }));
    expect(await within(await screen.findByRole("region", { name: "Grocy" })).findByText("Tea towel, teal")).toBeVisible();
    const again = calls.filter((c) => new URLSearchParams(c.search).get("apps") !== null);
    expect(again).toHaveLength(1);
    expect(new URLSearchParams(again[0]!.search).get("apps")).toBe("grocy");
    expect(new URLSearchParams(again[0]!.search).get("q")).toBe("teal");
    // The others were not asked again and keep their place: Snipe-IT, Grocy, Spoolman.
    expect(calls.filter((c) => c.path === "/api/v1/lookup/search")).toHaveLength(2);
    expect(screen.getAllByRole("region").map((r) => r.getAttribute("aria-label"))).toEqual(["Snipe-IT", "Grocy", "Spoolman"]);
    expect(screen.queryByRole("note")).toBeNull();
    expect(summary()).toHaveTextContent("15 results in 3 integrations");
  });

  it("Search again that fails again keeps the notice and says so", async () => {
    await renderAll({
      routes: { [SEARCH]: (_init: RequestInit, url: URL) => (url.searchParams.get("apps") === "grocy" ? new Response("{}", { status: 500 }) : answer([SNIPE, FAILED_GROCY])) },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Search Grocy again" }));
    expect(await screen.findByText("It did not work this time. Try again in a moment.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Search Grocy again" })).toBeEnabled();
    expect(within(groupBox("Snipe-IT")).getByText("Teal USB-C cable, 2 m")).toBeVisible();
  });

  it("a hit opens its item, a click tells the search to close", async () => {
    const { router, onNavigate } = await renderAll({ routes: { [SEARCH]: answer([SNIPE]) } });
    await userEvent.click(await screen.findByRole("link", { name: /Teal USB-C cable/ }));
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0188");
    expect(onNavigate).toHaveBeenCalledTimes(1);
  });

  it("Add to print inbox puts the hit into the inbox and says so", async () => {
    const { calls } = await renderAll({
      routes: { [SEARCH]: answer([SNIPE]), "POST /api/v1/inbox/items": () => ({ id: "x" }) },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Add to print inbox: Teal USB-C cable, 2 m" }));
    expect(await screen.findByText(/Added Teal USB-C cable, 2 m to the print inbox\./)).toBeVisible();
    expect(calls.some((c) => c.method === "POST" && c.path.startsWith("/api/v1/inbox"))).toBe(true);
  });
});

describe("search across integrations in the top bar", () => {
  const SPOOL_PAGE = { app: "spoolman", items: [hit("41", "PETG Teal 1.75 mm", { kind: "spool" })], page: 1, page_size: 25, total: 12, truncated: false };
  const topField = () => screen.getByRole("combobox", { name: "Search" });
  const dialog = () => screen.findByRole("dialog", { name: "Search" });
  const dialogField = async () => within(await dialog()).getByRole("combobox", { name: "Search" });

  it("Enter on the suggestion in the top-bar field opens the dialog with the text carried over", async () => {
    mockApi({ [SEARCH]: answer([SPOOLMAN]), "GET /api/v1/printers": [] });
    await renderApp({ path: "/" });
    await userEvent.type(topField(), "tea");
    // The top bar offers it as its first suggestion; Enter takes it.
    expect(await screen.findByRole("option", { name: "Search all integrations for tea" })).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Enter}");
    const field = await dialogField();
    expect(field).toHaveValue("tea");
    expect(field).toHaveFocus();
    // The dialog has its own Close button; the text goes on in the dialog's field.
    await userEvent.type(field, "l");
    expect(field).toHaveValue("teal");
    expect(await within(await dialog()).findByRole("region", { name: "Spoolman" })).toBeVisible();
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("the dialog shows the keys it answers to", async () => {
    mockApi({ [SEARCH]: answer([SPOOLMAN]), "GET /api/v1/printers": [] });
    await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    const box = await dialog();
    expect(within(box).getByText(/move/)).toBeVisible();
    expect(within(box).getByText(/open/)).toBeVisible();
  });

  it("Show all N tells the page when an exact match of that integration stands apart", async () => {
    const exact = { app: "spoolman", ...hit("7", "PETG Teal 2.85 mm", { kind: "spool" }) };
    await renderAll({ routes: { [SEARCH]: answer([SPOOLMAN], [exact]) } });
    expect(await screen.findByRole("link", { name: "Show all 12" })).toHaveAttribute("href", "/integrations/spoolman?q=teal&exact=true");
  });

  it("Show all N opens the integration page with the query in the list's filter", async () => {
    mockApi({ [SEARCH]: answer([SPOOLMAN]), "GET /api/v1/lookup/spoolman": SPOOL_PAGE, "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    await userEvent.click(await within(await dialog()).findByRole("link", { name: "Show all 12" }));
    expect(router.state.location.pathname).toBe("/integrations/spoolman");
    expect(router.state.location.search).toEqual({ q: "teal" });
    expect(screen.queryByRole("dialog")).toBeNull();
    // The list of the page holds the text and pages through every match; the search field above stays empty.
    expect(await screen.findByRole("searchbox", { name: "Filter this list" })).toHaveValue("teal");
    expect(screen.getByRole("searchbox", { name: "Search or enter an ID" })).toHaveValue("");
    expect(await screen.findByRole("list", { name: "All spools" })).toBeVisible();
  });

  it("the arrow keys move over the hits and Enter opens the focused one", async () => {
    mockApi({ [SEARCH]: answer([SNIPE, GROCY]), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    const box = await dialog();
    const field = within(box).getByRole("combobox", { name: "Search" });
    await within(box).findByRole("region", { name: "Grocy" });
    const links = () => within(box).getAllByRole("link", { name: /Teal|Tea / });
    // The first hit is the active one, and the field says which (aria-activedescendant).
    expect(links()[0]).toHaveAttribute("aria-current", "true");
    expect(field).toHaveAttribute("aria-activedescendant", links()[0]!.id);
    await userEvent.keyboard("{ArrowDown}");
    expect(links()[1]).toHaveAttribute("aria-current", "true");
    expect(field).toHaveAttribute("aria-activedescendant", links()[1]!.id);
    await userEvent.keyboard("{ArrowDown}{ArrowDown}");
    expect(links()[0]).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("{ArrowUp}");
    expect(links()[2]).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/grocy/14");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("Enter on a plain name opens the first result of the search across integrations", async () => {
    mockApi({ [SEARCH]: answer([SNIPE, GROCY]), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    await within(await dialog()).findByRole("region", { name: "Snipe-IT" });
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0188");
  });

  it("Enter before the answer is here opens the first hit of that very text when it arrives", async () => {
    let release: (value: unknown) => void = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    mockApi({ [SEARCH]: () => gate.then(() => answer([SNIPE, GROCY])), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    await dialog();
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/");
    release(null);
    await vi.waitFor(() => expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0188"));
  });

  it("in the dialog the first hit, not a printer, is active for a name", async () => {
    mockApi({ [SEARCH]: answer([SNIPE]), "GET /api/v1/printers": [PRINTER_A] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "workshop");
    await screen.findByRole("option", { name: /Search all integrations for workshop/ });
    await userEvent.keyboard("{Enter}");
    const box = await dialog();
    // The printer is listed (suggestions come first) but the first hit is the entry the keys start on.
    expect(await within(box).findByRole("option", { name: /Workshop PT-P750W/ })).toHaveAttribute("aria-selected", "false");
    const link = await within(box).findByRole("link", { name: /Teal USB-C cable/ });
    expect(link).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0188");
  });

  it("Enter on a name before the answer is here does not open a printer that matches too: it waits and opens the first hit", async () => {
    let release: (value: unknown) => void = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    mockApi({ [SEARCH]: () => gate.then(() => answer([SNIPE])), "GET /api/v1/printers": [PRINTER_A] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "workshop");
    await screen.findByRole("option", { name: /Search all integrations for workshop/ });
    await userEvent.keyboard("{Enter}");
    const box = await dialog();
    expect(await within(box).findByRole("option", { name: /Workshop PT-P750W/ })).toBeVisible();
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/");
    release(null);
    await vi.waitFor(() => expect(router.state.location.pathname).toBe("/lookup/snipeit/AT-0188"));
  });

  it("Enter on a name whose answer has no hits still opens the printer that matches", async () => {
    mockApi({ [SEARCH]: answer([group("snipeit", "Snipe-IT", [])]), "GET /api/v1/printers": [PRINTER_A] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "workshop");
    await screen.findByRole("option", { name: /Search all integrations for workshop/ });
    await userEvent.keyboard("{Enter}");
    const box = await dialog();
    expect(await within(box).findByRole("option", { name: /Workshop PT-P750W/ })).toBeVisible();
    // The answer is in (no hits): the printer is the first suggestion again and Enter opens it.
    await within(box).findByText(/No results for/);
    await userEvent.keyboard("{Enter}");
    await vi.waitFor(() => expect(router.state.location.pathname).not.toBe("/"));
    expect(router.state.location.pathname).not.toMatch(/^\/lookup\//);
  });

  it("an Enter that waited is forgotten when the text changes: back at the same text nothing opens by itself", async () => {
    let release: (value: unknown) => void = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    mockApi({ [SEARCH]: () => gate.then(() => answer([SNIPE])), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    const box = await dialog();
    await userEvent.keyboard("{Enter}");
    await userEvent.keyboard("x{Backspace}");
    expect(within(box).getByRole("combobox", { name: "Search" })).toHaveValue("teal");
    release(null);
    await within(box).findByRole("region", { name: "Snipe-IT" });
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByRole("dialog", { name: "Search" })).toBeVisible();
  });

  it("Show all and Search again wait while the list on screen belongs to older text", async () => {
    let hold = false;
    let release: (value: unknown) => void = () => undefined;
    const gate = new Promise((resolve) => (release = resolve));
    mockApi({
      [SEARCH]: (_i: RequestInit, url: URL) => (hold && url.searchParams.get("q") === "tealx" ? gate.then(() => answer([SNIPE])) : answer([SPOOLMAN, FAILED_GROCY])),
      "GET /api/v1/printers": [],
    });
    await renderApp({ path: "/" });
    await userEvent.type(topField(), "teal{Enter}");
    const box = await dialog();
    await within(box).findByRole("link", { name: "Show all 12" });
    hold = true;
    await userEvent.type(within(box).getByRole("combobox", { name: "Search" }), "x");
    // At once, before the new text is even asked: the counts are the old text's.
    expect(within(box).queryByRole("link", { name: "Show all 12" })).toBeNull();
    expect(within(box).getByText("Show all 12")).toHaveAttribute("aria-disabled", "true");
    expect(within(box).getByRole("button", { name: "Search Grocy again" })).toBeDisabled();
    release(null);
    await within(box).findByRole("region", { name: "Snipe-IT" });
  });
});

describe("AllResults: retry and partial hits", () => {
  it("a retry that answers with a failed status again says so", async () => {
    await renderAll({ routes: { [SEARCH]: (_i: RequestInit, url: URL) => (url.searchParams.get("apps") === "grocy" ? answer([FAILED_GROCY]) : answer([SNIPE, FAILED_GROCY])) } });
    await userEvent.click(await screen.findByRole("button", { name: "Search Grocy again" }));
    expect(await screen.findByText("Still no answer from Grocy. Try again in a moment.")).toBeVisible();
  });

  it("the retry state does not outlive the text it was for", async () => {
    const { setQuery } = await renderAll({
      routes: { [SEARCH]: (_i: RequestInit, url: URL) => (url.searchParams.get("apps") === "grocy" ? new Response("{}", { status: 500 }) : answer([SNIPE, FAILED_GROCY])) },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Search Grocy again" }));
    expect(await screen.findByText("It did not work this time. Try again in a moment.")).toBeVisible();
    await setQuery("tealx");
    await waitFor(() => expect(screen.queryByText("It did not work this time. Try again in a moment.")).toBeNull());
  });

  it("the hits a timed-out group had found are counted, with a plus, in the summary", async () => {
    const slow = group("grocy", "Grocy", [hit("12", "Tea towel, teal", { kind: "product" }), hit("14", "Teal tea blend", { kind: "product" })], { status: "timeout", total: 2 });
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, slow]) } });
    await screen.findByRole("region", { name: "Grocy" });
    expect(summary()).toHaveTextContent("3+ results in 1 of 2 integrations");
  });

  it("the summary of an all-answered search ends with the mockup's hint", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, GROCY]) } });
    await screen.findByRole("region", { name: "Snipe-IT" });
    expect(summary()).toHaveTextContent("3 results in 2 integrations · each result shows what you need to tell it apart");
  });

  it("counts the integrations that have hits, not those that were asked", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, GROCY, group("spoolman", "Spoolman", [])]) } });
    await screen.findByRole("region", { name: "Snipe-IT" });
    expect(summary()).toHaveTextContent("3 results in 2 integrations · each result shows what you need to tell it apart");
  });

  it("says one integration when only one of those asked has a hit", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, group("grocy", "Grocy", [])]) } });
    await screen.findByRole("region", { name: "Snipe-IT" });
    expect(summary()).toHaveTextContent("1 result in 1 integration ·");
  });

  it("with a failed integration it counts those that answered, with or without hits", async () => {
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, group("spoolman", "Spoolman", []), FAILED_GROCY]) } });
    await screen.findByRole("region", { name: "Snipe-IT" });
    expect(summary()).toHaveTextContent("1 result in 2 of 3 integrations");
  });

  it("nothing found with a failed integration says how many of those asked answered", async () => {
    await renderAll({ routes: { [SEARCH]: answer([group("snipeit", "Snipe-IT", []), FAILED_GROCY]) } });
    await waitFor(() => expect(summary()).toHaveTextContent("No results in 1 of 2 integrations"));
  });

  it("words the state of a Kept thing and leaves an asset's status as the app wrote it", async () => {
    const thing = hit("K7D2QX", "Teal drill", { kind: "thing", facts: [fact("lifecycle", "State", "in_use", "badge")] });
    const asset = hit("AT-0188", "Teal dock", { facts: [fact("status", "Status", "Ready to deploy", "badge")] });
    await renderAll({ language: "de", withKept: true, routes: { [SEARCH]: answer([group("snipeit", "Snipe-IT", [asset]), group("kept", "Kept", [thing])]) } });
    expect(await screen.findByText("In Gebrauch")).toBeVisible();
    expect(screen.getByText("Ready to deploy")).toBeVisible();
    expect(screen.queryByText("in_use")).toBeNull();
  });

  it("no hit is offered to the keys when every integration failed, even with partial hits", async () => {
    const slow = (app: string, name: string) => group(app, name, [hit("9", `${name} partial`)], { status: "timeout" });
    const reports: { items: unknown[] }[] = [];
    await renderAll({ onHits: (report) => reports.push(report), routes: { [SEARCH]: answer([slow("snipeit", "Snipe-IT"), slow("grocy", "Grocy")]) } });
    await screen.findByRole("alert");
    expect(screen.queryByText("Snipe-IT partial")).toBeNull();
    // Whatever was reported last: nothing the person cannot see.
    expect(reports.at(-1)?.items).toEqual([]);
  });

  it("a group of an integration without item pages is left out", async () => {
    const paperless = group("paperless", "Paperless", [hit("7", "Invoice, teal")]);
    await renderAll({ routes: { [SEARCH]: answer([SNIPE, paperless]) } });
    await screen.findByRole("region", { name: "Snipe-IT" });
    expect(screen.queryByText("Invoice, teal")).toBeNull();
  });
});
