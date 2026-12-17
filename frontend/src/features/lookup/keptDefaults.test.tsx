// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { cleanup, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, SIGNED_IN } from "../../test-utils";
import { mockApi, pngResponse, PRINTER_A, PRINTER_B, seedCart, status, type Call } from "../test-api";

// The whole chain (boot, lookup, printers, status, the 200 ms preview debounce) sits behind the first findBy.
let defaultAsyncTimeout = 1000;
beforeAll(() => {
  configure((current) => {
    defaultAsyncTimeout = current.asyncUtilTimeout;
    return { asyncUtilTimeout: 5000 };
  });
});
afterAll(() => configure({ asyncUtilTimeout: defaultAsyncTimeout }));
beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("lph.printer", PRINTER_B.id);
  seedCart();
});
afterEach(() => vi.unstubAllGlobals());

const BATCH = "cccccccc-0000-4000-8000-000000000001";
const JOB = "jjjjjjjj-0000-4000-8000-000000000001";
const KEPT = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: false, asn: false, label_defaults: true } as never;
const INFO_WITH_KEPT = { integrations: [...INFO.integrations, KEPT] };
const QL = (layout_defaults: Record<string, unknown> = {}) => ({ ...PRINTER_B, paused: false, layout_defaults });
const wide = status(PRINTER_B.id, { tape_loaded: "62mm", tape_width_mm: 62 });

type Kind = "container" | "place" | "thing";
const SOURCES: Record<Kind, { line: string; source: string; value: string | null }[]> = {
  container: [
    { line: "qr", source: "address", value: "https://kept.example.invalid/l/7KQ4MZ" },
    { line: "line_1", source: "name", value: "BOX-022-001" },
    { line: "line_2", source: "brand_model", value: "IKEA SAMLA 22 l" },
    { line: "line_3", source: "code", value: "Kept 7KQ-4MZ" },
  ],
  place: [
    { line: "qr", source: "address", value: "https://kept.example.invalid/l/7KQ4MZ" },
    { line: "line_1", source: "name", value: "Shelf B" },
    { line: "line_2", source: "place_path", value: "Garage › Workshop" },
    { line: "line_3", source: "code", value: "Kept 3PD-8RX" },
  ],
  thing: [
    { line: "qr", source: "address", value: "https://kept.example.invalid/l/7KQ4MZ" },
    { line: "line_1", source: "name", value: "Cordless drill" },
    { line: "line_2", source: "place_path", value: "UG › Büro" },
    { line: "line_3", source: "code", value: "Kept 9WM-2LC" },
  ],
};
const defaults = (kind: Kind, over: Record<string, unknown> = {}) => ({
  sources: SOURCES[kind],
  style: "classic",
  classic_content_type: "qr_three_lines",
  classic_layout_preset: "compact",
  orientation: "across",
  copies: kind === "container" ? 2 : 1,
  medium: "QL 62 mm continuous",
  kind,
  ...over,
});
const keptItem = (kind: Kind, extra: Record<string, unknown> = {}, id = "7KQ4MZ") => ({
  app: "kept",
  id,
  name: kind === "container" ? "BOX-022-001" : kind === "place" ? "Shelf B" : "Cordless drill",
  url: `https://kept.example.invalid/l/${id}`,
  extra: { secondary: ["Kept 7KQ-4MZ"], label_defaults: defaults(kind), ...extra },
});

function routes(item: unknown, over: { printer?: unknown } = {}, id = "7KQ4MZ") {
  return {
    [`GET /api/v1/lookup/kept/${id}`]: item,
    "GET /api/v1/printers": [PRINTER_A, over.printer ?? QL({ "62": { orientation: "across", preset: "small_qr" } })],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
    [`GET /api/v1/printers/${PRINTER_B.id}/status`]: wide,
    "POST /api/v1/render/preview": () => pngResponse(),
    [`POST /api/v1/print/${PRINTER_B.id}/batch`]: { batch_id: BATCH, printer_id: PRINTER_B.id, queued_at: "x", job_ids: [JOB] },
  };
}
const open = async (item: unknown, over: { printer?: unknown } = {}, id = "7KQ4MZ") => {
  const api = mockApi(routes(item, over, id));
  const app = await renderApp({ path: `/lookup/kept/${id}`, info: INFO_WITH_KEPT });
  return { ...api, ...app };
};
const previews = (calls: Call[]) => calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as Record<string, unknown>);
const copies = () => screen.getByRole("spinbutton", { name: "Copies" }) as HTMLInputElement;
const printButton = () => screen.getByRole("button", { name: /^Print \d+ labels?$/ });

