// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { reloadRecent } from "../lookup/recent";
import { statusKey } from "../printers/api";
import { apiErrorBody, mockApi, PAGE_PRINTER, pageStatus, pngResponse, PRINTER_A, PRINTER_B, respond, status, seedCart, storedCart } from "../test-api";
import { byLabelOrder, swatchBackground } from "./listApi";
import { focusManager } from "@tanstack/react-query";

widenAppWaits();

beforeEach(() => {
  localStorage.clear();
  seedCart();
  reloadRecent();
});
afterEach(() => vi.unstubAllGlobals());

const hit = (id: string, name: string, over: Record<string, unknown> = {}) => ({
  id,
  name,
  detail: "PLA",
  location: null,
  remaining_g: 1000,
  colors: ["FF0000"],
  ...over,
});

const SPOOLS = [
  hit("13", "ELEGOO PETG-CF Black", { detail: "PETG-CF", colors: ["000000"] }),
  hit("12", "Bambu Lab PLA Basic Red", { location: "Shelf A", remaining_g: 851 }),
  hit("11", "Bambu Lab PLA Matte Charcoal", { colors: ["333333", "FFFFFF"] }),
  hit("10", "Polymaker PolyTerra Cotton White", { remaining_g: null, colors: [] }),
];

/** Answers the listing like the hub: every word must be part of the name, paged by page and page_size. */
function listing(spools = SPOOLS, over: Record<string, unknown> = {}) {
  return (_init: RequestInit, url: URL) => {
    const words = (url.searchParams.get("q") ?? "").toLowerCase().split(/\s+/).filter(Boolean);
    const page = Number(url.searchParams.get("page") ?? 1);
    const size = Number(url.searchParams.get("page_size") ?? 50);
    const matching = spools.filter((s) => words.every((w) => s.name.toLowerCase().includes(w) || s.id === w));
    return { app: "spoolman", items: matching.slice((page - 1) * size, page * size), page, page_size: size, total: matching.length, truncated: false, ...over };
  };
}

const list = () => screen.findByRole("list", { name: "All spools" });
const rows = async () => within(await list()).getAllByRole("listitem");
const cartIds = () => (storedCart() as { id: string }[]).map((i) => i.id);

