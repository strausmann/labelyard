// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, SIGNED_IN } from "../../test-utils";
import { apiErrorBody, mockApi, PAGE_PRINTER, pageStatus, PRINTER_A, PRINTER_B, respond, seedCart, status, type Call } from "../test-api";

beforeEach(() => {
  localStorage.clear();
  seedCart();
});
afterEach(() => vi.unstubAllGlobals());

const CODE = "SH-A01-D03";
const BATCH = "cccccccc-0000-4000-8000-000000000001";
const JOB = "jjjjjjjj-0000-4000-8000-000000000001";

const fact = (key: string, label: string, value: string, kind = "text") => ({ key, label, value, kind });
const place = (id: number, name: string, facts: ReturnType<typeof fact>[]) => ({
  id: `loc:${id}`,
  name,
  url: `https://snipeit.example.invalid/locations/${id}`,
  kind: "location",
  image: false,
  facts,
});
const LOCATION = place(7, `${CODE} - Desk drawer 3`, [fact("code", "Code", CODE), fact("parent", "Parent", "Shelf A01"), fact("asset_count", "Assets", "6", "quantity")]);
const SUB_A = place(8, `${CODE}-A - Left tray`, [fact("code", "Code", `${CODE}-A`), fact("asset_count", "Assets", "4", "quantity")]);
const SUB_B = place(9, `${CODE}-B - Right tray`, [fact("code", "Code", `${CODE}-B`), fact("asset_count", "Assets", "2", "quantity")]);

const tag = (n: number) => `AT-${String(n).padStart(4, "0")}`;
const asset = (n: number, over: Record<string, unknown> = {}) => ({
  id: tag(n),
  name: `Asset ${n}`,
  url: `https://snipeit.example.invalid/hardware/${n}`,
  detail: `Model ${n}`,
  kind: "asset",
  image: false,
  location: CODE,
  facts: [fact("tag", "Asset tag", tag(n)), fact("model", "Model", `Model ${n}`), fact("status", "Status", n % 2 ? "Deployed" : "Ready to deploy", "badge")],
  ...over,
});
const assets = (count: number, from = 1) => Array.from({ length: count }, (_, i) => asset(from + i));

interface Setup {
  /** What the location holds directly. */
  direct?: unknown[];
  /** What the sub-locations add when the switch is on. */
  children?: unknown[];
  sublocations?: unknown[];
  truncated?: boolean;
  location?: typeof LOCATION;
}

/** The fake hub route: pages and the sub-location switch like the real one (page, page_size, include_sublocations). */
function assetsRoute(setup: Setup = {}) {
  const direct = setup.direct ?? assets(6);
  const children = setup.children ?? [];
  return (_init: RequestInit, url: URL) => {
    const size = Number(url.searchParams.get("page_size") ?? 50);
    const page = Number(url.searchParams.get("page") ?? 1);
    const all = url.searchParams.get("include_sublocations") === "true" ? [...direct, ...children] : direct;
    return {
      items: all.slice((page - 1) * size, page * size),
      location: setup.location ?? LOCATION,
      sublocations: setup.sublocations ?? [SUB_A, SUB_B],
      page,
      page_size: size,
      total: all.length,
      truncated: setup.truncated ?? false,
    };
  };
}

const assetsPath = (code = CODE) => `/api/v1/lookup/snipeit/loc/${encodeURIComponent(code)}/assets`;
const problem = (status_: number, code: string, message = "x", detail?: Record<string, unknown>) => respond(status_, apiErrorBody(code, message, detail));

function routes(setup: Setup = {}, extra: Record<string, unknown> = {}) {
  return {
    [`GET ${assetsPath()}`]: assetsRoute(setup),
    "GET /api/v1/printers": [PRINTER_A],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
    [`POST /api/v1/print/${PRINTER_A.id}/batch`]: { batch_id: BATCH, printer_id: PRINTER_A.id, queued_at: "2026-11-04T10:00:00Z", job_ids: [JOB] },
    ...extra,
  };
}

const main = () => screen.getByRole("main");
const selectAll = () => screen.getByRole("checkbox", { name: "Select all" });
const rowBox = (name: string) => screen.getByRole("checkbox", { name: new RegExp(`^Select ${name} `) });
const bar = () => screen.getByRole("region", { name: "Selection" });
const countText = () => within(bar()).getByRole("status");
/** The lines of every add request, in request order: one entry per request. */
const addRequests = (calls: Call[]) =>
  calls
    .filter((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")
    .map((c) => (JSON.parse(c.body ?? "{}") as { items: { lookup: { identifier: string }; idempotency_key: string }[] }).items);
const posts = (calls: Call[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path).map((c) => JSON.parse(c.body ?? "{}") as Record<string, unknown>);
/** Opens the page; by default also waits until the printers are known, so a print button is as it will stay. */
const open = async (setup: Setup = {}, extra: Record<string, unknown> = {}, { printable = true, path = `/loc/${CODE}` } = {}) => {
  const api = mockApi(routes(setup, extra));
  const app = await renderApp({ path });
  await screen.findByRole("heading", { level: 1 });
  if (printable) await waitFor(() => expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeEnabled());
  return { ...api, ...app };
};

describe("LocationPage: the assets at a location (default state)", () => {
  it("names the location, its parent and asset count, and links to Snipe-IT", async () => {
    await open();
    const title = screen.getByRole("heading", { level: 1 });
    expect(title).toHaveTextContent(`${CODE} — Desk drawer 3`);
    expect(within(title).getByText(CODE)).toHaveClass("font-mono");
    expect(screen.getByText("Location", { selector: "span" })).toBeVisible();
    expect(main()).toHaveTextContent("Shelf A01 · 6 assets here");
    expect(screen.getByRole("link", { name: /Open in Snipe-IT/ })).toHaveAttribute("href", "https://snipeit.example.invalid/locations/7");
    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumbs).getByRole("link", { name: "Snipe-IT" })).toHaveAttribute("href", "/integrations/snipeit");
    expect(within(crumbs).getByText(CODE)).toHaveAttribute("aria-current", "page");
  });

  it("lists the assets with tag and model, status and no checkbox ticked", async () => {
    await open();
    expect(await screen.findByRole("heading", { level: 2, name: "Assets here" })).toBeVisible();
    const row = rowBox("Asset 1").closest("li")!;
    expect(row).toHaveTextContent("Asset 1");
    expect(within(row).getByText("AT-0001").tagName).toBe("CODE");
    expect(row).toHaveTextContent("Model 1");
    expect(row).toHaveTextContent("Deployed");
    expect(screen.getAllByRole("checkbox", { name: /^Select Asset/ })).toHaveLength(6);
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(0);
    expect(main()).toHaveTextContent("6 of 6 shown");
    expect(countText()).toHaveTextContent("0 of 6 selected");
  });

  it("lists the sub-locations as links to their own pages", async () => {
    await open();
    const section = screen.getByRole("heading", { level: 2, name: "Sub-locations" }).closest("section")!;
    const left = within(section).getByRole("link", { name: /Left tray/ });
    expect(left).toHaveAttribute("href", "/loc/8");
    expect(left).toHaveTextContent(`${CODE}-A — Left tray · 4 assets`);
    expect(within(section).getByRole("link", { name: /Right tray/ })).toHaveAttribute("href", "/loc/9");
  });

  it("shows no Sub-locations section for a location without children", async () => {
    await open({ sublocations: [] });
    expect(screen.queryByRole("heading", { name: "Sub-locations" })).toBeNull();
  });

  it("a row carries no person name, whatever the answer holds (ADR 0080)", async () => {
    const leaky = asset(1, { facts: [...asset(1).facts, fact("assigned_to", "Assigned to", "Alex Example")], detail: "Alex Example" });
    await open({ direct: [leaky, ...assets(2, 2)] });
    expect(await screen.findByText("Asset 1")).toBeVisible();
    expect(screen.queryByText(/Alex Example/)).toBeNull();
  });

  it("a long asset name wraps instead of widening the page", async () => {
    const name = `Asset ${"very-long-name-".repeat(20)}`;
    await open({ direct: [asset(1, { name })] });
    expect(await screen.findByText(name)).toHaveClass("[overflow-wrap:anywhere]");
  });

  it("the buttons that stand together have different names, the visible text first", async () => {
    await open();
    const names = screen.getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent ?? "");
    const mine = names.filter((n) => /print|inbox/i.test(n));
    expect(mine).toEqual(expect.arrayContaining(["Print a label for this location", "Add to print inbox", "Print 0 labels", "Change printer and layout"]));
    expect(new Set(mine).size).toBe(mine.length);
  });
});