describe("the Kept print dialog starts from extra.label_defaults (1.9.0 P4, #173)", () => {
  it("a container item preselects two copies and the compact preset", async () => {
    const { calls } = await open(keptItem("container"));
    // The printer's own stored default (small QR) is not what a Kept label starts on.
    expect(await screen.findByRole("radio", { name: "Compact" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Across" })).toBeChecked();
    expect(copies()).toHaveValue(2);
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_three_lines");
    await screen.findByRole("img", { name: "Label preview" });
    expect(previews(calls).at(-1)).toMatchObject({ content_type: "qr_three_lines", tape_mm: 62, orientation: "across", layout_preset: "compact", item: { app: "kept", id: "7KQ4MZ" } });
  });

  it.each([["place" as const], ["thing" as const]])("a %s item preselects one copy", async (kind) => {
    await open(keptItem(kind));
    expect(await screen.findByRole("radio", { name: "Compact" })).toBeChecked();
    expect(copies()).toHaveValue(1);
  });

  it("the defaults come from extra.label_defaults and not from a constant", async () => {
    // Every value differs from what a constant for Kept would say (qr_three_lines, compact, one or two copies).
    const odd = defaults("thing", { classic_content_type: "qr_two_lines", classic_layout_preset: "standard", copies: 3 });
    const { calls } = await open(keptItem("thing", { label_defaults: odd }));
    expect(await screen.findByRole("radio", { name: "Standard" })).toBeChecked();
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_two_lines");
    expect(copies()).toHaveValue(3);
    await screen.findByRole("img", { name: "Label preview" });
    expect(previews(calls).at(-1)).toMatchObject({ content_type: "qr_two_lines", layout_preset: "standard" });
  });

  it("the preview leaves the lines to the hub: it sends no title, code or secondary line of its own", async () => {
    // The lines of a Kept label (name, brand and model, code) come from the lookup on the server; the name and the
    // id the page holds would draw the id large and the name second, which is not the label that prints.
    const { calls } = await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    const sent = previews(calls).at(-1) as { data: Record<string, unknown>; item: unknown };
    expect(sent.data).toEqual({});
    expect(sent.item).toEqual({ app: "kept", id: "7KQ4MZ" });
  });

  it("an `auto` direction is no direction: the printer's stored default decides, nothing is forced across", async () => {
    await open(keptItem("thing", { label_defaults: defaults("thing", { orientation: "auto", classic_layout_preset: "standard" }) }), { printer: QL({ "62": { orientation: "along", preset: "compact" } }) });
    expect(await screen.findByRole("radio", { name: "Along" })).toBeChecked();
  });

  it("an `auto` default on a P-touch printer sends no direction", async () => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    const { calls } = await open(keptItem("thing", { label_defaults: defaults("thing", { orientation: "auto" }) }));
    await screen.findByRole("img", { name: "Label preview" });
    const sent = previews(calls).at(-1) as Record<string, unknown>;
    expect(sent).not.toHaveProperty("orientation");
    expect(sent).not.toHaveProperty("layout_preset");
  });

  it("an along default selects along and hides the arrangement", async () => {
    await open(keptItem("thing", { label_defaults: defaults("thing", { orientation: "along" }) }));
    expect(await screen.findByRole("radio", { name: "Along" })).toBeChecked();
    expect(screen.queryByRole("radiogroup", { name: "Arrangement" })).toBeNull();
  });

  it("the preselected values are editable and the print carries the edit", async () => {
    const { calls } = await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.clear(copies());
    await userEvent.type(copies(), "4");
    await userEvent.click(screen.getByRole("radio", { name: "Standard" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "qr_one_line");
    expect(printButton()).toHaveTextContent("Print 4 labels");
    await userEvent.click(printButton());
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)).toBe(true));
    const body = JSON.parse(calls.find((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)!.body!) as { items: { content_type: string; options: Record<string, unknown> }[] };
    expect(body.items[0]).toMatchObject({ content_type: "qr_one_line", options: { copies: 4, orientation: "across", layout_preset: "standard" } });
  });

  it("an item without defaults (another app) keeps today's start", async () => {
    mockApi({
      "GET /api/v1/lookup/snipeit/42": { app: "snipeit", id: "42", name: "Cordless drill", url: "https://assets.example.invalid/42", extra: {} },
      "GET /api/v1/printers": [PRINTER_A, QL({ "62": { orientation: "across", preset: "small_qr" } })],
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
      [`GET /api/v1/printers/${PRINTER_B.id}/status`]: wide,
      "POST /api/v1/render/preview": () => pngResponse(),
    });
    await renderApp({ path: "/asset/42" });
    expect(await screen.findByRole("radio", { name: "Small QR" })).toBeChecked();
    expect(copies()).toHaveValue(1);
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_two_lines");
    expect(screen.queryByRole("region", { name: "Where each line comes from" })).toBeNull();
  });

  it.each([
    ["an unknown content type", { classic_content_type: "fancy" }],
    ["copies out of range", { copies: 99 }],
    ["a preset the hub does not know", { classic_layout_preset: "huge" }],
  ])("%s in the defaults is ignored: the start is the one of an item the hub gave no defaults", async (_name, bad) => {
    await open(keptItem("container", { label_defaults: defaults("container", bad) }));
    // The printer's own stored layout, one copy, and the generic start (the client holds no Kept layout).
    expect(await screen.findByRole("radio", { name: "Small QR" })).toBeChecked();
    expect(copies()).toHaveValue(1);
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_two_lines");
    expect(screen.queryByRole("region", { name: "Where each line comes from" })).toBeNull();
  });
});

describe("the preview shows where each line comes from (mockup P4-6)", () => {
  const panel = async () => screen.findByRole("region", { name: "Where each line comes from" });

  it("a container: the hub's rows, each part with what it holds", async () => {
    await open(keptItem("container"));
    const section = await panel();
    const row = (term: string) => within(section).getByText(term).closest("div")!;
    expect(within(row("QR code")).getByText("https://kept.example.invalid/l/7KQ4MZ")).toBeVisible();
    expect(within(row("Line 1 (large)")).getByText("BOX-022-001")).toBeVisible();
    expect(within(row("Line 2 (medium)")).getByText("Brand and model")).toBeVisible();
    expect(within(row("Line 2 (medium)")).getByText("IKEA SAMLA 22 l")).toBeVisible();
    expect(within(row("Line 3 (small)")).getByText("Kept 7KQ-4MZ")).toBeVisible();
    expect(within(section).getByText("Kept is read-only.")).toBeVisible();
  });

  it("a place and a thing show the table too: their line 2 value is the hub's", async () => {
    await open(keptItem("place"));
    const place = await panel();
    expect(within(place).getByText("Path of the place")).toBeVisible();
    expect(within(place).getByText("Garage › Workshop")).toBeVisible();
    cleanup();
    await open(keptItem("thing"));
    const thing = await panel();
    expect(within(thing).getByText("Path of the place")).toBeVisible();
    expect(within(thing).getByText("UG › Büro")).toBeVisible();
  });

  it("only renders what the hub sends: a value no client rule could produce, an unknown origin, an empty line", async () => {
    const sources = [
      { line: "qr", source: "address", value: null },
      { line: "line_1", source: "name", value: "Zed Canary Name" },
      { line: "line_2", source: "made_up_origin", value: "Value From The Hub" },
      { line: "line_3", source: "code", value: null },
    ];
    await open(keptItem("container", { label_defaults: defaults("container", { sources }) }));
    const section = await panel();
    expect(within(section).getByText("Zed Canary Name")).toBeVisible();
    expect(within(section).getByText("made_up_origin")).toBeVisible();
    expect(within(section).getByText("Value From The Hub")).toBeVisible();
    expect(within(section).queryByText(/Kept 7KQ/)).toBeNull();
  });

  it("the container note comes from the hub: shown for note place_left_off, not for a place, not for an unknown key", async () => {
    await open(keptItem("container", { label_defaults: defaults("container", { note: "place_left_off" }) }));
    const section = await panel();
    expect(within(section).getByText("The place is left off on purpose.")).toBeVisible();
    expect(within(section).getByText(/Boxes move\. The QR code always opens the current place in Kept\./)).toBeVisible();
    cleanup();
    await open(keptItem("place", { label_defaults: defaults("place", { note: null }) }));
    expect(within(await panel()).queryByText(/left off on purpose/)).toBeNull();
    cleanup();
    await open(keptItem("container", { label_defaults: defaults("container", { note: "made_up_note" }) }));
    expect(within(await panel()).queryByText(/left off on purpose|made_up_note/)).toBeNull();
  });

  it("the table is not shown when the hub names no sources", async () => {
    await open(keptItem("container", { label_defaults: defaults("container", { sources: [] }) }));
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("region", { name: "Where each line comes from" })).toBeNull();
  });

  it("the copies hint of a container names the two sides of the box", async () => {
    await open(keptItem("container"));
    expect(await screen.findByText("Two labels: one for each side of the box.")).toBeVisible();
  });

  it("the kind is shown as a badge", async () => {
    await open(keptItem("place"));
    expect(await screen.findByText("Place", { selector: "span" })).toBeVisible();
  });
});

describe("the copies field (a stepper and a number the hub can print)", () => {
  it("steps the copies and the button says how many labels print", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.click(screen.getByRole("button", { name: "More copies" }));
    expect(copies()).toHaveValue(3);
    expect(printButton()).toHaveTextContent("Print 3 labels");
    await userEvent.click(screen.getByRole("button", { name: "Fewer copies" }));
    await userEvent.click(screen.getByRole("button", { name: "Fewer copies" }));
    expect(printButton()).toHaveTextContent("Print 1 label");
    expect(screen.getByRole("button", { name: "Fewer copies" })).toBeDisabled();
  });

  // "1.5" starts with the whole number 1, which counted while it was typed: leaving shows that 1, never a rounded 2.
  it.each([["1.5", 1], ["0", 2], ["-1", 2], ["abc", 2]])("%s stays a draft: shown, marked, Print held back, and the count that holds returns on leaving", async (text, kept) => {
    const { calls } = await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.clear(copies());
    await userEvent.type(copies(), text);
    expect(copies()).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert", { name: "" })).toHaveTextContent("Enter a whole number from 1 to 10.");
    expect(printButton()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    await userEvent.tab();
    expect(copies()).toHaveValue(kept); // what is shown is what prints
    expect(printButton()).toBeEnabled();
    expect(printButton()).toHaveTextContent(`Print ${kept} label${kept === 1 ? "" : "s"}`);
    expect(calls.filter((c) => c.path.endsWith("/batch"))).toEqual([]);
  });

  it("an emptied field takes the next digit: 4, not 14", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.clear(copies());
    await userEvent.type(copies(), "4");
    expect(copies()).toHaveValue(4);
    expect(printButton()).toHaveTextContent("Print 4 labels");
  });

  it("99 is the most: 10", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.clear(copies());
    await userEvent.type(copies(), "99");
    expect(copies()).toHaveValue(10);
    expect(printButton()).toHaveTextContent("Print 10 labels");
  });
});