describe("spool list", () => {
  it("lists the spools newest first with id, colour, name and facts, and links each to its item view", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    const all = await rows();
    expect(all).toHaveLength(4);
    expect(within(all[0]!).getByText("#13").tagName).toBe("CODE");
    expect(within(all[0]!).getByRole("link", { name: "ELEGOO PETG-CF Black" })).toHaveAttribute("href", "/lookup/spoolman/13");
    expect(within(all[1]!).getByText("PLA · 851 g left · Shelf A")).toBeVisible();
    expect(within(all[3]!).getByText("PLA")).toBeVisible(); // no weight, no location
    expect(screen.getByText("4 in all")).toBeVisible();
    expect(screen.getByRole("searchbox", { name: "Filter this list" })).toHaveAccessibleDescription(/41-50 a range of IDs/);
  });

  it("filters as you type and sends the words to the hub", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.type(screen.getByRole("searchbox", { name: "Filter this list" }), "bambu red");
    await waitFor(async () => expect(await rows()).toHaveLength(1));
    expect(screen.getByRole("link", { name: "Bambu Lab PLA Basic Red" })).toBeVisible();
    expect(screen.getByText("1 match")).toBeVisible();
    expect(calls.some((c) => new URLSearchParams(c.search).get("q") === "bambu red")).toBe(true);
    // Typing is debounced: no request per keystroke.
    expect(calls.filter((c) => c.path === "/api/v1/lookup/spoolman").length).toBeLessThan(5);
  });

  it("says when nothing matches", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.type(screen.getByRole("searchbox", { name: "Filter this list" }), "nylon");
    expect(await screen.findByText("Nothing matches.")).toBeVisible();
  });

  it("adds the chosen spools to the cart in ID order, once each, and clears the choice", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    const add = screen.getByRole("button", { name: "Add to print inbox" });
    expect(add).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    expect(screen.getByText("2 selected")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));

    expect(cartIds()).toEqual(["12", "13"]);
    const stored = storedCart();
    expect(stored[0]).toMatchObject({ app: "spoolman", name: "Bambu Lab PLA Basic Red", content_type: "spool_classic", copies: 1 });
    expect(screen.getByText(/Added 2 to the print inbox\./)).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the print inbox" })).toHaveAttribute("href", "/inbox");
    expect(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" })).not.toBeChecked();
    expect(screen.getByRole("link", { name: "Print inbox, 2 items" })).toBeVisible();

    // A second add of one already in the cart leaves its copies alone.
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Polymaker PolyTerra Cotton White (#10)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    expect(cartIds()).toEqual(["12", "13", "10"]);
    expect((storedCart() as { copies: number }[]).map((i) => i.copies)).toEqual([1, 1, 1]);
    expect(screen.getByText(/Added 1 to the print inbox\. 1 was already in it\./)).toBeVisible();
  });

  it("a refused add shows the reason, claims nothing and keeps the selection", async () => {
    mockApi({
      "GET /api/v1/lookup/spoolman": listing(),
      "POST /api/v1/inbox/items": () => respond(409, { detail: { error_code: "inbox_full", error_message: "full" } }),
    });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 to the print inbox" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The print inbox is full. Remove labels or print some first.");
    expect(screen.queryByText(/Added 1 to the print inbox/)).toBeNull();
    expect(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" })).toBeChecked();
  });

  it("a successful add empties the selection, also of spools that were already in the inbox", async () => {
    seedCart([{ app: "spoolman", id: "12", name: "Bambu Lab PLA Basic Red", content_type: "spool_classic", copies: 1 }]);
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await screen.findByRole("link", { name: "Print inbox, 1 item" });
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    expect(await screen.findByText(/Added 1 to the print inbox/)).toBeVisible();
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
  });

  it("several refusals with different reasons are all named", async () => {
    let n = 0;
    mockApi({
      "GET /api/v1/lookup/spoolman": listing(),
      "POST /api/v1/inbox/items": () => (++n === 1 ? respond(409, { detail: { error_code: "inbox_full", error_message: "full" } }) : respond(403, { detail: { error_code: "forbidden", error_message: "no" } })),
    });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The print inbox is full. Remove labels or print some first.");
    expect(alert).toHaveTextContent("This key may not change the print inbox.");
    expect(screen.getAllByRole("checkbox", { checked: true })).toHaveLength(2);
  });

  it("a partly refused add keeps only the spools that failed selected", async () => {
    let n = 0;
    mockApi({
      "GET /api/v1/lookup/spoolman": listing(),
      "POST /api/v1/inbox/items": () => (++n === 1 ? { results: [{ index: 0, item_id: null, outcome: "parked", duplicate: false }], revision: 2 } : respond(409, { detail: { error_code: "inbox_full", error_message: "full" } })),
    });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.getAllByRole("checkbox", { checked: true })).toHaveLength(1);
  });

  it("adds the chosen spools one after the other, so the inbox keeps the ID order", async () => {
    // The hub orders the inbox by arrival: two requests in flight at once could land in either order.
    let inFlight = 0;
    let widest = 0;
    mockApi({
      "GET /api/v1/lookup/spoolman": listing(),
      "POST /api/v1/inbox/items": async () => {
        inFlight += 1;
        widest = Math.max(widest, inFlight);
        await new Promise((resolve) => setTimeout(resolve, 20));
        inFlight -= 1;
        return { results: [{ index: 0, item_id: "00000000-0000-4000-8000-000000000001", outcome: "parked", duplicate: false }], revision: 2 };
      },
    });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    expect(await screen.findByText(/Added 2 to the print inbox\./)).toBeVisible();
    expect(widest).toBe(1);
  });

  it("puts the chosen layout and copies on every label it adds", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    const layout = screen.getByRole("combobox", { name: "Layout" });
    expect(layout).toHaveValue("spool_classic"); // no printer or tape yet: Classic, the first of the three
    expect(within(layout).getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["spool_classic", "spool_tower", "spool_swatch"]);
    await userEvent.selectOptions(layout, "spool_swatch");
    const copies = screen.getByRole("spinbutton", { name: "Copies" });
    await userEvent.clear(copies);
    await userEvent.type(copies, "2");
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Basic Red (#12)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    const stored = storedCart() as { id: string; content_type: string; copies: number }[];
    expect(stored.map((i) => [i.id, i.content_type, i.copies])).toEqual([
      ["12", "spool_swatch", 2],
      ["13", "spool_swatch", 2],
    ]);
    // The choice stays for the next spools.
    expect(layout).toHaveValue("spool_swatch");
  });

  it("select all takes every shown spool; a partial choice shows as mixed", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    const all = screen.getByRole("checkbox", { name: "Select all shown (4)" });
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    expect((all as HTMLInputElement).indeterminate).toBe(true);
    await userEvent.click(all);
    expect(all).toBeChecked();
    expect(screen.getByRole("button", { name: "Add 4 to the print inbox" })).toBeEnabled();
    await userEvent.click(all);
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
  });

  it("keeps the choice across filters", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing() });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    const field = screen.getByRole("searchbox", { name: "Filter this list" });
    await userEvent.type(field, "elegoo");
    await waitFor(async () => expect(await rows()).toHaveLength(1));
    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.clear(field);
    await userEvent.type(field, "polymaker");
    // The earlier list stays while the new one loads: wait for the new row itself.
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Polymaker PolyTerra Cotton White (#10)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 2 to the print inbox" }));
    expect(cartIds()).toEqual(["10", "13"]);
  });

  it("shows more on request", async () => {
    const many = Array.from({ length: 60 }, (_, i) => hit(String(60 - i), `Spool ${60 - i}`));
    mockApi({ "GET /api/v1/lookup/spoolman": listing(many) });
    await renderApp({ path: "/integrations/spoolman" });
    await waitFor(async () => expect(await rows()).toHaveLength(50));
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(async () => expect(await rows()).toHaveLength(60));
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("lists a spool once when the next page repeats one the page before had (the list moved)", async () => {
    // A spool was added between the two requests: page 2 starts with the last row of page 1.
    const many = Array.from({ length: 60 }, (_, i) => hit(String(60 - i), `Spool ${60 - i}`));
    mockApi({
      "GET /api/v1/lookup/spoolman": (_init: RequestInit, url: URL) => {
        const page = Number(url.searchParams.get("page") ?? 1);
        const items = page === 1 ? many.slice(0, 50) : many.slice(49);
        return { app: "spoolman", items, page, page_size: 50, total: 60, truncated: false };
      },
    });
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    await renderApp({ path: "/integrations/spoolman" });
    await waitFor(async () => expect(await rows()).toHaveLength(50));
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(async () => expect(await rows()).toHaveLength(60));
    expect(screen.getAllByRole("link", { name: "Spool 11" })).toHaveLength(1);
    expect(screen.getByText("Select all shown (60)")).toBeVisible();
    expect(errors.mock.calls.some((c) => String(c[0]).includes("same key"))).toBe(false);
    errors.mockRestore();
  });

  it("stops asking for a search that a newer one has replaced", async () => {
    const signals = new Map<string, AbortSignal | null | undefined>();
    mockApi({
      "GET /api/v1/lookup/spoolman": (init: RequestInit, url: URL) => {
        const q = url.searchParams.get("q") ?? "";
        signals.set(q, init.signal);
        // "bambu" never answers: it is still running when the next word is typed.
        return q === "bambu" ? new Promise(() => undefined) : listing()(init, url);
      },
    });
    await renderApp({ path: "/integrations/spoolman" });
    await list();
    const field = screen.getByRole("searchbox", { name: "Filter this list" });
    await userEvent.type(field, "bambu");
    await waitFor(() => expect(signals.has("bambu")).toBe(true));
    expect(signals.get("bambu")?.aborted).toBe(false);
    await userEvent.clear(field);
    await userEvent.type(field, "elegoo");
    await waitFor(() => expect(signals.get("bambu")?.aborted).toBe(true));
  });

  it("does not ask for every loaded page again when the window gets the focus back", async () => {
    const many = Array.from({ length: 60 }, (_, i) => hit(String(60 - i), `Spool ${60 - i}`));
    const { calls } = mockApi({ "GET /api/v1/lookup/spoolman": listing(many) });
    const { queryClient } = await renderApp({ path: "/integrations/spoolman" });
    await waitFor(async () => expect(await rows()).toHaveLength(50));
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(async () => expect(await rows()).toHaveLength(60));
    await queryClient.invalidateQueries({ queryKey: ["lookup-list"], refetchType: "none" }); // stale now
    const before = calls.filter((c) => c.path === "/api/v1/lookup/spoolman").length;
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(calls.filter((c) => c.path === "/api/v1/lookup/spoolman").length).toBe(before);
  });

  it("says so when the search read only a part of the items", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing(SPOOLS, { truncated: true }) });
    await renderApp({ path: "/integrations/spoolman" });
    // Which part differs per app (newest, by name, locations first), so the hint names none.
    expect(await screen.findByText("Only a part of the items was searched. To open one that is missing here, enter its ID in the search field above.")).toBeVisible();
    expect(screen.queryByText(/newest/)).toBeNull();
    // A word or an ID range cannot reach what was not read: the hint points to the lookup by ID.
    expect(screen.getByText(/enter its ID in the search field above/)).toBeVisible();
    expect(screen.queryByText(/Add a word or an ID range/)).toBeNull();
  });

  it("says so when the list cannot be loaded", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": respond(502, { detail: { error_code: "integration_lookup_failed" } }) });
    await renderApp({ path: "/integrations/spoolman" });
    expect(await screen.findByText("The list could not be loaded.")).toBeVisible();
  });

  it("is not shown for an integration that cannot list its items", async () => {
    const { calls } = mockApi({});
    await renderApp({ path: "/integrations/snipeit", info: { integrations: INFO.integrations.map((i) => ({ ...i, searchable: i.name === "snipeit" ? false : i.searchable })) } });
    expect(screen.getByRole("searchbox", { name: "Search or enter an ID" })).toBeVisible();
    expect(screen.queryByRole("list", { name: "All items" })).toBeNull();
    expect(screen.queryByRole("searchbox", { name: "Filter this list" })).toBeNull();
    expect(calls.some((c) => c.path === "/api/v1/lookup/snipeit")).toBe(false);
  });
});