describe("LocationPage: selecting", () => {
  it("select all selects the shown page and states the count", async () => {
    await open();
    await userEvent.click(selectAll());
    expect(screen.getAllByRole("checkbox", { name: /^Select Asset/, checked: true })).toHaveLength(6);
    expect(selectAll()).toBeChecked();
    expect(countText()).toHaveTextContent("6 of 6 selected");
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent("0 of 6 selected");
  });

  it("some rows ticked make the box mixed, and the count follows each tick politely", async () => {
    await open();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(rowBox("Asset 3"));
    expect(selectAll()).toBePartiallyChecked();
    expect(countText()).toHaveTextContent("3 of 6 selected");
    // role=status is a polite live region: a change is announced after what is being said.
    expect(countText()).toHaveAttribute("role", "status");
    expect(countText().closest("[aria-live=assertive]")).toBeNull();
  });

  it("the keyboard does it all: Space on the box and on a row", async () => {
    await open();
    selectAll().focus();
    await userEvent.keyboard(" ");
    expect(countText()).toHaveTextContent("6 of 6 selected");
    rowBox("Asset 2").focus();
    await userEvent.keyboard(" ");
    expect(countText()).toHaveTextContent("5 of 6 selected");
    expect(selectAll()).toBePartiallyChecked();
  });

  it("with nothing selected the two print buttons of the bar wait, the location label does not", async () => {
    await open();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print 0 labels" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeEnabled();
  });

  it("with an empty list the box has nothing to select", async () => {
    await open({ direct: [] });
    expect(await screen.findByText("No assets at this location.")).toBeVisible();
    expect(selectAll()).toBeDisabled();
  });
});