describe("the print buttons stay in sight when the keyboard opens (keepActionsInSight)", () => {
  const stubViewport = (height: number | undefined) => {
    Object.defineProperty(window, "visualViewport", { configurable: true, value: height === undefined ? null : { height } });
  };
  afterEach(() => Reflect.deleteProperty(window, "visualViewport"));

  it("scrolls the field to the middle when the buttons lie below the visible viewport height", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    const scrolled = vi.fn();
    copies().scrollIntoView = scrolled;
    // jsdom has no layout: the button row is placed by the stub, the viewport is the keyboard-shrunk one.
    vi.spyOn(printButton().parentElement!, "getBoundingClientRect").mockReturnValue({ bottom: 700 } as DOMRect);
    stubViewport(400);
    copies().focus();
    await waitFor(() => expect(scrolled).toHaveBeenCalledWith({ block: "center" }));
  });

  it("does nothing when the buttons are already in view (a desktop click on a field that shows)", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    const scrolled = vi.fn();
    copies().scrollIntoView = scrolled;
    vi.spyOn(printButton().parentElement!, "getBoundingClientRect").mockReturnValue({ bottom: 300 } as DOMRect);
    stubViewport(400);
    copies().focus();
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    expect(scrolled).not.toHaveBeenCalled();
  });

  it("falls back to the window height without a visualViewport", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    const scrolled = vi.fn();
    copies().scrollIntoView = scrolled;
    vi.spyOn(printButton().parentElement!, "getBoundingClientRect").mockReturnValue({ bottom: window.innerHeight + 50 } as DOMRect);
    stubViewport(undefined);
    copies().focus();
    await waitFor(() => expect(scrolled).toHaveBeenCalled());
  });
});

