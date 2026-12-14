// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { fakeInbox, PRINTER_A, mockApi, status, type SeedItem } from "../features/test-api";
import { renderApp } from "../test-utils";
import { cartBadge } from "./CartButton";

const line = (id: string, copies: number): SeedItem => ({ app: "grocy", id, name: `Item ${id}`, content_type: "qr_two_lines", copies });

const base: Record<string, unknown> = {
  "GET /api/v1/printers": [PRINTER_A],
  [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
  "GET /api/v1/jobs": [],
};

/** Seeds the server-side inbox the badge reads. */
let routes: Record<string, unknown> = base;
const store = (items: SeedItem[]) => {
  routes = { ...base, ...fakeInbox(items).routes };
};
beforeEach(() => store([]));
const header = () => screen.getByRole("banner");


describe("cartBadge", () => {
  it.each([
    [0, null],
    [1, "1"],
    [3, "3"],
    [99, "99"],
    [100, "99+"],
    [1234, "99+"],
  ])("%i entries -> %s", (entries, expected) => {
    expect(cartBadge(entries)).toBe(expected);
  });
});

describe("CartButton: the print inbox icon in the top bar", () => {
  it("the icon is shown with an empty cart and links to /inbox", async () => {
    mockApi(routes);
    await renderApp({ path: "/printers" });
    const link = within(header()).getByRole("link", { name: "Print inbox, empty" });
    expect(link).toHaveAttribute("href", "/inbox");
    expect(within(link).queryByText(/\d/)).toBeNull();
  });

  // Guard (#407): with the page links gone this button is the only way to the cart and the only place the count is read.
  it("cart button announces the count", async () => {
    store([line("7", 1), line("8", 1), line("9", 1)]);
    mockApi(routes);
    await renderApp({ path: "/printers" });
    const link = await within(header()).findByRole("link", { name: "Print inbox, 3 items" });
    expect(link).toHaveAttribute("href", "/inbox");
  });

  it("an empty inbox is named Print inbox, empty", async () => {
    mockApi(routes);
    await renderApp({ path: "/printers" });
    expect(within(header()).getByRole("link", { name: "Print inbox, empty" })).toBeVisible();
  });

  it("the accessible name counts entries, not copies", async () => {
    store([line("7", 3), line("8", 4)]);
    mockApi(routes);
    await renderApp({ path: "/printers" });
    const link = await within(header()).findByRole("link", { name: "Print inbox, 2 items" });
    expect(within(link).getByText("2")).toBeInTheDocument();
  });

  it("the badge reads 99+ from 100 entries on while the name keeps the real count", async () => {
    store(Array.from({ length: 100 }, (_, i) => line(String(i), 1)));
    mockApi(routes);
    await renderApp({ path: "/printers" });
    const link = await within(header()).findByRole("link", { name: "Print inbox, 100 items" });
    expect(within(link).getByText("99+")).toBeInTheDocument();
  });

  it("says one item in the singular", async () => {
    store([line("7", 5)]);
    mockApi(routes);
    await renderApp({ path: "/printers" });
    expect(await within(header()).findByRole("link", { name: "Print inbox, 1 item" })).toBeVisible();
  });

  it("says in German what it says in English", async () => {
    store([line("7", 1), line("8", 1)]);
    mockApi(routes);
    await renderApp({ path: "/printers", language: "de" });
    expect(await within(header()).findByRole("link", { name: "Druck-Eingang, 2 Einträge" })).toBeVisible();
  });

  it("sits after the bell and before the about link", async () => {
    mockApi(routes);
    await renderApp({ path: "/printers" });
    const names = within(header())
      .getAllByRole("link")
      .concat(within(header()).getAllByRole("button"))
      .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))
      .map((el) => el.getAttribute("aria-label") ?? "");
    const bell = names.findIndex((n) => n.startsWith("Notifications"));
    const cart = names.findIndex((n) => n.startsWith("Print inbox"));
    const about = names.findIndex((n) => n.startsWith("About"));
    expect(bell).toBeGreaterThanOrEqual(0);
    expect(cart).toBe(bell + 1);
    expect(about).toBe(cart + 1);
  });
});