describe("spool list preview", () => {
  const lookup = (id: string, name: string) => ({ app: "spoolman", id, name, url: null, extra: { secondary: [] } });
  const previewRoutes = (printer: typeof PRINTER_A, tape: Record<string, unknown> = {}) => ({
    "GET /api/v1/lookup/spoolman": listing(),
    "GET /api/v1/printers": [printer],
    [`GET /api/v1/printers/${printer.id}/status`]: status(printer.id, tape),
    "GET /api/v1/lookup/spoolman/13": lookup("13", "ELEGOO PETG-CF Black"),
    "GET /api/v1/lookup/spoolman/11": lookup("11", "Bambu Lab PLA Matte Charcoal"),
    "POST /api/v1/render/preview": () => pngResponse(),
  });
  const previews = (calls: { path: string; body: string | undefined }[]) =>
    calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as { content_type: string; tape_mm: number; item: { id: string } });

  it("draws the first listed spool for the printer's tape, then the first chosen one in the chosen layout", async () => {
    const { calls } = mockApi(previewRoutes(PRINTER_A));
    await renderApp({ path: "/integrations/spoolman" });
    const preview = await screen.findByRole("complementary", { name: "Preview" });
    expect(await within(preview).findByRole("img", { name: "Label preview" })).toBeVisible();
    expect(within(preview).getByText("Spool label, QR code left, for example ELEGOO PETG-CF Black.")).toBeVisible();
    expect(within(preview).getByText("For Workshop PT-P750W, 12 mm tape.")).toBeVisible();
    expect(previews(calls).at(-1)).toMatchObject({ content_type: "spool_classic", tape_mm: 12, item: { id: "13" } });

    await userEvent.click(screen.getByRole("checkbox", { name: "Select Bambu Lab PLA Matte Charcoal (#11)" }));
    await waitFor(() => expect(previews(calls).at(-1)).toMatchObject({ content_type: "spool_classic", item: { id: "11" } }));
    expect(within(preview).getByText("Spool label, QR code left, for example Bambu Lab PLA Matte Charcoal.")).toBeVisible();
  });

  it("starts on the spool label for a QL with 62 mm tape, like the item view", async () => {
    mockApi(previewRoutes({ ...PRINTER_B, paused: false }, { tape_loaded: "62mm", tape_width_mm: 62 }));
    await renderApp({ path: "/integrations/spoolman" });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("spool_classic"));
  });

  it("falls back to the start layout when the tape no longer carries the chosen one (#493)", async () => {
    let tape: Record<string, unknown> = { tape_loaded: "24mm", tape_width_mm: 24 };
    mockApi({
      ...previewRoutes(PRINTER_A),
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: () => respond(200, status(PRINTER_A.id, tape)),
    });
    const { queryClient } = await renderApp({ path: "/integrations/spoolman" });
    const layout = await screen.findByRole("combobox", { name: "Layout" });
    await waitFor(() => expect(within(layout).getByRole("option", { name: /QR code on top/ })).toBeInTheDocument());
    await userEvent.selectOptions(layout, "spool_tower");
    expect(layout).toHaveValue("spool_tower");

    tape = { tape_loaded: "12mm", tape_width_mm: 12 }; // the user changes the roll
    await queryClient.invalidateQueries({ queryKey: statusKey(PRINTER_A.id) });
    await waitFor(() => expect(within(layout).queryByRole("option", { name: /QR code on top/ })).toBeNull());
    expect(layout).toHaveValue("spool_classic");
    expect(await screen.findByText(/This tape does not carry that layout; the label uses Spool label, QR code left instead\./)).toBeVisible();

    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 to the print inbox" }));
    const stored = storedCart() as { id: string; content_type: string }[];
    expect(stored.map((i) => [i.id, i.content_type])).toEqual([["13", "spool_classic"]]);
  }, 30_000);

  it("says the width is assumed when the printer reports no tape", async () => {
    mockApi(previewRoutes(PRINTER_A, { tape_loaded: null, tape_width_mm: null }));
    await renderApp({ path: "/integrations/spoolman" });
    const preview = await screen.findByRole("complementary", { name: "Preview" });
    expect(await within(preview).findByText("Workshop PT-P750W reports no tape: drawn for 12 mm tape.")).toBeVisible();
    expect(within(preview).queryByText("For Workshop PT-P750W, 12 mm tape.")).toBeNull();
  });

  it("says so for a page printer instead of drawing tape", async () => {
    const { calls } = mockApi(previewRoutes({ ...PRINTER_A, backend: "ipp" }));
    await renderApp({ path: "/integrations/spoolman" });
    expect(await screen.findByText(/On a page printer the print inbox places these labels on a sheet/)).toBeVisible();
    expect(previews(calls)).toHaveLength(0);
  });
});

