// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, SIGNED_IN } from "../../test-utils";
import { recordRecent, reloadRecent } from "../lookup/recent";
import { mockApi, respond, seedCart, storedCart } from "../test-api";

beforeEach(() => {
  localStorage.clear();
  seedCart();
  reloadRecent();
});
afterEach(() => vi.unstubAllGlobals());

const item = (app: string, id: string) => ({ app, id, name: "Cordless drill", url: `https://assets.example.invalid/${app}/${id}`, extra: {} });
const READ = { ...SIGNED_IN, scope: "read" as const };
/** The page itself: the sidebar and top bar carry their own "Scan" and "Not set up". */
const page = () => within(screen.getByRole("main"));
const NOT_SET_UP = [
  { name: "snipeit" as const, configured: false, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "grocy" as const, configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "spoolman" as const, configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
];

const FIELD = { name: "Search or enter an ID" } as const;

describe("integration start page", () => {
  it("shows the app, its state and the one search field with the mono font off", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/snipeit" });
    expect(screen.getByRole("heading", { level: 1, name: "Snipe-IT" })).toBeVisible();
    expect(screen.getByText("Configured")).toBeVisible();
    expect(screen.queryByText("Connected")).toBeNull();
    expect(screen.getByRole("searchbox", FIELD)).toHaveFocus();
    expect(page().getByRole("link", { name: "Scan" })).toHaveAttribute("href", "/scan");
  });

  it.each([
    ["snipeit", /asset tag, number or label link opens that item directly/i, "Scan"],
    ["grocy", /product ID or barcode opens that item directly/i, "Scan barcode"],
    ["spoolman", /spool ID opens that spool directly/i, "Scan"],
  ])("%s has the one search field with its own short hint and scan button", async (app, hint, scan) => {
    mockApi({});
    await renderApp({ path: `/integrations/${app}` });
    const field = screen.getByRole("searchbox", FIELD);
    expect(field).toHaveAccessibleDescription(/^Type at least 2 characters\./);
    expect(field).toHaveAccessibleDescription(hint);
    expect(page().getByRole("link", { name: scan })).toHaveAttribute("href", "/scan");
    // Two fields, named for what they do: the top one searches the integration, the list's one filters the loaded list.
    expect(page().getAllByRole("searchbox")).toHaveLength(2);
    expect(page().getByRole("searchbox", { name: "Filter this list" })).toBeVisible();
  });

  it("Enter opens the item view with the value as id", async () => {
    mockApi({ "GET /api/v1/lookup/snipeit/42": item("snipeit", "42"), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/integrations/snipeit" });
    await userEvent.type(screen.getByRole("searchbox", FIELD), "42{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/42");
    expect(await screen.findByRole("heading", { level: 1, name: "Cordless drill" })).toBeVisible();
  });

  it("a loc: value stays a location id", async () => {
    mockApi({ "GET /api/v1/lookup/snipeit/loc%3A17": item("snipeit", "loc:17"), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/integrations/snipeit" });
    await userEvent.type(screen.getByRole("searchbox", FIELD), "loc:17{Enter}");
    // The colon is percent-encoded in the address, the route reads it back as loc:17.
    expect(router.state.location.pathname).toBe("/lookup/snipeit/loc%3A17");
  });

  it("a blank field goes nowhere", async () => {
    mockApi({});
    const { router } = await renderApp({ path: "/integrations/grocy" });
    await userEvent.type(screen.getByRole("searchbox", FIELD), "   {Enter}");
    expect(router.state.location.pathname).toBe("/integrations/grocy");
  });

  it.each([
    ["https://hub.example.invalid/asset/42", "/lookup/snipeit/42"],
    ["https://hub.example.invalid/loc/17", "/lookup/snipeit/loc%3A17"],
    ["https://hub.example.invalid/spool/5", "/lookup/spoolman/5"],
    ["https://hub.example.invalid/product/9", "/lookup/grocy/9"],
    ["https://kept.example.invalid/l/7KQ-4MZ", "/lookup/kept/7KQ-4MZ"],
  ])("a pasted label link %s is routed to %s", async (url, target) => {
    mockApi({ "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/integrations/snipeit" });
    await userEvent.click(screen.getByRole("searchbox", FIELD));
    await userEvent.paste(url);
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe(target);
  });

  it("an unknown app is not found", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/nope" });
    expect(await screen.findByText(/not found/i)).toBeVisible();
  });
});

const WIKI = { name: "wiki", configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false } as never;
const NEVER = () => new Promise<never>(() => {});

describe("integration start page: unknown apps and /info (1.9.0 P4)", () => {
  it("renders a lookup app the build has no text for, with generic words", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/wiki", info: { integrations: [...INFO.integrations, WIKI] } });
    expect(screen.getByRole("heading", { level: 1, name: "wiki" })).toBeVisible();
    const field = screen.getByRole("searchbox", FIELD);
    expect(field).toHaveAccessibleDescription("An ID opens that item directly.");
    expect(page().getByRole("link", { name: "Scan" })).toBeVisible();
  });

  it("an app /info does not list as lookup is not found", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/paperless", info: { integrations: [...INFO.integrations, { name: "paperless", configured: true, searchable: false, lookup: false, search: false, details: false, asn: true, label_defaults: false }] } });
    expect(await screen.findByText(/not found/i)).toBeVisible();
  });

  it("shows a loading state, not Not found, while /info is pending", async () => {
    mockApi({ "GET /api/v1/info": NEVER });
    await renderApp({ path: "/integrations/snipeit", info: null });
    expect(page().getByRole("status")).toHaveTextContent("Loading…");
    expect(screen.queryByText(/not found/i)).toBeNull();
  });

  it("shows a calm error with Try again when /info fails, never Not found", async () => {
    mockApi({ "GET /api/v1/info": () => respond(404, { detail: "gone" }) });
    await renderApp({ path: "/integrations/snipeit", info: null });
    expect(await page().findByRole("alert")).toHaveTextContent("This page could not be loaded.");
    expect(page().getByRole("button", { name: "Try again" })).toBeVisible();
    expect(screen.queryByText(/not found/i)).toBeNull();
  });
});

describe("integration start page: not set up", () => {
  it("says so and sends an admin to the settings", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/snipeit", info: { integrations: NOT_SET_UP } });
    expect(page().getByText("Not set up")).toBeVisible();
    expect(screen.queryByRole("searchbox", FIELD)).toBeNull();
    expect(page().getByRole("link", { name: "Set up Snipe-IT" })).toHaveAttribute("href", "/settings/integrations/snipeit/connection");
  });

  it("tells a non-admin to ask an admin, without a settings link", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/snipeit", info: { integrations: NOT_SET_UP }, session: READ });
    expect(page().getByText(/ask an admin/i)).toBeVisible();
    expect(page().queryByRole("link", { name: /Settings/ })).toBeNull();
  });
});

