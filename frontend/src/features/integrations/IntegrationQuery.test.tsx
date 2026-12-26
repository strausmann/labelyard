// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// The integration page opened with `?q=` ("Show all N" of the search across integrations).

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, widenAppWaits } from "../../test-utils";
import { reloadRecent } from "../lookup/recent";
import { mockApi, seedCart } from "../test-api";

widenAppWaits();

beforeEach(() => {
  localStorage.clear();
  seedCart();
  reloadRecent();
});
afterEach(() => vi.unstubAllGlobals());

const items = (count: number, name = "Dell Latitude") =>
  Array.from({ length: count }, (_, index) => ({ id: `AT-${String(index + 1).padStart(4, "0")}`, name: `${name} ${index + 1}`, detail: null, location: null, url: null }));

/** Pages `all` by `page` and `page_size`; `q` "none" matches nothing. `kept` answers like Kept: a lower bound while there is more. */
function listing(all = items(120), kept = false) {
  return (_init: RequestInit, url: URL) => {
    const q = url.searchParams.get("q") ?? "";
    const page = Number(url.searchParams.get("page") ?? 1);
    const size = Number(url.searchParams.get("page_size") ?? 50);
    const found = q === "none" ? [] : all;
    const total = kept ? Math.min(found.length, page * size + 1) : found.length;
    return { app: "snipeit", items: found.slice((page - 1) * size, page * size), page, page_size: size, total, truncated: false };
  };
}

const SNIPE = "GET /api/v1/lookup/snipeit";
const topField = () => screen.getByRole("searchbox", { name: "Search or enter an ID" });
const filter = () => screen.getByRole("searchbox", { name: "Filter this list" });
const list = () => screen.findByRole("list", { name: "All items" });
const rows = async () => within(await list()).getAllByRole("listitem");
const asked = (calls: { path: string; search: string }[], path = "/api/v1/lookup/snipeit") => calls.filter((c) => c.path === path).map((c) => new URLSearchParams(c.search).get("q"));
const search = (router: { state: { location: { search: unknown } } }) => router.state.location.search;
const phone = () => vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {} }));