describe("LocationPage: adding and printing", () => {
  it("add to inbox sends the selected asset ids and says how many went in", async () => {
    const { calls } = await open();
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(rowBox("Asset 4"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    expect(await screen.findByText(/Added 2 to the print inbox/)).toBeVisible();
    // One request for both lines, in the order of the labels.
    expect(addRequests(calls).map((lines) => lines.map((l) => l.lookup.identifier))).toEqual([["AT-0002", "AT-0004"]]);
    expect(screen.getByRole("link", { name: "Open the print inbox" })).toHaveAttribute("href", "/inbox");
    // What went in is done with: the selection is empty again.
    expect(countText()).toHaveTextContent("0 of 6 selected");
  });

  it("an add that fails keeps its lines ticked and says why, so a second press retries them", async () => {
    let requests = 0;
    const { calls } = await open({}, { "POST /api/v1/inbox/items": () => (++requests === 1 ? problem(500, "internal_error") : ACCEPTED) });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    // All or nothing: nothing went in, so both are still ticked and nothing is said to be added.
    expect(countText()).toHaveTextContent("2 of 6 selected");
    expect(main()).not.toHaveTextContent(/Added \d/);
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    expect(await screen.findByText(/Added 2 to the print inbox/)).toBeVisible();
    expect(addRequests(calls)).toHaveLength(2);
  });

  it("a selection of more than 50 goes in requests of 50, and a request that fails keeps only its own lines ticked", async () => {
    let requests = 0;
    const { calls } = await open({ direct: assets(80) }, { "POST /api/v1/inbox/items": () => (++requests === 2 ? problem(500, "internal_error") : ACCEPTED) });
    await userEvent.click(selectAll());
    await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
    await waitFor(() => expect(countText()).toHaveTextContent("80 of 80 selected"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(addRequests(calls).map((lines) => lines.length)).toEqual([50, 30]);
    // The first 50 are in; the 30 of the failed request are still ticked.
    expect(countText()).toHaveTextContent("30 of 80 selected");
    expect(main()).toHaveTextContent("Added 50 to the print inbox.");
  });

  it("print 3 labels sends the three assets as one batch to the usual printer", async () => {
    const { calls } = await open();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(rowBox("Asset 3"));
    await userEvent.click(screen.getByRole("button", { name: "Print 3 labels" }));
    expect(await screen.findByText(/Sent to Workshop PT-P750W/)).toBeVisible();
    const [body] = posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`) as { items: { lookup: unknown; content_type: string; options: { copies: number } }[] }[];
    expect(body!.items.map((i) => i.lookup)).toEqual([
      { app: "snipeit", identifier: "AT-0001" },
      { app: "snipeit", identifier: "AT-0002" },
      { app: "snipeit", identifier: "AT-0003" },
    ]);
    expect(body!.items.every((i) => i.content_type === "qr_two_lines" && i.options.copies === 1)).toBe(true);
    expect(screen.getByRole("link", { name: "View the job" })).toHaveAttribute("href", `/jobs/${JOB}`);
  });

  it("one selected asset reads Print 1 label", async () => {
    await open();
    await userEvent.click(rowBox("Asset 1"));
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeEnabled();
  });

  it("print location label prints the location's own label", async () => {
    const { calls } = await open();
    await userEvent.click(screen.getByRole("button", { name: "Print a label for this location" }));
    expect(await screen.findByText(/Sent to Workshop PT-P750W/)).toBeVisible();
    const [body] = posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`) as { items: { lookup: unknown }[] }[];
    expect(body!.items).toHaveLength(1);
    expect(body!.items[0]!.lookup).toEqual({ app: "snipeit", identifier: "loc:7" });
  });

  it("shows why a print was refused, in the app's words", async () => {
    await open({}, { [`POST /api/v1/print/${PRINTER_A.id}/batch`]: problem(409, "printer_offline", "The printer is offline.") });
    await userEvent.click(screen.getByRole("button", { name: "Print a label for this location" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The printer is not reachable.");
  });

  it("a read key looks and adds, but cannot print: the buttons say so before the press", async () => {
    mockApi(routes());
    await renderApp({ path: `/loc/${CODE}`, session: { ...SIGNED_IN, scope: "read" } });
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Asset 1");
    await userEvent.click(rowBox("Asset 1"));
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
    expect(main()).toHaveTextContent("Printing needs a print or admin key.");
  });

  it("without a printer printing is off and the page says what still works", async () => {
    await open({}, { "GET /api/v1/printers": [] }, { printable: false });
    await userEvent.click(rowBox("Asset 1"));
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
    expect(await screen.findByText(/No printer is set up/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
  });

  it("a page printer prints onto sheets from the inbox, so printing here is off with the reason", async () => {
    await open({}, { "GET /api/v1/printers": [PAGE_PRINTER], [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStatus(PAGE_PRINTER.id) }, { printable: false });
    await userEvent.click(rowBox("Asset 1"));
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
    expect(await screen.findByText(/page printer/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
  });
});

describe("LocationPage: sub-locations switch", () => {
  const children = [asset(21, { location: `${CODE}-B`, name: "Docking station" }), asset(22, { location: `${CODE}-B`, name: "HDMI cable" })];

  it("sublocations toggle re-queries with include_sublocations and shows the child code after the asset", async () => {
    const { calls } = await open({ children });
    const first = calls.find((c) => c.path === assetsPath())!;
    expect(new URLSearchParams(first.search).get("include_sublocations")).not.toBe("true");
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    const dock = (await screen.findByText("Docking station")).closest("li")!;
    expect(dock).toHaveTextContent(`AT-0021 · Model 21 · ${CODE}-B`);
    const asked = calls.filter((c) => c.path === assetsPath()).map((c) => new URLSearchParams(c.search).get("include_sublocations"));
    expect(asked.at(-1)).toBe("true");
    expect(main()).toHaveTextContent("Includes the assets of 2 sub-locations. Their location is shown after each asset.");
    expect(main()).toHaveTextContent("8 of 8 shown");
    expect(countText()).toHaveTextContent("0 of 8 selected");
    // The assets of the location itself carry no place after them.
    expect(rowBox("Asset 1").closest("li")).not.toHaveTextContent(`· ${CODE}`);
  });

  it("is off by default and says nothing about sub-locations then", async () => {
    await open({ children });
    expect(screen.getByRole("switch", { name: "Include sub-locations" })).not.toBeChecked();
    expect(screen.queryByText(/Includes the assets of/)).toBeNull();
  });

  it("switching drops the selection and says so, so no hidden id is sent", async () => {
    const { calls } = await open({ children });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await screen.findByText("Docking station");
    expect(countText()).toHaveTextContent("0 of 8 selected");
    expect(await screen.findByText("The selection was cleared because the list changed.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(posts(calls, "/api/v1/inbox/items")).toHaveLength(0);
  });
});

describe("LocationPage: long lists", () => {
  it("a list over 50 rows is paged and says so, with Previous and Next", async () => {
    const { calls } = await open({ direct: assets(120) });
    expect(main()).toHaveTextContent("1–50 of 120 shown");
    expect(main()).toHaveTextContent("Page 1 of 3. A long list is shown 50 assets at a time.");
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getAllByRole("checkbox", { name: /^Select Asset/ })).toHaveLength(50);
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Asset 51")).toBeVisible();
    expect(main()).toHaveTextContent("51–100 of 120 shown");
    expect(calls.some((c) => c.path === assetsPath() && new URLSearchParams(c.search).get("page") === "2")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Asset 101")).toBeVisible();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  });

  it("a short list has no paging at all", async () => {
    await open();
    expect(screen.queryByRole("button", { name: "Next page" })).toBeNull();
    expect(screen.queryByText(/A long list is shown/)).toBeNull();
  });

  it("changing the page drops the selection and says so: ids the person no longer sees are never sent", async () => {
    const { calls } = await open({ direct: assets(120) });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    expect(countText()).toHaveTextContent("0 of 120 selected");
    expect(screen.getByText("The selection was cleared because the list changed.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print 0 labels" })).toBeDisabled();
    expect(posts(calls, "/api/v1/inbox/items")).toHaveLength(0);
  });

  it("a note for a cleared selection goes away with the next tick", async () => {
    await open({ direct: assets(120) });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    expect(screen.getByText("The selection was cleared because the list changed.")).toBeVisible();
    await userEvent.click(rowBox("Asset 51"));
    expect(screen.queryByText("The selection was cleared because the list changed.")).toBeNull();
  });

  it("offers Select all N only up to the bulk limit, and then selects every asset of the list", async () => {
    const { calls } = await open({ direct: assets(80) });
    expect(screen.queryByRole("button", { name: /^Select all 80/ })).toBeNull();
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent("50 of 80 selected");
    await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
    await waitFor(() => expect(countText()).toHaveTextContent("80 of 80 selected"));
    // One request for all of them, not one per page.
    expect(calls.filter((c) => c.path === assetsPath() && new URLSearchParams(c.search).get("page_size") === "80")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByText(/Added 80 to the print inbox/);
    expect(addRequests(calls).map((lines) => lines.length)).toEqual([50, 30]);
    const ids = addRequests(calls).flatMap((lines) => lines.map((l) => l.lookup.identifier));
    expect(ids).toHaveLength(80);
    expect(new Set(ids).size).toBe(80);
  });

  it("over the bulk limit there is no Select all N: the page is the unit, and the note says what is true", async () => {
    await open({ direct: assets(150) });
    await userEvent.click(selectAll());
    expect(screen.queryByRole("button", { name: /^Select all 150/ })).toBeNull();
    expect(countText()).toHaveTextContent("50 of 150 selected");
    // A selection never covers more than the shown page: the note says that, not a bound of 100 it can never reach.
    expect(main()).toHaveTextContent("A selection covers the assets of this page, up to 50. Add or print them, then go to the next page.");
    expect(main()).not.toHaveTextContent(/at most 100/);
  });

  it("the whole-list bound is two pages: a list of 100 offers Select all 100, a list of 101 does not", async () => {
    const { calls } = await open({ direct: assets(100) });
    await userEvent.click(selectAll());
    await userEvent.click(screen.getByRole("button", { name: "Select all 100 assets" }));
    await waitFor(() => expect(countText()).toHaveTextContent("100 of 100 selected"));
    expect(calls.filter((c) => c.path === assetsPath() && new URLSearchParams(c.search).get("page_size") === "100")).toHaveLength(1);
  });

  it("a list of 101 offers no Select all N", async () => {
    await open({ direct: assets(101) });
    await userEvent.click(selectAll());
    expect(screen.queryByRole("button", { name: /^Select all 101/ })).toBeNull();
    expect(main()).toHaveTextContent("A selection covers the assets of this page");
  });

  it("a short list says nothing about pages in the selection note", async () => {
    await open({ direct: assets(80) });
    await userEvent.click(selectAll());
    expect(main()).not.toHaveTextContent("A selection covers the assets of this page");
  });

  it("a Select all N that arrives after the page changed does not select anything", async () => {
    let release: (answer: unknown) => void = () => {};
    const slow = new Promise<unknown>((resolve) => (release = resolve));
    const direct = assets(80);
    const normal = assetsRoute({ direct });
    await open(
      { direct },
      {
        [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => (url.searchParams.get("page_size") === "80" ? slow : normal(init, url)),
      },
    );
    await userEvent.click(selectAll());
    await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    await act(async () => release(normal({}, new URL("http://x/?page_size=80&page=1"))));
    await act(async () => {});
    expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    expect(screen.getByRole("checkbox", { name: "Select all" })).not.toBeChecked();
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(0);
  });

  describe("a Select all N that arrives after the person chose something else", () => {
    /** 80 assets, page 1 all ticked, Select all 80 pressed and not answered yet; `answer` lets it arrive. */
    async function pressedAndWaiting() {
      let release: (answer: unknown) => void = () => {};
      const slow = new Promise<unknown>((resolve) => (release = resolve));
      const direct = assets(80);
      const normal = assetsRoute({ direct });
      await open(
        { direct },
        {
          [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => (url.searchParams.get("page_size") === "80" ? slow : normal(init, url)),
        },
      );
      await userEvent.click(selectAll());
      await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
      return async () => {
        await act(async () => release(normal({}, new URL("http://x/?page_size=80&page=1"))));
        await act(async () => {});
      };
    }

    it("keeps a row that was unticked meanwhile unticked", async () => {
      const answer = await pressedAndWaiting();
      await userEvent.click(screen.getAllByRole("checkbox", { checked: true }).at(-1)!);
      expect(countText()).toHaveTextContent("49 of 80 selected");
      await answer();
      expect(countText()).toHaveTextContent("49 of 80 selected");
    });

    it("keeps a selection that was cleared meanwhile empty", async () => {
      const answer = await pressedAndWaiting();
      await userEvent.click(selectAll());
      expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
      await answer();
      expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    });

    it("keeps the ticks made on another page", async () => {
      const answer = await pressedAndWaiting();
      await userEvent.click(screen.getByRole("button", { name: "Next page" }));
      await screen.findByText("Asset 51");
      await userEvent.click(selectAll());
      expect(countText()).toHaveTextContent("30 of 80 selected");
      await answer();
      expect(countText()).toHaveTextContent("30 of 80 selected");
    });

    it("selects nothing on the first page after a trip to the second", async () => {
      const answer = await pressedAndWaiting();
      await userEvent.click(screen.getByRole("button", { name: "Next page" }));
      await screen.findByText("Asset 51");
      await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
      await screen.findByText("Asset 1");
      await answer();
      expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    });
  });

  it("a truncation note is shown when the response is truncated", async () => {
    await open({ truncated: true });
    expect(await screen.findByText(/The list is not complete/)).toBeVisible();
    // Every bound that cuts a read short: the rows, the sub-locations and the number of reads of Snipe-IT.
    expect(main()).toHaveTextContent("at most 1000 assets and 200 sub-locations, and makes at most 24 reads of Snipe-IT, per request");
  });

  it("no truncation note for a complete list", async () => {
    await open();
    expect(screen.queryByText(/The list is not complete/)).toBeNull();
  });

  it("a truncated list offers no Select all N: its total is only what was read", async () => {
    await open({ direct: assets(80), truncated: true });
    await userEvent.click(selectAll());
    expect(screen.queryByRole("button", { name: /^Select all 80/ })).toBeNull();
  });
});

describe("LocationPage: answers that arrive late never replace the current list", () => {
  const defer = () => {
    let resolve: (value: unknown) => void = () => {};
    const promise = new Promise<unknown>((r) => (resolve = r));
    return { promise, resolve };
  };
  const named = (name: string, direct: unknown[]) => assetsRoute({ direct, location: { ...LOCATION, name } as typeof LOCATION });

  it("for another code: scanning a second label while the first is still being read", async () => {
    const first = defer();
    const api = mockApi({
      ...routes(),
      [`GET ${assetsPath("AAA-111")}`]: () => first.promise,
      [`GET ${assetsPath("BBB-222")}`]: named("BBB-222 - Second place", [asset(31, { name: "Second asset" })]),
    });
    const app = await renderApp({ path: "/loc/AAA-111" });
    await act(async () => {
      await app.router.navigate({ to: "/loc/$id", params: { id: "BBB-222" } });
    });
    expect(await screen.findByRole("heading", { level: 1, name: /Second place/ })).toBeVisible();
    await act(async () => first.resolve(named("AAA-111 - First place", [asset(30, { name: "First asset" })])({}, new URL("http://x/"))));
    await act(async () => {});
    expect(screen.getByRole("heading", { level: 1, name: /Second place/ })).toBeVisible();
    expect(screen.queryByText("First asset")).toBeNull();
    expect(screen.getByText("Second asset")).toBeVisible();
    expect(api.calls.length).toBeGreaterThan(0);
  });

  it("for another page: the old page's answer does not replace the new page", async () => {
    const pageOne = defer();
    const normal = assetsRoute({ direct: assets(120) });
    let slowFirst = true;
    mockApi(
      routes(
        { direct: assets(120) },
        {
          [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => {
            // Page 1 is answered at once; page 2 is held, then page 1 is asked again and held longer than page 2.
            if (url.searchParams.get("page") === "1" && !slowFirst) return pageOne.promise;
            slowFirst = false;
            return normal(init, url);
          },
        },
      ),
    );
    await renderApp({ path: `/loc/${CODE}` });
    await screen.findByText("Asset 1");
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Asset 51")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Asset 51")).toBeVisible();
    await act(async () => pageOne.resolve(normal({}, new URL("http://x/?page=1&page_size=50"))));
    await act(async () => {});
    expect(screen.getByText("Asset 51")).toBeVisible();
    expect(screen.queryByText("Asset 1")).toBeNull();
  });

  it("for the switch: the answer without the children does not replace the one with them", async () => {
    const without = defer();
    const normal = assetsRoute({ direct: assets(2), children: [asset(21, { name: "Child asset", location: `${CODE}-B` })] });
    let first = true;
    mockApi(
      routes(
        {},
        {
          [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => {
            if (first) {
              first = false;
              return normal(init, url);
            }
            // Switch on: answered at once. Switch off again later: its stale twin arrives last.
            return url.searchParams.get("include_sublocations") === "true" ? normal(init, url) : without.promise;
          },
        },
      ),
    );
    await renderApp({ path: `/loc/${CODE}` });
    await screen.findByText("Asset 1");
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    expect(await screen.findByText("Child asset")).toBeVisible();
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    expect(await screen.findByText("Child asset")).toBeVisible();
    await act(async () => without.resolve(normal({}, new URL("http://x/?include_sublocations=false"))));
    await act(async () => {});
    expect(screen.getByText("Child asset")).toBeVisible();
    expect(screen.getByRole("switch", { name: "Include sub-locations" })).toBeChecked();
  });
});

describe("LocationPage: the honest states", () => {
  it("notfound shows the code as text and never says Not found in Snipe-IT for an unsent value", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("SH-Z99")}`]: problem(404, "location_not_found", "No location with this code was found.") }));
    await renderApp({ path: "/loc/SH-Z99" });
    expect(await screen.findByRole("heading", { level: 1, name: "No location with this code or ID" })).toBeVisible();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("No location in Snipe-IT has the code or ID “SH-Z99”.");
    expect(within(note).getByText("SH-Z99")).toBeVisible();
    expect(note).toHaveTextContent("Snipe-IT was asked and answered. Check the code on the label, or search for the location by name.");
    expect(screen.getByRole("link", { name: "Search Snipe-IT" })).toHaveAttribute("href", "/integrations/snipeit?q=SH-Z99");
    expect(screen.queryByText(/Not found in Snipe-IT/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("a number on an old label is not called a code: the page cannot tell an ID from a code", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("5")}`]: problem(404, "location_not_found") }));
    await renderApp({ path: "/loc/5" });
    expect(await screen.findByRole("note")).toHaveTextContent("No location in Snipe-IT has the code or ID “5”.");
    expect(screen.getByRole("note")).not.toHaveTextContent("has the code “5”");
  });

  it("a code that cannot be a location code is not looked up, and the page does not claim Snipe-IT searched", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("a b")}`]: problem(422, "location_code_invalid", "This is not a location code.") }));
    await renderApp({ path: "/loc/a%20b" });
    expect(await screen.findByRole("heading", { level: 1, name: "This is not a location code" })).toBeVisible();
    expect(main()).toHaveTextContent("a b");
    expect(main()).toHaveTextContent("It was not sent to Snipe-IT.");
    expect(screen.queryByText(/No location in Snipe-IT/)).toBeNull();
    expect(screen.queryByText(/could not be reached/)).toBeNull();
  });

  it("several lists the structured candidates (id and name, at most 10) and the total and asks which one", async () => {
    const candidates = Array.from({ length: 10 }, (_, i) => ({ id: 20 + i, name: `SH-A01 - Shelf copy ${i + 1}` }));
    mockApi(routes({}, { [`GET ${assetsPath("SH-A01")}`]: problem(409, "app-lookup-ambiguous", "x", { candidates, total: 12 }) }));
    await renderApp({ path: "/loc/SH-A01" });
    expect(await screen.findByRole("heading", { level: 1, name: "Which location?" })).toBeVisible();
    expect(main()).toHaveTextContent("12 locations in Snipe-IT carry the code SH-A01. Choose the one you scanned.");
    const rows = screen.getAllByRole("listitem").filter((li) => within(li).queryByRole("link", { name: /^Open / }));
    expect(rows).toHaveLength(10);
    expect(within(rows[0]!).getByRole("link", { name: "Open SH-A01 - Shelf copy 1 (#20)" })).toHaveAttribute("href", "/loc/20");
    expect(rows[0]).toHaveTextContent("SH-A01 — Shelf copy 1");
    expect(main()).toHaveTextContent("and 2 more");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("two candidates read Two locations", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("SH-A01")}`]: problem(409, "app-lookup-ambiguous", "x", { candidates: [{ id: 1, name: "SH-A01 - Shelf A01" }, { id: 3, name: "SH-A01 - Shelf A01 (old)" }], total: 2 }) }));
    await renderApp({ path: "/loc/SH-A01" });
    expect(await screen.findByText(/Two locations in Snipe-IT carry the code/)).toBeVisible();
    expect(main()).not.toHaveTextContent("more");
  });

  it("a long candidate name wraps instead of overflowing", async () => {
    const name = `SH-A01 - ${"very-long-title-".repeat(30)}`;
    mockApi(routes({}, { [`GET ${assetsPath("SH-A01")}`]: problem(409, "app-lookup-ambiguous", "x", { candidates: [{ id: 4, name }], total: 1 }) }));
    await renderApp({ path: "/loc/SH-A01" });
    expect(await screen.findByText(/very-long-title-/)).toHaveClass("[overflow-wrap:anywhere]");
  });

  it("a 422 app-lookup-too-broad shows the calm 'use a longer code' notice (not the down state)", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("SH")}`]: problem(422, "app-lookup-too-broad", "x") }));
    await renderApp({ path: "/loc/SH" });
    expect(await screen.findByRole("heading", { level: 1, name: "The code is too short for Snipe-IT" })).toBeVisible();
    expect(main()).toHaveTextContent("This code matches too many locations in Snipe-IT to tell them apart. Scan the label again or use a longer code: SH");
    expect(screen.queryByText(/could not be reached/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("down says Snipe-IT could not be reached, and that this is not Not found", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(502, "integration_lookup_failed", "The integration failed or could not be reached.") }));
    await renderApp({ path: `/loc/${CODE}` });
    expect(await screen.findByRole("heading", { level: 1, name: "Snipe-IT could not be reached" })).toBeVisible();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent(`The location “${CODE}” could not be looked up.`);
    expect(note).toHaveTextContent("Snipe-IT did not answer, so nothing is known about this code. This is not “not found”.");
    expect(screen.getByRole("link", { name: "Open the Snipe-IT connection" })).toHaveAttribute("href", "/settings/integrations/snipeit/connection");
    expect(screen.queryByText(/No location/)).toBeNull();
  });

  it("the down note carries the warning triangle, not the info circle", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(502, "integration_lookup_failed") }));
    await renderApp({ path: `/loc/${CODE}` });
    const note = await screen.findByRole("note");
    expect(note.querySelector("svg path[d^='M12 3 2 20']")).not.toBeNull();
    expect(note.querySelector("svg circle")).toBeNull();
  });

  it("Try again asks Snipe-IT again, and the page then shows the location", async () => {
    let answers = 0;
    const { calls } = mockApi(
      routes(
        {},
        {
          [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => (++answers === 1 ? problem(502, "integration_lookup_failed") : assetsRoute()(init, url)),
        },
      ),
    );
    await renderApp({ path: `/loc/${CODE}` });
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: new RegExp(CODE) })).toBeVisible();
    expect(calls.filter((c) => c.path === assetsPath())).toHaveLength(2);
  });

  it("Snipe-IT that is not set up is its own message, with the way to Settings", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(503, "integration_not_configured", "Snipe-IT is not configured") }));
    await renderApp({ path: `/loc/${CODE}` });
    expect(await screen.findByRole("heading", { level: 1, name: "Snipe-IT is not set up" })).toBeVisible();
    expect(main()).toHaveTextContent("so this location cannot be shown");
    expect(screen.getByRole("link", { name: "Open Settings › Integrations" })).toHaveAttribute("href", "/settings/integrations");
    expect(screen.queryByText(/could not be reached/)).toBeNull();
    expect(screen.queryByText(/No location in Snipe-IT/)).toBeNull();
  });

  it("offers the settings for a Snipe-IT that is not set up only to an admin", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(503, "integration_not_configured", "Snipe-IT is not configured") }));
    await renderApp({ path: `/loc/${CODE}`, session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { level: 1, name: "Snipe-IT is not set up" })).toBeVisible();
    expect(within(main()).queryByRole("link", { name: "Open Settings › Integrations" })).toBeNull();
    expect(main()).toHaveTextContent("Ask an admin to set up Snipe-IT.");
  });

  it("a hub that cannot be reached is not blamed on Snipe-IT", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: () => Promise.reject(new TypeError("Failed to fetch")) }));
    await renderApp({ path: `/loc/${CODE}` });
    expect(await screen.findByRole("alert")).toHaveTextContent("The server cannot be reached.");
    expect(screen.queryByText(/Snipe-IT could not be reached/)).toBeNull();
  });

  it("any other failure is a calm 'could not be loaded' with Try again", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(500, "internal_error") }));
    await renderApp({ path: `/loc/${CODE}` });
    expect(await screen.findByRole("alert")).toHaveTextContent("The location could not be loaded.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("shows Loading… while the answer is on its way", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: () => new Promise<never>(() => {}) }));
    await renderApp({ path: `/loc/${CODE}` });
    expect(await within(main()).findByText("Loading…")).toBeVisible();
  });

  it("without Snipe-IT as a lookup app the page says it is not set up, not that no item has this ID", async () => {
    const api = mockApi({});
    await renderApp({ path: `/loc/${CODE}`, info: { integrations: INFO.integrations.filter((i) => i.name !== "snipeit") } });
    expect(await screen.findByRole("heading", { level: 1, name: "Snipe-IT is not set up" })).toBeVisible();
    expect(main()).toHaveTextContent("Snipe-IT is not set up yet, so this location cannot be shown.");
    expect(screen.getByRole("link", { name: "Open Settings › Integrations" })).toHaveAttribute("href", "/settings/integrations");
    expect(screen.queryByText(/No item has this ID/)).toBeNull();
    // Nothing was sent to the location route: there is no Snipe-IT to ask.
    expect(api.calls.some((c) => c.path === assetsPath())).toBe(false);
  });
});

// By test id, not through the region: while the controls are open the page behind them is hidden from the roles.
const printLine = () => screen.getByTestId("print-line");
const QL_B = { ...PRINTER_B, paused: false };
const BATCH_B = `/api/v1/print/${PRINTER_B.id}/batch`;
const twoPrinters = (extra: Record<string, unknown> = {}) => ({
  "GET /api/v1/printers": [PRINTER_A, QL_B],
  [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id),
  [`POST ${BATCH_B}`]: { batch_id: BATCH, printer_id: PRINTER_B.id, queued_at: "2026-11-04T10:00:00Z", job_ids: [JOB] },
  ...extra,
});
const change = () => screen.getByRole("button", { name: "Change printer and layout" });
const closeChange = async () => {
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
};
const defer = () => {
  let resolve: (value: unknown) => void = () => {};
  const promise = new Promise<unknown>((r) => (resolve = r));
  return { promise, resolve };
};
const ACCEPTED = { results: [{ index: 0, item_id: "x", outcome: "parked", duplicate: false }], revision: 1 };

describe("LocationPage: where it prints (#236, finding 1)", () => {
  it("says printer, tape and layout in one line directly above the action buttons", async () => {
    await open();
    expect(printLine()).toHaveTextContent("Prints on Workshop PT-P750W · 12 mm tape · QR code, code and title");
    const add = screen.getByRole("button", { name: "Add to print inbox" });
    expect(printLine().compareDocumentPosition(add) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Closed until asked for: no controls in the way.
    expect(screen.queryByRole("combobox", { name: "Printer" })).toBeNull();
  });

  it("Change opens the same printer and layout controls as the item page", async () => {
    await open({}, twoPrinters());
    await userEvent.click(change());
    const dialog = await screen.findByRole("dialog", { name: "Printer and layout" });
    const printer = within(dialog).getByRole("combobox", { name: "Printer" });
    const layout = within(dialog).getByRole("combobox", { name: "Layout" });
    expect(printer).toHaveValue(PRINTER_A.id);
    expect(layout).toHaveValue("qr_two_lines");
    expect(within(layout).getAllByRole("option").map((o) => (o as HTMLOptionElement).value)).toContain("qr_only");
  });

  it("one setting for Print N labels and for the location's own label, and the printer is remembered like on the item page", async () => {
    const { calls } = await open({}, twoPrinters());
    await userEvent.click(change());
    const dialog = await screen.findByRole("dialog", { name: "Printer and layout" });
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Printer" }), PRINTER_B.id);
    await waitFor(() => expect(localStorage.getItem("lph.printer")).toBe(PRINTER_B.id));
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Layout" }), "qr_only");
    expect(printLine()).toHaveTextContent("Prints on Office QL-820NWB · 12 mm roll · QR code only");
    await closeChange();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Print 1 label" }));
    await screen.findByText(/Sent to Office QL-820NWB/);
    await userEvent.click(screen.getByRole("button", { name: "Print a label for this location" }));
    await waitFor(() => expect(posts(calls, BATCH_B)).toHaveLength(2));
    const bodies = posts(calls, BATCH_B) as { items: { content_type: string; lookup: { identifier: string } }[] }[];
    expect(bodies.map((b) => [b.items[0]!.lookup.identifier, b.items[0]!.content_type])).toEqual([
      ["AT-0001", "qr_only"],
      ["loc:7", "qr_only"],
    ]);
    expect(posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`)).toHaveLength(0);
  });

  it("the choice stays when the page or the sub-locations switch changes", async () => {
    await open({ direct: assets(120), children: [asset(201, { name: "Child asset", location: `${CODE}-B` })] });
    await userEvent.click(change());
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Layout" }), "qr_only");
    await closeChange();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    expect(printLine()).toHaveTextContent("QR code only");
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await screen.findByText("Asset 1");
    expect(printLine()).toHaveTextContent("QR code only");
  });

  it("a page printer cannot print here: the reason stands in the line with the way out, Add still works", async () => {
    await open({}, { "GET /api/v1/printers": [PAGE_PRINTER], [`GET /api/v1/printers/${PAGE_PRINTER.id}/status`]: pageStatus(PAGE_PRINTER.id) }, { printable: false });
    await userEvent.click(rowBox("Asset 1"));
    await waitFor(() => expect(printLine()).toHaveTextContent("Office laser is a page printer: it prints onto sheets from the print inbox. Use “Add to print inbox”."));
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
    expect(change()).toBeEnabled();
  });

  it("a roll the hub cannot print on says so in the line, and Change is the way out", async () => {
    await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { media_kind: "die_cut", tape_width_mm: 29, label_length_mm: 90 }) }, { printable: false });
    await waitFor(() => expect(printLine()).toHaveTextContent("The roll in Workshop PT-P750W cannot be printed on yet. Choose another printer with “Change”."));
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeDisabled();
    expect(change()).toBeEnabled();
  });

  it("without a printer the line says what still works and Change has nothing to open", async () => {
    await open({}, { "GET /api/v1/printers": [] }, { printable: false });
    await waitFor(() => expect(printLine()).toHaveTextContent("No printer is set up, so labels can only be added to the print inbox."));
    expect(change()).toBeDisabled();
  });

  it("a read key: the line names the key, Change is off", async () => {
    mockApi(routes());
    await renderApp({ path: `/loc/${CODE}`, session: { ...SIGNED_IN, scope: "read" } });
    await screen.findByText("Asset 1");
    expect(printLine()).toHaveTextContent("Printing needs a print or admin key.");
    expect(change()).toBeDisabled();
  });

  it("on a phone tape and layout are their own line, never cut: only a long printer name is", async () => {
    await open();
    const [head, rest] = Array.from(printLine().querySelectorAll("span:not(.hidden)"));
    expect(head).toHaveClass("block", "truncate");
    expect(head).toHaveTextContent("Prints on Workshop PT-P750W");
    expect(rest).toHaveClass("block");
    expect(rest).not.toHaveClass("truncate");
    expect(rest).toHaveTextContent("12 mm tape · QR code, code and title");
    // From sm on the whole thing is one line, cut only there.
    expect(printLine()).toHaveClass("sm:truncate");
  });
});