describe("spool list printer (#491)", () => {
  const lookup = (id: string, name: string) => ({ app: "spoolman", id, name, url: null, extra: { secondary: [] } });
  // The P-touch holds 6 mm tape (no spool label fits), the QL a 62 mm roll: the two start on different layouts.
  const routes = () => ({
    "GET /api/v1/lookup/spoolman": listing(),
    "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, paused: false }, PAGE_PRINTER],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { tape_loaded: "6mm", tape_width_mm: 6 }),
    [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id, { tape_loaded: "62mm", tape_width_mm: 62 }),
    [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStatus(PAGE_PRINTER.id),
    "GET /api/v1/lookup/spoolman/13": lookup("13", "ELEGOO PETG-CF Black"),
    "POST /api/v1/render/preview": () => pngResponse(),
  });
  const previews = (calls: { path: string; body: string | undefined }[]) =>
    calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as { content_type: string; tape_mm: number });
  const picker = () => screen.findByRole("combobox", { name: "Printer" });

  it("shows the printer picker with the usable printers", async () => {
    mockApi(routes());
    await renderApp({ path: "/integrations/spoolman" });
    const printer = await picker();
    await waitFor(() => expect(within(printer).getAllByRole("option")).toHaveLength(3));
    expect(printer).toHaveValue(PRINTER_A.id);
  });

  it("redraws the preview for a QL's tape and adds the spools with the QL default layout", async () => {
    const { calls } = mockApi(routes());
    await renderApp({ path: "/integrations/spoolman" });
    const preview = await screen.findByRole("complementary", { name: "Preview" });
    // 6 mm P-touch tape carries one spool layout, the one line (#503).
    expect(await within(preview).findByText("For Workshop PT-P750W, 6 mm tape.")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("spool_line");

    await userEvent.selectOptions(await picker(), PRINTER_B.id);
    expect(await within(preview).findByText("For Office QL-820NWB, 62 mm tape.")).toBeVisible();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("spool_classic"));
    await waitFor(() => expect(previews(calls).at(-1)).toMatchObject({ content_type: "spool_classic", tape_mm: 62 }));

    await userEvent.click(screen.getByRole("checkbox", { name: "Select ELEGOO PETG-CF Black (#13)" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 1 to the print inbox" }));
    const stored = storedCart() as { id: string; content_type: string }[];
    expect(stored.map((i) => [i.id, i.content_type])).toEqual([["13", "spool_classic"]]);
  });

  it("shows the sheet note for a page printer and no tape preview", async () => {
    mockApi(routes());
    await renderApp({ path: "/integrations/spoolman" });
    await userEvent.selectOptions(await picker(), PAGE_PRINTER.id);
    expect(await screen.findByText(/On a page printer the print inbox places these labels on a sheet/)).toBeVisible();
    expect(screen.queryByText(/mm tape\./)).toBeNull();
  });

  it("remembers the pick for the cart and the item view", async () => {
    mockApi(routes());
    await renderApp({ path: "/integrations/spoolman" });
    await userEvent.selectOptions(await picker(), PRINTER_B.id);
    expect(localStorage.getItem("lph.printer")).toBe(PRINTER_B.id);
  });

  it("opens on the printer chosen elsewhere", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    mockApi(routes());
    await renderApp({ path: "/integrations/spoolman" });
    expect(await picker()).toHaveValue(PRINTER_B.id);
  });
});

describe("list helpers", () => {
  it("draws one colour plain and several as stripes, and drops what is not a colour", () => {
    expect(swatchBackground(["FF0000"])).toBe("#FF0000");
    expect(swatchBackground(["FF0000", "00ff00"])).toBe("linear-gradient(90deg, #FF0000 0.00% 50.00%, #00ff00 50.00% 100.00%)");
    expect(swatchBackground(["red", "12345"])).toBeNull();
    expect(swatchBackground([])).toBeNull();
  });

  it("orders ids for the labels numerically", () => {
    expect(["100", "9", "41"].sort(byLabelOrder)).toEqual(["9", "41", "100"]);
  });
});

describe("spool list: open in Spoolman (#243)", () => {
  const WITH_URL = [
    hit("13", "ELEGOO PETG-CF Black", { url: "https://spools.example.com/spool/show/13" }),
    hit("12", "Bambu Lab PLA Basic Red", { url: "https://spools.example.com/spool/show/12" }),
  ];
  const open = (row: HTMLElement) => within(row).queryByRole("link", { name: /^Open .* in Spoolman/ });

  it("gives a row with an address an icon link that opens the item in a new tab", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing(WITH_URL) });
    await renderApp({ path: "/integrations/spoolman" });
    const [first, second] = await rows();
    const link = within(first!).getByRole("link", { name: "Open ELEGOO PETG-CF Black in Spoolman (opens in a new tab)" });
    expect(link).toHaveAttribute("href", "https://spools.example.com/spool/show/13");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("title", "Open in Spoolman");
    expect(within(second!).getByRole("link", { name: /^Open Bambu Lab PLA Basic Red in Spoolman/ })).toHaveAttribute("href", "https://spools.example.com/spool/show/12");
    // The name still opens the item in the hub, and the checkbox is untouched.
    expect(within(first!).getByRole("link", { name: "ELEGOO PETG-CF Black" })).toHaveAttribute("href", "/lookup/spoolman/13");
    expect(within(first!).getByRole("checkbox")).toBeVisible();
    expect(screen.getByText("Opens the item in Spoolman in a new tab.")).toBeVisible();
  });

  it("puts the link after the name in the tab order", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing(WITH_URL) });
    await renderApp({ path: "/integrations/spoolman" });
    const [first] = await rows();
    const links = within(first!).getAllByRole("link");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["/lookup/spoolman/13", "https://spools.example.com/spool/show/13"]);
  });

  it("shows no link on a row without an address, and says why to an admin", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing([hit("13", "ELEGOO PETG-CF Black", { url: null })]) });
    await renderApp({ path: "/integrations/spoolman" });
    const [row] = await rows();
    expect(open(row!)).toBeNull();
    expect(screen.queryByText("Opens the item in Spoolman in a new tab.")).toBeNull();
    expect(screen.getByText(/No public web address is set for Spoolman/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Settings › Integrations › Spoolman" })).toHaveAttribute("href", "/settings/integrations/spoolman/connection");
  });

  it("gives a key below admin no hint", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman": listing([hit("13", "ELEGOO PETG-CF Black", { url: null })]) });
    await renderApp({ path: "/integrations/spoolman", session: { ...SIGNED_IN, scope: "read" } });
    await rows();
    expect(screen.queryByText(/No public web address/)).toBeNull();
  });

  it("offers no link for an address that is not http(s)", async () => {
    mockApi({
      "GET /api/v1/lookup/spoolman": listing([
        hit("13", "ELEGOO PETG-CF Black", { url: "javascript:alert(1)" }),
        hit("12", "Bambu Lab PLA Basic Red", { url: "data:text/html,x" }),
      ]),
    });
    await renderApp({ path: "/integrations/spoolman" });
    for (const row of await rows()) expect(open(row)).toBeNull();
  });

  it("offers no link for a relative or protocol-relative address", async () => {
    // Opened as they stand, these would resolve against the hub's own origin or leave for a host of the sender's choosing.
    mockApi({
      "GET /api/v1/lookup/spoolman": listing([
        hit("13", "ELEGOO PETG-CF Black", { url: "//evil.example.invalid/spool/show/13" }),
        hit("12", "Bambu Lab PLA Basic Red", { url: "/spool/show/12" }),
        hit("11", "Bambu Lab PLA Matte Charcoal", { url: "spool/show/11" }),
        hit("10", "Polymaker PolyTerra", { url: "\\evil.example.invalid\\x" }),
        hit("9", "Sunlu ABS", { url: " https://spools.example.com/spool/show/9" }),
      ]),
    });
    await renderApp({ path: "/integrations/spoolman" });
    const found = await rows();
    for (const row of found.slice(0, 4)) expect(open(row)).toBeNull();
    // Counter-case: surrounding space is trimmed by the URL parser, so a real address still links.
    expect(open(found[4]!)).toHaveAttribute("href", "https://spools.example.com/spool/show/9");
  });

  describe("a Kept list", () => {
    const UUID = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";
    const KEPT = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: false, asn: false, label_defaults: true } as never;
    const items = [
      hit("7KQ4MZ", "BOX-022-001", { kind: "container", colors: [], remaining_g: null, detail: null }),
      hit(`place:${UUID}`, "Shelf B", { kind: "place", colors: [], remaining_g: null, detail: null }),
    ];
    const label = { style: "name_first", classic_content_type: "qr_three_lines", classic_layout_preset: "compact", orientation: "across", copies: 2, kind: "container", has_facts: true, sources: [] };
    const ql = { ...PRINTER_B, paused: false, layout_defaults: { "62": { orientation: "along", preset: "small_qr" } } };

    async function open(preview: () => Response = () => pngResponse()) {
      localStorage.setItem("lph.printer", PRINTER_B.id);
      const api = mockApi({
        "GET /api/v1/lookup/kept": () => ({ app: "kept", items, page: 1, page_size: 50, total: 2, truncated: false }),
        "GET /api/v1/lookup/kept/7KQ4MZ": { app: "kept", id: "7KQ4MZ", name: "BOX-022-001", url: null, extra: { secondary: [], label_defaults: label } },
        "GET /api/v1/printers": [ql],
        [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id, { tape_loaded: "62mm", tape_width_mm: 62 }),
        "POST /api/v1/render/preview": preview,
      });
      await renderApp({ path: "/integrations/kept", info: { integrations: [...INFO.integrations, KEPT] } });
      return api;
    }
    const asked = (calls: { path: string; body?: string | undefined }[]) => calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as Record<string, unknown>);
    const pane = () => screen.getByRole("complementary", { name: "Preview" });

    it("shows the short code, or the kind where the id is a database id, and never that id", async () => {
      await open();
      const all = within(await screen.findByRole("list", { name: "All items" })).getAllByRole("listitem");
      expect(within(all[0]!).getByText("#7KQ4MZ").tagName).toBe("CODE");
      expect(within(all[1]!).getByText("Place")).toBeVisible();
      expect(all[1]!.textContent).not.toContain(UUID);
      expect(within(all[1]!).getByRole("checkbox")).toHaveAccessibleName("Select Shelf B");
      expect(all[1]!.querySelector(`[title*="${UUID}"]`)).toBeNull();
      // The link still opens that item.
      expect(within(all[1]!).getByRole("link", { name: "Shelf B" })).toHaveAttribute("href", `/lookup/kept/place%3A${UUID}`);
    });

    it("draws the label a print gives while the layout is left to Kept, and names that layout", async () => {
      const { calls } = await open();
      expect(await within(await screen.findByRole("complementary", { name: "Preview" })).findByRole("img", { name: "Label preview" })).toBeVisible();
      const body = asked(calls).at(-1)!;
      expect(body).toMatchObject({ content_type: "kept_label", kept_layout: { kind: "kept_style", style: "name_first", orientation: "across" }, data: {}, item: { app: "kept", id: "7KQ4MZ" } });
      // Nothing of the printer's own stored layout travels with a Kept label.
      expect(body).not.toHaveProperty("preset");
      expect(within(pane()).getByText("As Kept prints it, for example BOX-022-001.")).toBeVisible();
      expect(within(pane()).queryByText(/QR code/)).toBeNull();
    });

    it("draws and names a layout a person picks instead", async () => {
      const { calls } = await open();
      await screen.findByRole("img", { name: "Label preview" });
      await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "qr_only");
      await waitFor(() => expect(asked(calls).at(-1)).toMatchObject({ content_type: "qr_only" }));
      expect(asked(calls).at(-1)).not.toHaveProperty("kept_layout");
      expect(within(pane()).getByText("QR code only, for example BOX-022-001.")).toBeVisible();
    });

    it("says why when the label needs a web address that is not set", async () => {
      await open(() => respond(422, apiErrorBody("web_address_required", "Kept needs its public web address.")));
      expect(await screen.findByText("The label cannot be drawn until its QR code has an address.")).toBeVisible();
    });
  });

  it("names the app in the link of a Grocy list", async () => {
    mockApi({
      "GET /api/v1/lookup/grocy": () => ({
        app: "grocy",
        items: [hit("5", "Oat milk", { url: "https://grocy.example.com/product/5" })],
        page: 1,
        page_size: 50,
        total: 1,
        truncated: false,
      }),
    });
    await renderApp({
      path: "/integrations/grocy",
      info: { integrations: [{ name: "grocy", configured: true, searchable: true, lookup: true, search: true, details: false, asn: false, label_defaults: false }] },
    });
    const link = await screen.findByRole("link", { name: "Open Oat milk in Grocy (opens in a new tab)" });
    expect(link).toHaveAttribute("href", "https://grocy.example.com/product/5");
  });
});