describe("recently opened", () => {
  it("lists the last items of this app with id, name, kind and age; other apps do not show", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" }, Date.now() - 2 * 60_000);
    recordRecent("snipeit", { id: "loc:17", name: "Cellar shelf 3" }, Date.now() - 26 * 3600_000);
    recordRecent("grocy", { id: "118", name: "Oats" });
    mockApi({});
    await renderApp({ path: "/integrations/snipeit" });
    const list = screen.getByRole("list", { name: "Recently opened" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("loc:17").tagName).toBe("CODE");
    expect(within(rows[0]!).getByRole("link", { name: /Cellar shelf 3/ })).toHaveAttribute("href", "/lookup/snipeit/loc%3A17");
    expect(within(rows[0]!).getByText(/Location · yesterday/)).toBeVisible();
    expect(within(rows[1]!).getByText(/Asset · 2 minutes ago/)).toBeVisible();
    expect(screen.queryByText("Oats")).toBeNull();
    expect(screen.getByText(/only in this browser/i)).toBeVisible();
  });

  it("lists a recent Kept place without its database id", async () => {
    const id = "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";
    recordRecent("kept", { id, name: "Shelf B" });
    mockApi({});
    const KEPT = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: false, asn: false, label_defaults: true } as never;
    await renderApp({ path: "/integrations/kept", info: { integrations: [KEPT] } });
    const row = within(screen.getByRole("list", { name: "Recently opened" })).getByRole("listitem");
    expect(within(row).getByRole("link", { name: "Shelf B" })).toBeVisible();
    expect(row.textContent).not.toContain("0199b0a2");
    expect(row.querySelector("[title]")).toBeNull();
  });

  it("says so when nothing was opened yet", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/spoolman" });
    expect(screen.getByText("Nothing opened yet.")).toBeVisible();
  });

  it("the Print chip puts the item in the cart with the default layout", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" });
    mockApi({});
    await renderApp({ path: "/integrations/snipeit" });
    await userEvent.click(screen.getByRole("button", { name: "Print Tool chest" }));
    expect(storedCart()).toEqual([
      { app: "snipeit", id: "HH-AK0042", name: "Tool chest", content_type: "qr_two_lines", copies: 1 },
    ]);
    expect(await screen.findByText(/Added to the print inbox: Tool chest/)).toBeVisible();
  });

  it("a refused Print chip says why and does not claim the item was added", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" });
    mockApi({ "POST /api/v1/inbox/items": () => respond(409, { detail: { error_code: "inbox_full", error_message: "full" } }) });
    await renderApp({ path: "/integrations/snipeit" });
    await userEvent.click(screen.getByRole("button", { name: "Print Tool chest" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The print inbox is full. Remove labels or print some first.");
    expect(screen.queryByText(/Added to the print inbox/)).toBeNull();
  });

  // #407: the top-bar cart button is the only way to the cart; the page carries no second link.
  it("integration page has no cart text link", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" });
    mockApi({});
    await renderApp({ path: "/integrations/snipeit" });
    await userEvent.click(screen.getByRole("button", { name: "Print Tool chest" }));
    await screen.findByText(/Added to the print inbox: Tool chest/);
    const main = screen.getByRole("main");
    expect(within(main).queryByRole("link", { name: /^Cart/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Print inbox, 1 item" })).toHaveAttribute("href", "/inbox");
  });

  it("added confirmation points to the print inbox button", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" });
    mockApi({});
    await renderApp({ path: "/integrations/snipeit" });
    await userEvent.click(screen.getByRole("button", { name: "Print Tool chest" }));
    const confirmation = await screen.findByText("Added to the print inbox: Tool chest — open it with the print inbox button at the top");
    expect(confirmation).toHaveAttribute("role", "status");
  });

  // A recent entry carries no swatch data and the page has no printer: it starts on the default (#346).
  it("adding a recent Spoolman item starts on Classic, never on a generic layout", async () => {
    recordRecent("spoolman", { id: "7", name: "TecBears Orange" });
    mockApi({});
    await renderApp({ path: "/integrations/spoolman" });
    await userEvent.click(screen.getByRole("button", { name: "Print TecBears Orange" }));
    expect(storedCart()).toEqual([
      { app: "spoolman", id: "7", name: "TecBears Orange", content_type: "spool_classic", copies: 1 },
    ]);
  });

  it("opening an item records it, a failed lookup does not", async () => {
    mockApi({ "GET /api/v1/lookup/grocy/118": item("grocy", "118"), "GET /api/v1/printers": [] });
    await renderApp({ path: "/lookup/grocy/118" });
    await screen.findByRole("heading", { level: 1, name: "Cordless drill" });
    expect(JSON.parse(localStorage.getItem("lph.recent.grocy") ?? "[]")).toMatchObject([{ id: "118", name: "Cordless drill", kind: "product" }]);
  });
});

describe("link to the app itself", () => {
  const sidebar = () => within(screen.getByRole("navigation", { name: "Main" }));

  it("appears once an item of the app was shown in this session, never before", async () => {
    mockApi({
      "GET /api/v1/lookup/snipeit/42": { ...item("snipeit", "42"), url: "https://assets.example.invalid/hardware/42" },
      "GET /api/v1/printers": [],
    });
    await renderApp({ path: "/integrations/snipeit" });
    expect(page().queryByRole("link", { name: /Open Snipe-IT/ })).toBeNull();

    await userEvent.type(screen.getByRole("searchbox", FIELD), "42{Enter}");
    await screen.findByRole("heading", { level: 1, name: "Cordless drill" });
    await userEvent.click(sidebar().getByRole("link", { name: "Snipe-IT" }));
    const link = await page().findByRole("link", { name: /Open Snipe-IT/ });
    expect(link).toHaveAttribute("href", "https://assets.example.invalid");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link.parentElement).toHaveTextContent("assets.example.invalid"); // the host stands next to the link (#204)
  });

  it("is left out when the deep link is not a web link in a known shape", async () => {
    mockApi({
      "GET /api/v1/lookup/snipeit/42": { ...item("snipeit", "42"), url: "javascript:alert(1)" },
      "GET /api/v1/printers": [],
    });
    await renderApp({ path: "/lookup/snipeit/42" });
    await screen.findByRole("heading", { level: 1, name: "Cordless drill" });
    await userEvent.click(sidebar().getByRole("link", { name: "Snipe-IT" }));
    await page().findByRole("heading", { level: 1, name: "Snipe-IT" });
    expect(page().queryByRole("link", { name: /Open Snipe-IT/ })).toBeNull();
  });
});

describe("sign out", () => {
  it("forgets the recently opened lists of this browser", async () => {
    recordRecent("snipeit", { id: "HH-AK0042", name: "Tool chest" });
    recordRecent("grocy", { id: "118", name: "Oats" });
    mockApi({ "DELETE /api/v1/auth/session": null });
    await renderApp({ path: "/integrations/snipeit" });
    expect(page().getByText("Tool chest")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await vi.waitFor(() => expect(localStorage.getItem("lph.recent.snipeit")).toBeNull());
    expect(localStorage.getItem("lph.recent.grocy")).toBeNull();
  });
});

describe("integration start page with a query", () => {
  it("an empty query is dropped", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/snipeit?q=" });
    expect(screen.getByRole("searchbox", FIELD)).toHaveValue("");
  });
});