describe("LocationPage: one press sends once (#236, findings 2, 8, 10)", () => {
  it("a double press on Add to print inbox sends each asset once", async () => {
    const { calls } = await open();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    const add = screen.getByRole("button", { name: "Add to print inbox" });
    // Both presses in one tick: nothing has re-rendered between them, so only a guard that is not state can hold.
    await act(async () => {
      add.click();
      add.click();
    });
    expect(await screen.findByText(/Added 2 to the print inbox/)).toBeVisible();
    expect(addRequests(calls)).toHaveLength(1);
  });

  it("a double press on Print sends one batch", async () => {
    const { calls } = await open();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    const print = screen.getByRole("button", { name: "Print 2 labels" });
    await act(async () => {
      print.click();
      print.click();
    });
    await screen.findByText(/Sent to Workshop PT-P750W/);
    expect(posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`)).toHaveLength(1);
  });

  it("Add and Print share one guard: while one is sending the other waits, and the bar says it is sending", async () => {
    const batch = defer();
    const { calls } = await open({}, { [`POST /api/v1/print/${PRINTER_A.id}/batch`]: () => batch.promise });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Print 1 label" }));
    expect(await within(bar().parentElement!).findByText("Sending 1 label…")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeDisabled();
    await act(async () => batch.resolve({ batch_id: BATCH, printer_id: PRINTER_A.id, queued_at: "2026-11-04T10:00:00Z", job_ids: [JOB] }));
    await screen.findByText(/Sent to Workshop PT-P750W/);
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
    expect(posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`)).toHaveLength(1);
  });

  it("a retry of the same press reuses the key of each line, and every line has its own", async () => {
    let requests = 0;
    const { calls } = await open({}, { "POST /api/v1/inbox/items": () => (++requests === 1 ? problem(500, "internal_error") : ACCEPTED) });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByText(/Added 2 to the print inbox/);
    const [first, retry] = addRequests(calls);
    expect(retry!.map((l) => l.idempotency_key)).toEqual(first!.map((l) => l.idempotency_key));
    expect(new Set(first!.map((l) => l.idempotency_key)).size).toBe(2);
  });

  it("a retry with another layout is another request, so it gets another key", async () => {
    let requests = 0;
    const { calls } = await open({}, twoPrinters({ "POST /api/v1/inbox/items": () => (++requests === 1 ? problem(500, "internal_error") : ACCEPTED) }));
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByRole("alert");
    await userEvent.click(change());
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Layout" }), "qr_only");
    await closeChange();
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByText(/Added 1 to the print inbox/);
    const keys = addRequests(calls).map((lines) => lines[0]!.idempotency_key);
    expect(keys).toHaveLength(2);
    expect(keys[1]).not.toBe(keys[0]);
  });
});

