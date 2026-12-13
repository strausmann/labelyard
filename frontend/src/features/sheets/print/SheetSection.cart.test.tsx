// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { sheet, routes } from "./testkit";
import { LINE, cartView, itemView, resetBetweenTests } from "./SheetSection.kit";
import { lastType } from "./lastType";
import { PAGE_PRINTER, respond, storedCart } from "../../test-api";
import type * as Debounced from "./useDebounced";

vi.mock("./useDebounced", async (importOriginal) => {
  const real = await importOriginal<typeof Debounced>();
  return { useDebounced: <T,>(value: T, ms: number) => real.useDebounced(value, Math.min(ms, 20)) };
});
vi.setConfig({ testTimeout: 15_000 });
resetBetweenTests();

const section = () => screen.getByRole("region", { name: "Print onto a sheet" });
const addButton = () => within(section()).getByRole("button", { name: "Add to print inbox" });
const stored = () => storedCart() as Array<{ id: string; copies: number }>;

describe("Add to print inbox in the sheet section", () => {
  it("puts the item with its copies into the cart once", async () => {
    await itemView(routes(), 3);
    await waitFor(() => expect(addButton()).toBeEnabled());
    await userEvent.click(addButton());
    expect(stored()).toEqual([expect.objectContaining({ id: "7", copies: 3 })]);
  });

  it("a refused add shows why and neither confirms nor remembers the sheet type", async () => {
    await itemView({ ...routes(), "POST /api/v1/inbox/items": () => respond(409, { detail: { error_code: "inbox_full", error_message: "The print inbox is full." } }) }, 1);
    await waitFor(() => expect(addButton()).toBeEnabled());
    await userEvent.click(addButton());
    expect(await within(section()).findByRole("alert")).toHaveTextContent("The print inbox is full.");
    expect(within(section()).queryByRole("link", { name: "Open print inbox" })).toBeNull();
    expect(within(section()).queryByText("Added to the print inbox.")).toBeNull();
    expect(lastType.get(PAGE_PRINTER.id)).toBeNull();
  });

  it("remembers the sheet type for the printer", async () => {
    await itemView(routes(), 1);
    await waitFor(() => expect(addButton()).toBeEnabled());
    expect(lastType.get(PAGE_PRINTER.id)).toBeNull();
    await userEvent.click(addButton());
    expect(lastType.get(PAGE_PRINTER.id)).toBe("L4736REV");
  });

  it("after adding, Open print inbox links to the chosen sheet and tray", async () => {
    await itemView(routes(), 1);
    await waitFor(() => expect(addButton()).toBeEnabled());
    await userEvent.click(addButton());
    const link = await within(section()).findByRole("link", { name: "Open print inbox" });
    expect(link).toHaveAttribute("href", "/inbox?sheet=L4736-0001&tray=main");
  });

  it("the status line goes away when the sheet changes", async () => {
    await itemView(routes({ sheets: [sheet("L4736-0001", 17), sheet("L4736-0002", 3)] }), 1);
    await waitFor(() => expect(addButton()).toBeEnabled());
    await userEvent.click(addButton());
    await within(section()).findByRole("link", { name: "Open print inbox" });
    await userEvent.click(within(section()).getByRole("combobox", { name: "Sheet" }));
    await userEvent.click(await screen.findByRole("option", { name: /L4736-0002/ }));
    await waitFor(() => expect(within(section()).queryByRole("link", { name: "Open print inbox" })).toBeNull());
  });

  it("without addToCart there is no Add to print inbox button in the section", async () => {
    await cartView("/inbox", [LINE("1", 2)]);
    const cartSection = await screen.findByRole("region", { name: "Print onto a sheet" });
    expect(within(cartSection).queryByRole("button", { name: "Add to print inbox" })).toBeNull();
  });

  it("the button is described by the section heading", async () => {
    await itemView(routes(), 1);
    expect(addButton()).toHaveAccessibleDescription("Print onto a sheet");
  });

  it("the button is disabled until the target is known", async () => {
    const never = new Promise<Response>(() => {});
    await itemView(routes({ extra: { "GET /api/v1/sheets": () => never } }), 1);
    expect(addButton()).toBeDisabled();
  });
});

describe("the tray from the cart address", () => {
  const tray = () => screen.findByRole("button", { name: /Tray/ });

  it("the tray from the address is preselected in the sheet section", async () => {
    await cartView("/inbox?tray=bypass", [LINE("1", 2)]);
    expect(await tray()).toHaveTextContent("Bypass");
  });

  it("a tray in the address is applied when the status arrives later", async () => {
    const slow = routes();
    const { pageStatus, PAGE_PRINTER } = await import("../../test-api");
    slow[`GET /api/v1/printers/${PAGE_PRINTER.id}/status`] = async () => {
      await new Promise((r) => setTimeout(r, 150));
      return pageStatus(PAGE_PRINTER.id);
    };
    await cartView("/inbox?tray=bypass", [LINE("1", 2)], slow);
    await waitFor(async () => expect(await tray()).toHaveTextContent("Bypass"));
  });

  it("an unknown tray in the address is ignored", async () => {
    await cartView("/inbox?tray=nope", [LINE("1", 2)]);
    expect(await tray()).toHaveTextContent("Main tray");
  });
});