describe("a Kept item without a web address (extra.label_blocked)", () => {
  const blocked = (kind: Kind = "container") => keptItem(kind, { label_blocked: "web_address_required" });

  it("explains the missing address and links to the Kept connection settings", async () => {
    await open(blocked());
    const note = await screen.findByRole("alert", { name: /web address/i });
    expect(note).toHaveTextContent("Settings › Integrations › Kept");
    expect(within(note).getByRole("link", { name: /Public web address/ })).toHaveAttribute("href", "/settings/integrations/kept/connection");
  });

  it("offers no print and asks for no preview, so nothing breaks", async () => {
    const { calls } = await open(blocked());
    await screen.findByRole("alert", { name: /web address/i });
    expect(printButton()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(previews(calls)).toEqual([]);
  });

  it("a text layout needs no address: it can be previewed and printed while the QR layouts stay blocked (#545)", async () => {
    const { calls } = await open(blocked());
    await screen.findByRole("alert", { name: /web address/i });
    expect(printButton()).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "text_two_lines");
    await waitFor(() => expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull());
    expect(printButton()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
    await waitFor(() => expect(previews(calls).map((p) => p.content_type)).toContain("text_two_lines"));
    // Back to a QR layout: blocked again, and no preview is asked for it.
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "qr_two_lines");
    await screen.findByRole("alert", { name: /web address/i });
    expect(printButton()).toBeDisabled();
  });

  it("a Kept item with an address shows no such note", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    expect(printButton()).toBeEnabled();
  });

  it("an admin gets the link to the setting, a print key is told to ask an admin", async () => {
    await open(keptItem("container", { label_blocked: "web_address_required" }));
    const adminNote = await screen.findByRole("alert", { name: /web address/i });
    expect(within(adminNote).getByRole("link", { name: /Public web address/ })).toBeVisible();
    cleanup();
    mockApi(routes(keptItem("container", { label_blocked: "web_address_required" })));
    await renderApp({ path: "/lookup/kept/7KQ4MZ", info: INFO_WITH_KEPT, session: { ...SIGNED_IN, scope: "print" } });
    const printNote = await screen.findByRole("alert", { name: /web address/i });
    expect(within(printNote).queryByRole("link")).toBeNull();
    expect(printNote).toHaveTextContent("Ask an admin to set the public web address of Kept.");
  });
});