describe("LocationPage: the result is where the person is (#236, finding 3)", () => {
  it("the outcome sits in the sticky bar area, announced politely", async () => {
    await open();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    const result = await screen.findByText(/Added 1 to the print inbox/);
    const area = bar().parentElement!;
    expect(area).toHaveClass("sticky");
    expect(area).toContainElement(result);
    expect(result.closest("[role=status]")).not.toBeNull();
    expect(result.closest("[aria-live=assertive]")).toBeNull();
  });

  it("a refusal is in the bar area too, as an alert", async () => {
    await open({}, { [`POST /api/v1/print/${PRINTER_A.id}/batch`]: problem(409, "printer_offline", "The printer is offline.") });
    await userEvent.click(screen.getByRole("button", { name: "Print a label for this location" }));
    const alert = await screen.findByRole("alert");
    expect(bar().parentElement).toContainElement(alert);
  });
});

describe("LocationPage: a result for a list that is gone (#236, findings 8 and 10)", () => {
  it("an add that finishes on another page is announced as the earlier list's, and the new ticks stay", async () => {
    const gate = defer();
    await open({ direct: assets(120) }, { "POST /api/v1/inbox/items": () => gate.promise });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    await userEvent.click(rowBox("Asset 51"));
    await act(async () => gate.resolve(ACCEPTED));
    expect(await screen.findByText("Added 1 to the print inbox, from the list you left.")).toBeVisible();
    expect(countText()).toHaveTextContent("1 of 120 selected");
    expect(rowBox("Asset 51")).toBeChecked();
    expect(screen.queryByText(/^Added 1 to the print inbox\./)).toBeNull();
  });

  it("the same asset ticked again in the list after the switch stays ticked when the earlier add finishes", async () => {
    const gate = defer();
    await open({ children: [asset(21, { name: "Docking station", location: `${CODE}-B` })] }, { "POST /api/v1/inbox/items": () => gate.promise });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await screen.findByText("Docking station");
    await userEvent.click(rowBox("Asset 1"));
    await act(async () => gate.resolve(ACCEPTED));
    expect(await screen.findByText("Added 1 to the print inbox, from the list you left.")).toBeVisible();
    expect(rowBox("Asset 1")).toBeChecked();
    expect(countText()).toHaveTextContent("1 of 7 selected");
  });

  it("a failed add on another page does not touch the new list's ticks either", async () => {
    const gate = defer();
    await open({ direct: assets(120) }, { "POST /api/v1/inbox/items": () => gate.promise });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    await userEvent.click(rowBox("Asset 52"));
    await act(async () => gate.resolve(problem(500, "internal_error")));
    expect(await screen.findByRole("alert")).toHaveTextContent("from the list you left");
    expect(rowBox("Asset 52")).toBeChecked();
    expect(countText()).toHaveTextContent("1 of 120 selected");
  });

  it("a print that finishes on another page is announced as the earlier list's", async () => {
    const batch = defer();
    await open({ direct: assets(120) }, { [`POST /api/v1/print/${PRINTER_A.id}/batch`]: () => batch.promise });
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Print 1 label" }));
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    await userEvent.click(rowBox("Asset 51"));
    await act(async () => batch.resolve({ batch_id: BATCH, printer_id: PRINTER_A.id, queued_at: "2026-11-04T10:00:00Z", job_ids: [JOB] }));
    expect(await screen.findByText(/Sent to Workshop PT-P750W, from the list you left\./)).toBeVisible();
    expect(countText()).toHaveTextContent("1 of 120 selected");
    expect(rowBox("Asset 51")).toBeChecked();
  });

  it("a Select all N that arrives after the sub-locations switch changed selects nothing", async () => {
    const slow = defer();
    const direct = assets(80);
    const children = [asset(201, { name: "Docking station", location: `${CODE}-B` })];
    const normal = assetsRoute({ direct, children });
    await open(
      { direct, children },
      {
        [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) =>
          url.searchParams.get("page_size") === "80" && url.searchParams.get("include_sublocations") !== "true" ? slow.promise : normal(init, url),
      },
    );
    await userEvent.click(selectAll());
    await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await waitFor(() => expect(main()).toHaveTextContent("1–50 of 81 shown"));
    await act(async () => slow.resolve(normal({}, new URL("http://x/?page_size=80&page=1"))));
    await act(async () => {});
    expect(countText()).toHaveTextContent("0 of 81 selected");
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(0);
  });
});