describe("integration page opened with ?q=", () => {
  it("fills the list's filter, not the search field, so the matches show once", async () => {
    const { calls } = mockApi({ [SNIPE]: listing() });
    await renderApp({ path: "/integrations/snipeit?q=Dell" });
    expect(await rows()).toHaveLength(50);
    expect(filter()).toHaveValue("Dell");
    expect(topField()).toHaveValue("");
    expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull();
    expect(screen.getByText("120 matches")).toBeVisible();
    expect(asked(calls)).toEqual(["Dell"]);
  });

  it("reaches every match, the last one included", async () => {
    mockApi({ [SNIPE]: listing() });
    await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(async () => expect(await rows()).toHaveLength(100));
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(async () => expect(await rows()).toHaveLength(120));
    expect(screen.getByRole("link", { name: "Dell Latitude 120" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    expect(screen.getByText("120 matches")).toBeVisible();
  });

  it("an app that does not count (Kept) says a lower bound while there is more, and the number once all is read", async () => {
    mockApi({ "GET /api/v1/lookup/kept": listing(items(60, "Box"), true) });
    await renderApp({ path: "/integrations/kept?q=Box", info: { integrations: [{ ...INFO.integrations[0]!, name: "kept" as never, configured: true, searchable: true, lookup: true }] } });
    expect(await screen.findByText("51+ matches")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText("60 matches")).toBeVisible();
    expect(screen.queryByText("51+ matches")).toBeNull();
  });

  it("says that the count can include the exact match, until the text changes", async () => {
    mockApi({ [SNIPE]: listing(items(3)) });
    const { router } = await renderApp({ path: "/integrations/snipeit?q=Dell&exact=true" });
    await list();
    const note = "This list can include the exact match, which the search showed apart.";
    expect(screen.getByText(note)).toBeVisible();
    await userEvent.type(filter(), " x");
    expect(screen.queryByText(note)).toBeNull();
    await waitFor(() => expect(search(router)).toEqual({ q: "Dell x" }));
  });

  it("has no such note without an exact match", async () => {
    mockApi({ [SNIPE]: listing(items(3)) });
    await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    expect(screen.queryByText(/exact match/i)).toBeNull();
  });

  it("changing the filter keeps q in the address without a new history entry, and clearing it drops q", async () => {
    mockApi({ [SNIPE]: listing() });
    const { router } = await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    const length = router.history.length;
    await userEvent.clear(filter());
    await userEvent.type(filter(), "Latitude");
    await waitFor(() => expect(search(router)).toEqual({ q: "Latitude" }));
    await userEvent.clear(filter());
    await waitFor(() => expect(search(router)).toEqual({}));
    expect(router.history.length).toBe(length);
    expect(await screen.findByText("120 in all")).toBeVisible();
    // The page's own commits never move the focus off the field being typed in.
    expect(filter()).toHaveFocus();
  });

  it("follows an address that changes from outside (a link, back and forward)", async () => {
    const { calls } = mockApi({ [SNIPE]: listing() });
    const { router } = await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    await act(() => router.navigate({ to: "/integrations/$app", params: { app: "snipeit" }, search: { q: "XPS" } }));
    expect(filter()).toHaveValue("XPS");
    await waitFor(() => expect(asked(calls)).toContain("XPS"));
    act(() => router.history.back());
    await waitFor(() => expect(filter()).toHaveValue("Dell"));
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(search(router)).toEqual({ q: "Dell" });
  });

  it("back from an opened item brings the filtered list again", async () => {
    mockApi({ [SNIPE]: listing(), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await userEvent.click(within(await list()).getByRole("link", { name: "Dell Latitude 1" }));
    act(() => router.history.back());
    await waitFor(() => expect(filter()).toHaveValue("Dell"));
  });

  it.each(["42", "AT-0042"])("a text that looks like an ID (%s), typed into the address by hand, filters the list", async (q) => {
    const { calls } = mockApi({ [SNIPE]: listing(items(1)) });
    await renderApp({ path: `/integrations/snipeit?q=${q}` });
    await list();
    expect(filter()).toHaveValue(q);
    expect(asked(calls)).toEqual([q]);
  });

  it("no match says so, with a count of none", async () => {
    mockApi({ [SNIPE]: listing() });
    await renderApp({ path: "/integrations/snipeit?q=none" });
    expect(await screen.findByText("Nothing matches.")).toBeVisible();
    expect(screen.getByText("0 matches")).toBeVisible();
  });

  it("an app without a list takes q into its search field", async () => {
    const { calls } = mockApi({});
    await renderApp({ path: "/integrations/snipeit?q=AT-0042", info: { integrations: [{ ...INFO.integrations[0]!, name: "snipeit", configured: true, searchable: false, lookup: true }] } });
    expect(topField()).toHaveValue("AT-0042");
    expect(screen.queryByRole("searchbox", { name: "Filter this list" })).toBeNull();
    expect(asked(calls)).toEqual([]);
  });

  it("an app this build has no words for still lists its matches", async () => {
    mockApi({ "GET /api/v1/lookup/wiki": listing(items(2, "Page")) });
    await renderApp({ path: "/integrations/wiki?q=Page", info: { integrations: [...INFO.integrations, { ...INFO.integrations[0]!, name: "wiki" as never, configured: true, searchable: true, lookup: true }] } });
    expect(await rows()).toHaveLength(2);
    expect(filter()).toHaveAccessibleDescription("Every word must match.");
  });

  it("puts the focus into the list's filter on a desktop", async () => {
    mockApi({ [SNIPE]: listing() });
    await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    expect(filter()).toHaveFocus();
  });

  it("focuses the list's heading on a phone, so no keyboard opens, and shows the list", async () => {
    phone();
    const scrolled: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this);
    };
    mockApi({ [SNIPE]: listing() });
    await renderApp({ path: "/integrations/snipeit?q=Dell" });
    await list();
    const heading = screen.getByRole("heading", { name: "All items" });
    expect(heading).toHaveFocus();
    await waitFor(() => expect(scrolled.some((element) => element.contains(heading))).toBe(true));
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  });

  it("more than 50 typed matches: the search field says it shows the first 50 and leads to the whole list", async () => {
    mockApi({ [SNIPE]: listing() });
    const { router } = await renderApp({ path: "/integrations/snipeit" });
    await userEvent.type(topField(), "Dell");
    expect(await screen.findByText("Only the first 50 are shown here.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show all 120 in the list below" }));
    expect(topField()).toHaveValue("");
    expect(screen.queryByRole("list", { name: "Snipe-IT results" })).toBeNull();
    expect(filter()).toHaveValue("Dell");
    expect(filter()).toHaveFocus();
    await waitFor(() => expect(search(router)).toEqual({ q: "Dell" }));
    expect(await screen.findByText("120 matches")).toBeVisible();
  });
});