describe("adding Kept items from a list or the recent items: the hub decides the layout and copies", () => {
  const page = { app: "kept", items: [{ id: "7KQ4MZ", name: "BOX-022-001" }, { id: "3FHT9Z", name: "Cordless drill" }], page: 1, page_size: 50, total: 2, truncated: false };
  const added = { revision: 4, results: [{ index: 0, outcome: "parked", item_id: "00000000-0000-4000-8000-000000000001", duplicate: false }] };
  const openList = async () => {
    const api = mockApi({
      "GET /api/v1/lookup/kept": page,
      "GET /api/v1/lookup/kept/7KQ4MZ": keptItem("container"),
      "GET /api/v1/printers": [PRINTER_A, QL()],
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
      [`GET /api/v1/printers/${PRINTER_B.id}/status`]: wide,
      "POST /api/v1/render/preview": () => pngResponse(),
      "POST /api/v1/inbox/items": added,
    });
    await renderApp({ path: "/integrations/kept", info: INFO_WITH_KEPT });
    return api;
  };
  const posted = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.path === "/api/v1/inbox/items").map((c) => JSON.parse(c.body!).items[0] as Record<string, unknown>);

  it("a box selected in the list is sent without a layout or copies, and the list says so", async () => {
    const { calls } = await openList();
    await userEvent.click(await screen.findByRole("checkbox", { name: /Select BOX-022-001/ }));
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("");
    expect(screen.getByRole("option", { name: "As Kept prints it" })).toBeVisible();
    expect(screen.getByRole("spinbutton", { name: "Copies" })).toHaveValue(null);
    await userEvent.click(screen.getByRole("button", { name: /Add 1 to the print inbox/ }));
    await waitFor(() => expect(posted(calls)).toHaveLength(1));
    const sent = posted(calls)[0]!;
    expect(sent.lookup).toEqual({ app: "kept", identifier: "7KQ4MZ" });
    // Not a constant: nothing about the format or the number travels, so the hub applies the defaults of the kind.
    expect(sent).not.toHaveProperty("layout");
    expect(sent).not.toHaveProperty("copies");
  });

  it("a layout or a number a person chose does travel", async () => {
    const { calls } = await openList();
    await userEvent.click(await screen.findByRole("checkbox", { name: /Select Cordless drill/ }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Layout" }), "qr_one_line");
    await userEvent.type(screen.getByRole("spinbutton", { name: "Copies" }), "3");
    await userEvent.click(screen.getByRole("button", { name: /Add 1 to the print inbox/ }));
    await waitFor(() => expect(posted(calls)).toHaveLength(1));
    expect(posted(calls)[0]).toMatchObject({ layout: { kind: "content_type", content_type: "qr_one_line" }, copies: 3 });
  });

  it("the Print button of a recent Kept item sends no layout or copies either", async () => {
    const { recordRecent } = await import("./recent");
    recordRecent("kept", { id: "7KQ4MZ", name: "BOX-022-001" });
    const { calls } = await openList();
    await userEvent.click(await screen.findByRole("button", { name: "Print BOX-022-001" }));
    await waitFor(() => expect(posted(calls)).toHaveLength(1));
    expect(posted(calls)[0]).not.toHaveProperty("layout");
    expect(posted(calls)[0]).not.toHaveProperty("copies");
  });
});