describe("LocationPage: a selection that reaches past the page never hides what it sends (#236, N1)", () => {
  const selectEveryAsset = async () => {
    await userEvent.click(selectAll());
    await userEvent.click(screen.getByRole("button", { name: "Select all 80 assets" }));
    await waitFor(() => expect(countText()).toHaveTextContent("80 of 80 selected"));
  };

  it("Select all N says that part of the selection is on the other page", async () => {
    await open({ direct: assets(80) });
    await selectEveryAsset();
    expect(countText()).toHaveTextContent("80 of 80 selected, 30 of them on the other page");
    expect(selectAll()).toBeChecked();
    expect(screen.getByRole("button", { name: "Print 80 labels" })).toBeEnabled();
  });

  it("unticking the box clears the whole selection, the hidden part included", async () => {
    await open({ direct: assets(80) });
    await selectEveryAsset();
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    expect(countText()).not.toHaveTextContent("other page");
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Print 0 labels" })).toBeDisabled();
  });

  it("unticking one row removes only that row, the box reads mixed, and the hidden part stays and is said", async () => {
    const { calls } = await open({ direct: assets(80) });
    await selectEveryAsset();
    await userEvent.click(rowBox("Asset 3"));
    expect(countText()).toHaveTextContent("79 of 80 selected, 30 of them on the other page");
    expect(selectAll()).toBePartiallyChecked();
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByText(/Added 79 to the print inbox/);
    const ids = addRequests(calls).flatMap((lines) => lines.map((l) => l.lookup.identifier));
    expect(ids).toHaveLength(79);
    expect(ids).not.toContain("AT-0003");
  });

  it("unticking every shown row one by one leaves the hidden ones named, not silent", async () => {
    await open({ direct: assets(80) });
    await selectEveryAsset();
    for (let n = 1; n <= 50; n += 1) await userEvent.click(rowBox(`Asset ${n}`));
    expect(countText()).toHaveTextContent("30 of 80 selected, 30 of them on the other page");
    expect(selectAll()).toBePartiallyChecked();
    // Nothing is sent that the text does not name: the 30 are what Print would send, and the label says so.
    expect(screen.getByRole("button", { name: "Print 30 labels" })).toBeEnabled();
    expect(selectAll()).not.toBeChecked();
    // Nothing is ticked on screen, only hidden assets are left: one click on the box clears them.
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    expect(countText()).not.toHaveTextContent("other page");
    expect(screen.getByRole("button", { name: "Print 0 labels" })).toBeDisabled();
  }, 30_000);

  it("a page that is all ticked but not the whole list reads mixed, and the box still clears it", async () => {
    await open({ direct: assets(120) });
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent("50 of 120 selected");
    expect(selectAll()).toBePartiallyChecked();
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent("0 of 120 selected");
  });

  it("some shown rows ticked: the box selects the rest of the page, ticks made on the page stay", async () => {
    await open({ direct: assets(120) });
    await userEvent.click(rowBox("Asset 2"));
    await userEvent.click(selectAll());
    expect(countText()).toHaveTextContent("50 of 120 selected");
  });

  it("changing the page drops the hidden part too, and says nothing about another page", async () => {
    await open({ direct: assets(80) });
    await selectEveryAsset();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await screen.findByText("Asset 51");
    expect(countText()).toHaveTextContent(/(^|\D)0 of 80 selected/);
    expect(countText()).not.toHaveTextContent("other page");
  });

  it("turning the sub-locations switch drops the hidden part too", async () => {
    await open({ direct: assets(80), children: [asset(201, { name: "Docking station", location: `${CODE}-B` })] });
    await selectEveryAsset();
    await userEvent.click(screen.getByRole("switch", { name: "Include sub-locations" }));
    await waitFor(() => expect(main()).toHaveTextContent("1–50 of 81 shown"));
    expect(countText()).toHaveTextContent("0 of 81 selected");
    expect(screen.getByRole("button", { name: "Print 0 labels" })).toBeDisabled();
  });

  it("what Print sends is exactly what the count and the tick say", async () => {
    const { calls } = await open({ direct: assets(80) });
    await selectEveryAsset();
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Print 79 labels" }));
    await screen.findByText(/Sent to Workshop PT-P750W/);
    const [body] = posts(calls, `/api/v1/print/${PRINTER_A.id}/batch`) as { items: { lookup: { identifier: string } }[] }[];
    expect(body!.items).toHaveLength(79);
    expect(body!.items.map((i) => i.lookup.identifier)).not.toContain("AT-0001");
  });
});

