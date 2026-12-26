// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "../../test-utils";
import { job, mockApi, PRINTER_A, PRINTER_B } from "../test-api";
import { registerSearchSource, type SearchResult } from "./registry";

afterEach(() => vi.unstubAllGlobals());

const set = (snipeit: boolean, grocy: boolean, spoolman: boolean) => [
  { name: "snipeit" as const, configured: snipeit, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "grocy" as const, configured: grocy, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "spoolman" as const, configured: spoolman, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
];
const field = () => screen.getByRole("combobox", { name: "Search" });
const clearButton = () => screen.queryByRole("button", { name: "Clear the search" });

/** Renders the desktop shell with one integration and a typed code, so the list is open. */
async function openList(text = "42") {
  mockApi({});
  await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
  await userEvent.type(field(), text);
  await screen.findByRole("listbox");
}

const item = (app: string, id: string) => ({ app, id, name: "Cordless drill", url: `https://assets.example.invalid/${app}/${id}`, extra: {} });

describe("global search", () => {
  it("offers a lookup in every configured integration under a heading, and nothing for the others", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, true, false) } });
    await userEvent.type(field(), "HH-AK0042");
    const list = await screen.findByRole("listbox", { name: "Search results" });
    const options = within(list).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Look up HH-AK0042 in Snipe-IT", "Look up HH-AK0042 in Grocy"]);
    expect(within(list).getByText("Look up in an integration")).toBeVisible();
    expect(within(list).queryByText(/Spoolman/)).toBeNull();
  });

  it("no integration set up, no suggestion and no list", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(false, false, false) } });
    await userEvent.type(field(), "42");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("the first suggestion is active; arrows move, Enter opens it", async () => {
    mockApi({ "GET /api/v1/lookup/grocy/42": item("grocy", "42"), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/", info: { integrations: set(true, true, true) } });
    await userEvent.type(field(), "42");
    const options = await screen.findAllByRole("option");
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    expect(field()).toHaveAttribute("aria-activedescendant", options[0]!.id);
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getAllByRole("option")[1]).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/grocy/42");
    expect(field()).toHaveValue("");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("Enter straight after typing opens the first one (Snipe-IT)", async () => {
    mockApi({ "GET /api/v1/lookup/snipeit/42": item("snipeit", "42"), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/", info: { integrations: set(true, true, true) } });
    await userEvent.type(field(), "42{Enter}");
    expect(router.state.location.pathname).toBe("/lookup/snipeit/42");
  });

  it("ArrowUp wraps to the last, ArrowDown wraps to the first", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, true, true) } });
    await userEvent.type(field(), "x");
    await screen.findAllByRole("option");
    await userEvent.keyboard("{ArrowUp}");
    expect(screen.getAllByRole("option")[2]).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getAllByRole("option")[0]).toHaveAttribute("aria-selected", "true");
  });

  it("clicking a suggestion opens it", async () => {
    mockApi({ "GET /api/v1/lookup/spoolman/5": item("spoolman", "5"), "GET /api/v1/printers": [] });
    const { router } = await renderApp({ path: "/", info: { integrations: set(false, false, true) } });
    await userEvent.type(field(), "5");
    await userEvent.click(await screen.findByRole("option", { name: "Look up 5 in Spoolman" }));
    expect(router.state.location.pathname).toBe("/lookup/spoolman/5");
  });

  it("Escape closes the list and keeps the text", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    await userEvent.type(field(), "42");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveValue("42");
    expect(field()).toHaveAttribute("aria-expanded", "false");
  });

  it("a pasted label link offers the one item it names", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, true, true) } });
    await userEvent.click(field());
    await userEvent.paste("https://hub.example.invalid/loc/17");
    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Open loc:17 in Snipe-IT"]);
  });

  it("clearing the field closes the list", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    await userEvent.type(field(), "4");
    await screen.findByRole("listbox");
    await userEvent.clear(field());
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("lists printers and jobs after the integration lookups, under their own headings", async () => {
    const wanted = job("0f3a9c1e-7b2d-4e5f-8a6b-1c2d3e4f5a6b", PRINTER_A.id, "queued", { template_key: "asset-label" });
    mockApi({ "GET /api/v1/printers": [PRINTER_A, PRINTER_B], "GET /api/v1/jobs": [wanted] });
    const { router } = await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    await userEvent.type(field(), "office");
    const list = await screen.findByRole("listbox", { name: "Search results" });
    await within(list).findByRole("option", { name: /Office QL-820NWB/ });
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual(["Look up office in Snipe-IT", "Office QL-820NWBoffice-ql"]);
    expect(within(list).getByText("Printers")).toBeVisible();
    await userEvent.click(within(list).getByRole("option", { name: /Office QL-820NWB/ }));
    expect(router.state.location.pathname).toBe(`/printers/${PRINTER_B.id}`);

    await userEvent.type(field(), "0f3a9c");
    await within(await screen.findByRole("listbox")).findByRole("option", { name: /0f3a9c1e/ });
    expect(within(screen.getByRole("listbox")).getByText("Jobs")).toBeVisible();
  });

  it("/ focuses the field, unless the person is typing somewhere else", async () => {
    mockApi({ "GET /api/v1/printers": [] });
    await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    expect(field()).not.toHaveFocus();
    await userEvent.keyboard("/");
    expect(field()).toHaveFocus();
    expect(field()).toHaveValue("");

    field().blur();
    const other = document.createElement("textarea");
    document.body.append(other);
    other.focus();
    await userEvent.keyboard("/");
    expect(other).toHaveFocus();
    expect(other).toHaveValue("/");
    other.remove();
  });

  it("slash focuses the inline field on desktop and opens no dialog", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    await userEvent.keyboard("/");
    expect(field()).toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: "Search" })).toBeNull();
  });

  it("Tab away from the search closes the list and keeps the text; coming back shows it again", async () => {
    await openList();
    await userEvent.tab(); // the clear button, still part of the search
    expect(clearButton()).toHaveFocus();
    expect(screen.getByRole("listbox")).toBeVisible();
    await userEvent.tab();
    expect(clearButton()).not.toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveValue("42");
    expect(field()).toHaveAttribute("aria-expanded", "false");
    act(() => field().focus());
    expect(await screen.findByRole("listbox")).toBeVisible();
  });

  it("a click outside the search closes the list", async () => {
    await openList();
    await userEvent.click(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).toHaveValue("42");
  });

  it("a press on a heading of the list keeps the field focused and the list open", async () => {
    await openList();
    await userEvent.click(within(screen.getByRole("listbox")).getByText("Look up in an integration"));
    expect(field()).toHaveFocus();
    expect(screen.getByRole("listbox")).toBeVisible();
  });

  it("focus moving onto an option does not close the list before the click", async () => {
    await openList();
    act(() => screen.getByRole("option").focus());
    expect(screen.getByRole("listbox")).toBeVisible();
  });

  it("results that arrive after the field was left do not open the list", async () => {
    let answer: (results: SearchResult[]) => void = () => {};
    const remove = registerSearchSource({ id: "slow-test", search: () => new Promise((resolve) => (answer = resolve)) });
    try {
      mockApi({ "GET /api/v1/printers": [] });
      await renderApp({ path: "/", info: { integrations: set(false, false, false) } });
      await userEvent.type(field(), "4");
      await userEvent.click(document.body);
      await act(async () => answer([{ id: "late", group: "Late", title: "Late result", href: "/" }]));
      expect(screen.queryByRole("listbox")).toBeNull();
    } finally {
      remove();
    }
  });

  it("shows a clear button only when there is text; it empties the field, closes the list and returns the focus", async () => {
    mockApi({});
    await renderApp({ path: "/", info: { integrations: set(true, false, false) } });
    expect(clearButton()).toBeNull();
    await userEvent.type(field(), "42");
    await screen.findByRole("listbox");
    await userEvent.click(clearButton()!);
    expect(field()).toHaveValue("");
    expect(field()).toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(clearButton()).toBeNull();
  });

  it("the clear button works from the keyboard", async () => {
    await openList();
    await userEvent.tab();
    await userEvent.keyboard("{Enter}");
    expect(field()).toHaveValue("");
    expect(field()).toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("Escape on the clear button closes the list", async () => {
    await openList();
    await userEvent.tab();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("a second Escape empties the field", async () => {
    await openList();
    await userEvent.keyboard("{Escape}");
    expect(field()).toHaveValue("42");
    const escape = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    fireEvent(field(), escape);
    expect(escape.defaultPrevented).toBe(true);
    expect(field()).toHaveValue("");
    expect(clearButton()).toBeNull();
  });

  it("the arrows keep the active suggestion scrolled into view", async () => {
    const scrolled: string[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this.textContent ?? "");
    };
    try {
      mockApi({});
      await renderApp({ path: "/", info: { integrations: set(true, true, true) } });
      await userEvent.type(field(), "x");
      await screen.findAllByRole("option");
      await userEvent.keyboard("{ArrowUp}");
      expect(scrolled).toEqual(["Look up x in Spoolman"]);
    } finally {
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    }
  });

  it("Escape on the clear button with the list closed empties the field and keeps the focus in it", async () => {
    await openList();
    await userEvent.keyboard("{Escape}");
    await userEvent.tab();
    expect(clearButton()).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(field()).toHaveValue("");
    expect(field()).toHaveFocus();
  });

  // iOS Safari keeps a field focused when a non-interactive area is tapped: a bare pointerdown, with no blur, is that tap.
  it("a press outside that moves no focus closes the list and leaves the field", async () => {
    await openList();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).not.toHaveFocus();
    expect(field()).toHaveValue("42");
    act(() => field().focus());
    expect(screen.getByRole("listbox")).toBeVisible();
  });

  it("a press inside the search, or one stopped on its way up outside, is told apart", async () => {
    await openList();
    const list = screen.getByRole("listbox");
    for (const inside of [field(), clearButton()!, within(list).getByText("Look up in an integration"), screen.getByRole("option")]) {
      fireEvent.pointerDown(inside);
      expect(field()).toHaveFocus();
      expect(screen.getByRole("listbox")).toBeVisible();
    }
    const swallowing = document.createElement("div");
    swallowing.addEventListener("pointerdown", (event) => event.stopPropagation());
    document.body.append(swallowing);
    fireEvent.pointerDown(swallowing);
    swallowing.remove();
    expect(screen.queryByRole("listbox")).toBeNull();
  });
});