describe("LocationPage: keys and the printer's state outlive a failed read (#236, N3, N4)", () => {
  it("the keys of a failed press survive a failed read of another page", async () => {
    let first = true;
    let pageTwoReads = 0;
    const normal = assetsRoute({ direct: assets(120) });
    const { calls } = await open(
      { direct: assets(120) },
      {
        "POST /api/v1/inbox/items": () => (first ? ((first = false), problem(500, "internal_error")) : ACCEPTED),
        [`GET ${assetsPath()}`]: (init: RequestInit, url: URL) => (url.searchParams.get("page") === "2" && ++pageTwoReads === 1 ? problem(500, "internal_error") : normal(init, url)),
      },
    );
    await userEvent.click(rowBox("Asset 1"));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await screen.findByText("Asset 51");
    await userEvent.click(screen.getByRole("button", { name: "Previous page" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: /^Select Asset 1 / }));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await screen.findByText(/Added 1 to the print inbox/);
    const [failed, retry] = addRequests(calls);
    expect(retry![0]!.idempotency_key).toBe(failed![0]!.idempotency_key);
  });

  it("a tape change while the page is open shows in the line after Change is pressed", async () => {
    let tape = 12;
    await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: () => status(PRINTER_A.id, { tape_loaded: `${tape}mm laminated`, tape_width_mm: tape }) });
    expect(printLine()).toHaveTextContent("12 mm tape");
    tape = 24;
    await userEvent.click(change());
    await waitFor(() => expect(printLine()).toHaveTextContent("24 mm tape"));
  });

  it("a tape change shows when the window is entered again", async () => {
    let tape = 12;
    await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: () => status(PRINTER_A.id, { tape_loaded: `${tape}mm laminated`, tape_width_mm: tape }) });
    tape = 24;
    await act(async () => {
      window.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(printLine()).toHaveTextContent("24 mm tape"));
  });

  it("a printer that goes offline keeps the line and gets a warning after it, and printing is not taken away", async () => {
    let online = true;
    await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: () => status(PRINTER_A.id, { online }) });
    expect(printLine()).toHaveTextContent("Prints on Workshop PT-P750W · 12 mm tape · QR code, code and title");
    expect(printLine()).not.toHaveTextContent("Not reachable");
    online = false;
    await userEvent.click(change());
    await waitFor(() => expect(printLine()).toHaveTextContent("Not reachable when last checked. A print may be refused."));
    // Printer, tape and layout stay in the line: the warning is added, it does not replace them.
    expect(printLine()).toHaveTextContent("Prints on Workshop PT-P750W · 12 mm tape · QR code, code and title");
    await closeChange();
    expect(screen.getByRole("button", { name: "Print a label for this location" })).toBeEnabled();
  });

  it("a status that cannot be read keeps printer and layout, claims no tape it does not know, and warns the same way", async () => {
    await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: problem(502, "printer_unreachable") }, { printable: false });
    // A server error is asked again twice before it counts as failed.
    await waitFor(() => expect(printLine()).toHaveTextContent("Not reachable when last checked. A print may be refused."), { timeout: 8000 });
    expect(printLine()).toHaveTextContent("Prints on Workshop PT-P750W · QR code, code and title");
    expect(printLine()).not.toHaveTextContent("mm tape");
  }, 15_000);

  it("pressing Change while the status is being read does not start the read again", async () => {
    const slow = defer();
    let slowOn = false;
    const { calls } = await open({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: () => (slowOn ? slow.promise : status(PRINTER_A.id)) });
    const reads = () => calls.filter((c) => c.path === `/api/v1/printers/${PRINTER_A.id}/status`).length;
    slowOn = true;
    const before = reads();
    await userEvent.click(change());
    await waitFor(() => expect(reads()).toBe(before + 1));
    await closeChange();
    await userEvent.click(change());
    await closeChange();
    expect(reads()).toBe(before + 1);
    await act(async () => slow.resolve(status(PRINTER_A.id)));
  });
});

describe("LocationPage: German", () => {
  it("is complete in German, with du", async () => {
    mockApi(routes());
    await renderApp({ path: `/loc/${CODE}`, language: "de" });
    expect(await screen.findByRole("heading", { level: 2, name: "Assets hier" })).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "Alle auswählen" })).toBeVisible();
    expect(screen.getByRole("switch", { name: "Unterstandorte einbeziehen" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Etikett für diesen Standort drucken" })).toBeVisible();
    expect(screen.getByRole("button", { name: "0 Etiketten drucken" })).toBeVisible();
    expect(screen.getByRole("button", { name: "In den Druck-Eingang" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Auswahl" })).toHaveTextContent("0 von 6 ausgewählt");
    expect(main()).toHaveTextContent("6 von 6 angezeigt");
    expect(main()).toHaveTextContent("Unterstandorte");
  });

  it("says where it prints, and what Change opens, in German", async () => {
    mockApi(routes());
    await renderApp({ path: `/loc/${CODE}`, language: "de" });
    await screen.findByText("Asset 1");
    await waitFor(() => expect(printLine()).toHaveTextContent("Druckt auf Workshop PT-P750W · 12 mm Band · QR-Code, Code und Titel"));
    await userEvent.click(screen.getByRole("button", { name: "Drucker und Layout ändern" }));
    expect(await screen.findByRole("dialog", { name: "Drucker und Layout" })).toBeVisible();
  });

  it("the offline warning is German too, after the line", async () => {
    mockApi(routes({}, { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { online: false }) }));
    await renderApp({ path: `/loc/${CODE}`, language: "de" });
    await screen.findByText("Asset 1");
    await waitFor(() => expect(printLine()).toHaveTextContent("Druckt auf Workshop PT-P750W · 12 mm Band · QR-Code, Code und Titel"));
    expect(printLine()).toHaveTextContent("Bei der letzten Prüfung nicht erreichbar. Ein Druck kann abgelehnt werden.");
  });

  it("the not-found state in German names the code and does not claim a search that did not happen", async () => {
    mockApi(routes({}, { [`GET ${assetsPath("SH-Z99")}`]: problem(404, "location_not_found") }));
    await renderApp({ path: "/loc/SH-Z99", language: "de" });
    expect(await screen.findByRole("heading", { level: 1, name: "Kein Standort mit diesem Code oder dieser ID" })).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent("Kein Standort in Snipe-IT hat den Code oder die ID „SH-Z99“.");
  });

  it("the down state in German says Snipe-IT could not be reached, not that nothing was found", async () => {
    mockApi(routes({}, { [`GET ${assetsPath()}`]: problem(502, "integration_lookup_failed") }));
    await renderApp({ path: `/loc/${CODE}`, language: "de" });
    expect(await screen.findByRole("heading", { level: 1, name: "Snipe-IT ist nicht erreichbar" })).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent("Das ist nicht „nicht gefunden“.");
  });
});
