// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { cleanup, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp, SIGNED_IN } from "../../test-utils";
import { apiErrorBody, mockApi, pngResponse, PRINTER_A, PRINTER_B, respond, seedCart, status, type Call } from "../test-api";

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
  style: "kept",
  classic_content_type: "qr_three_lines",
  classic_layout_preset: "compact",
  orientation: "auto",
  copies: kind === "container" ? 2 : 1,
  medium: "QL 62 mm continuous",
  kind,
  has_facts: true,
  ...over,
});
const keptItem = (kind: Kind, extra: Record<string, unknown> = {}, id = "7KQ4MZ") => ({
  app: "kept",
  id,
  name: kind === "container" ? "BOX-022-001" : kind === "place" ? "Shelf B" : "Cordless drill",
  url: `https://kept.example.invalid/l/${id}`,
  extra: { secondary: ["Kept 7KQ-4MZ"], label_defaults: defaults(kind), ...extra },
});

/** The preview answer of the hub for a Kept label: the picture and, in two headers, the variant and the directions of the tape. */
const VARIANT = { id: "kept_compact", style: "kept", direction: "across", arrangement: "side_by_side", short_code_qr: false, width_mm: 58.9, height_mm: 23 };
const BOTH = { across: { available: true, reason: null }, along: { available: true, reason: null }, hidden: false };
const answer = (variant: object = VARIANT, directions: object = BOTH) => () =>
  new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png", "X-Labelyard-Variant": JSON.stringify(variant), "X-Labelyard-Directions": JSON.stringify(directions) } });
const NO_ADDRESS = () => respond(422, apiErrorBody("web_address_required", "Kept needs its public web address before labels can be printed."));

function routes(item: unknown, over: { printer?: unknown; routes?: Record<string, unknown> } = {}, id = "7KQ4MZ") {
  return {
    [`GET /api/v1/lookup/kept/${id}`]: item,
    "GET /api/v1/printers": [PRINTER_A, over.printer ?? QL({ "62": { orientation: "across", preset: "small_qr" } })],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
    [`GET /api/v1/printers/${PRINTER_B.id}/status`]: wide,
    "POST /api/v1/render/preview": () => pngResponse(),
    [`POST /api/v1/print/${PRINTER_B.id}/batch`]: { batch_id: BATCH, printer_id: PRINTER_B.id, queued_at: "x", job_ids: [JOB] },
    "POST /api/v1/inbox/items": { revision: 2, results: [{ index: 0, outcome: "parked", item_id: "00000000-0000-4000-8000-000000000001", duplicate: false }] },
    ...over.routes,
  };
}
const open = async (item: unknown, over: { printer?: unknown; routes?: Record<string, unknown> } = {}, id = "7KQ4MZ") => {
  const api = mockApi(routes(item, over, id));
  const app = await renderApp({ path: `/lookup/kept/${id}`, info: INFO_WITH_KEPT });
  return { ...api, ...app };
};
const previews = (calls: Call[]) => calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as Record<string, unknown>);
const copies = () => screen.getByRole("spinbutton", { name: "Copies" }) as HTMLInputElement;
const printButton = () => screen.getByRole("button", { name: /^Print \d+ labels?$/ });

const styleButton = () => screen.getByRole("button", { name: /Style/ });
const directionGroup = () => screen.getByRole("radiogroup", { name: "Direction" });

describe("the Kept print dialog starts from extra.label_defaults (1.9.0 P5b, #551)", () => {
  it("the page of a place names it without its database id", async () => {
    const id = "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";
    await open(keptItem("place", {}, id), {}, encodeURIComponent(id));
    const heading = await screen.findByRole("heading", { level: 1, name: "Shelf B" });
    expect(heading.closest("header")!.textContent).not.toContain("0199b0a2");
  });

  it("a container item starts on its kind's style, automatic direction and two copies, and draws a Kept label", async () => {
    const { calls } = await open(keptItem("container"));
    await waitFor(() => expect(styleButton()).toHaveTextContent("Kept style"));
    expect(within(directionGroup()).getByRole("radio", { name: "Automatic" })).toBeChecked();
    expect(copies()).toHaveValue(2);
    // A Kept item chooses a style and a direction: no generic layout, no arrangement, no preset.
    expect(screen.queryByRole("combobox", { name: "Layout" })).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "Arrangement" })).toBeNull();
    expect(screen.queryByRole("radio", { name: "Compact" })).toBeNull();
    await screen.findByRole("img", { name: "Label preview" });
    const sent = previews(calls).at(-1)!;
    expect(sent).toMatchObject({ content_type: "kept_label", tape_mm: 62, kept_layout: { kind: "kept_style", style: "kept", orientation: "auto" }, item: { app: "kept", id: "7KQ4MZ" } });
    // The direction belongs to the style (`kept_layout`): the printer's stored default and the QL preset do not travel.
    expect(sent).not.toHaveProperty("orientation");
    expect(sent).not.toHaveProperty("layout_preset");
  });

  it.each([["place" as const], ["thing" as const]])("a %s item starts on one copy", async (kind) => {
    await open(keptItem(kind));
    await waitFor(() => expect(styleButton()).toHaveTextContent("Kept style"));
    expect(copies()).toHaveValue(1);
  });

  it("the defaults come from extra.label_defaults and not from a constant", async () => {
    // Every value differs from what a constant for Kept would say (the Kept style, automatic, one or two copies).
    const odd = defaults("thing", { style: "headline", orientation: "along", copies: 3 });
    const { calls } = await open(keptItem("thing", { label_defaults: odd }));
    await waitFor(() => expect(styleButton()).toHaveTextContent("Headline"));
    expect(within(directionGroup()).getByRole("radio", { name: "Along" })).toBeChecked();
    expect(copies()).toHaveValue(3);
    await screen.findByRole("img", { name: "Label preview" });
    expect(previews(calls).at(-1)).toMatchObject({ kept_layout: { kind: "kept_style", style: "headline", orientation: "along" } });
  });

  it("Classic starts with the stored content type and preset, which travel with the preview", async () => {
    const odd = defaults("thing", { style: "classic", classic_content_type: "qr_two_lines", classic_layout_preset: "standard" });
    const { calls } = await open(keptItem("thing", { label_defaults: odd }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Content type/ })).toHaveTextContent("QR code with two lines"));
    expect(screen.getByRole("button", { name: /Layout preset/ })).toHaveTextContent("Standard");
    await screen.findByRole("img", { name: "Label preview" });
    expect(previews(calls).at(-1)).toMatchObject({ kept_layout: { kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_two_lines", layout_preset: "standard" } } });
  });

  it("the other styles show neither of Classic's selects", async () => {
    await open(keptItem("thing"));
    await waitFor(() => expect(styleButton()).toHaveTextContent("Kept style"));
    expect(screen.queryByRole("button", { name: /Content type/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Layout preset/ })).toBeNull();
  });

  it("lists the six styles and none of the generic layouts", async () => {
    await open(keptItem("thing"));
    await waitFor(() => expect(styleButton()).toBeVisible());
    await userEvent.click(styleButton());
    const names = within(await screen.findByRole("listbox")).getAllByRole("option").map((o) => within(o).getAllByText(/./)[0]!.textContent);
    expect(names).toEqual(["Kept style", "Name first", "Headline", "Kind bar", "Tower", "Classic"]);
  });

  it("an `auto` direction is no direction: nothing is forced and no printer default travels", async () => {
    const { calls } = await open(keptItem("thing", { label_defaults: defaults("thing", { orientation: "auto" }) }), { printer: QL({ "62": { orientation: "along", preset: "compact" } }) });
    await screen.findByRole("img", { name: "Label preview" });
    expect(within(directionGroup()).getByRole("radio", { name: "Automatic" })).toBeChecked();
    const sent = previews(calls).at(-1)!;
    expect(sent).not.toHaveProperty("orientation");
    expect(sent).toMatchObject({ kept_layout: { orientation: "auto" } });
  });

  it("an `auto` default on a P-touch printer sends no direction of the page either", async () => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    const { calls } = await open(keptItem("thing", { label_defaults: defaults("thing", { orientation: "auto" }) }));
    await screen.findByRole("img", { name: "Label preview" });
    const sent = previews(calls).at(-1) as Record<string, unknown>;
    expect(sent).not.toHaveProperty("orientation");
    expect(sent).not.toHaveProperty("layout_preset");
  });

  it("choosing a style draws it again, and the print carries the style, the direction and the copies of the edit", async () => {
    const { calls } = await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.clear(copies());
    await userEvent.type(copies(), "4");
    await userEvent.click(styleButton());
    await userEvent.click(await screen.findByRole("option", { name: /Name first/ }));
    await userEvent.click(within(directionGroup()).getByRole("radio", { name: "Along" }));
    await waitFor(() => expect(previews(calls).at(-1)).toMatchObject({ kept_layout: { style: "name_first", orientation: "along" } }));
    expect(printButton()).toHaveTextContent("Print 4 labels");
    await userEvent.click(printButton());
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)).toBe(true));
    const body = JSON.parse(calls.find((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)!.body!) as { items: Record<string, unknown>[] };
    expect(body.items[0]).toMatchObject({ content_type: "kept_label", kept_layout: { kind: "kept_style", style: "name_first", orientation: "along" }, options: { copies: 4 }, lookup: { app: "kept", identifier: "7KQ4MZ" } });
    // The batch takes no direction of its own for a Kept label.
    expect(body.items[0]!.options).not.toHaveProperty("orientation");
    expect(body.items[0]!.options).not.toHaveProperty("layout_preset");
  });

  it("Add to print inbox stores the chosen style as a kept_style layout", async () => {
    const { calls } = await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    await userEvent.click(styleButton());
    await userEvent.click(await screen.findByRole("option", { name: /Tower/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")).toBe(true));
    const sent = JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/items")!.body!).items[0] as Record<string, unknown>;
    expect(sent).toMatchObject({ layout: { kind: "kept_style", style: "tower", orientation: "auto" }, copies: 2 });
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
    expect(screen.queryByRole("button", { name: /Style/ })).toBeNull();
  });

  describe("a thing whose short ID is still pending has no facts and prints its generic label", () => {
    // The hub says so itself (`has_facts: false`): the sources still list the code line, so nothing is derived from them.
    const pending = () => keptItem("thing", { label_defaults: defaults("thing", { has_facts: false }) });

    it("offers no style and no direction, and draws the generic layout of the Classic defaults", async () => {
      const { calls } = await open(pending());
      expect(await screen.findByRole("combobox", { name: "Layout" })).toBeVisible();
      expect(screen.queryByRole("button", { name: /Style/ })).toBeNull();
      // The generic layout picker keeps its own Direction group; the Kept one (with an Automatic choice) is gone.
      expect(screen.queryByRole("radio", { name: "Automatic" })).toBeNull();
      await screen.findByRole("img", { name: "Label preview" });
      const sent = previews(calls).at(-1)!;
      expect(sent).toMatchObject({ content_type: "qr_three_lines", item: { app: "kept", id: "7KQ4MZ" } });
      expect(sent).not.toHaveProperty("kept_layout");
    });

    it("prints and parks without a Kept layout", async () => {
      const { calls } = await open(pending());
      await screen.findByRole("img", { name: "Label preview" });
      await userEvent.click(printButton());
      await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)).toBe(true));
      const body = JSON.parse(calls.find((c) => c.path === `/api/v1/print/${PRINTER_B.id}/batch`)!.body!) as { items: Record<string, unknown>[] };
      expect(body.items[0]).toMatchObject({ content_type: "qr_three_lines" });
      expect(body.items[0]).not.toHaveProperty("kept_layout");
      await userEvent.click(screen.getByRole("button", { name: "Add to print inbox" }));
      await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")).toBe(true));
      const parked = JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/items")!.body!).items[0] as Record<string, unknown>;
      expect(parked.layout ?? null).not.toMatchObject({ kind: "kept_style" });
    });

    it("an answer without the flag is treated as no facts, never as facts", async () => {
      const withoutFlag = { ...defaults("thing"), has_facts: undefined }; // JSON drops it, as an old hub would
      await open(keptItem("thing", { label_defaults: withoutFlag }));
      expect(await screen.findByRole("combobox", { name: "Layout" })).toBeVisible();
      expect(screen.queryByRole("button", { name: /Style/ })).toBeNull();
    });

    it("a thing with its short ID keeps the Kept style (counter-test)", async () => {
      await open(keptItem("thing"));
      await waitFor(() => expect(styleButton()).toHaveTextContent("Kept style"));
      expect(screen.queryByRole("combobox", { name: "Layout" })).toBeNull();
    });
  });

  it.each([
    ["an unknown content type", { classic_content_type: "fancy" }],
    ["copies out of range", { copies: 99 }],
    ["a preset the hub does not know", { classic_layout_preset: "huge" }],
    ["a style this build does not know", { style: "sparkle" }],
  ])("%s in the defaults is ignored: the start is the one of an item the hub gave no defaults", async (_name, bad) => {
    await open(keptItem("container", { label_defaults: defaults("container", bad) }));
    // The printer's own stored layout, one copy, and the generic start (the client holds no Kept layout).
    expect(await screen.findByRole("radio", { name: "Small QR" })).toBeChecked();
    expect(copies()).toHaveValue(1);
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_two_lines");
    expect(screen.queryByRole("region", { name: "Where each line comes from" })).toBeNull();
  });
});

describe("the preview says what the hub drew (mockup P5b-3)", () => {
  const onTape = async (item: unknown, preview: () => Response, tape: Record<string, unknown>) => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    const api = mockApi({
      ...routes(item),
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, tape),
      "POST /api/v1/render/preview": preview,
    });
    await renderApp({ path: "/lookup/kept/7KQ4MZ", info: INFO_WITH_KEPT });
    return api;
  };

  it("names the variant, its arrangement and size under the picture", async () => {
    await open(keptItem("container"), { routes: { "POST /api/v1/render/preview": answer({ ...VARIANT, style: "name_first", direction: "along", arrangement: "side_by_side", width_mm: 52.9, height_mm: 9.9 }) } });
    expect(await screen.findByText("Name first, along")).toBeVisible();
    expect(screen.getByText(/side by side/)).toBeVisible();
    expect(screen.getByText(/52\.9 × 9\.9 mm/)).toBeVisible();
  });

  it("says when the hub drew another style, and when it printed along instead of across", async () => {
    const variant = { ...VARIANT, id: "kept_tape_12", style: "kept", direction: "along", fallback_from: "tower", direction_note: "tape_too_narrow_for_across" };
    await open(keptItem("container", { label_defaults: defaults("container", { style: "tower", orientation: "across" }) }), {
      routes: { "POST /api/v1/render/preview": answer(variant, { across: { available: false, reason: "tape_too_narrow_for_across" }, along: { available: true, reason: null }, hidden: false }) },
    });
    expect(await screen.findByText("Style changed")).toBeVisible();
    expect(screen.getByText("Tower is not available on this tape. Drawn as Kept style.")).toBeVisible();
    expect(screen.getByText("Direction changed")).toBeVisible();
    expect(screen.getByText("This tape is too narrow for an across label. Printed along.")).toBeVisible();
  });

  it("the Tower fixes Across and turns Along off with the hub's reason", async () => {
    await open(keptItem("container", { label_defaults: defaults("container", { style: "tower" }) }), {
      routes: { "POST /api/v1/render/preview": answer({ ...VARIANT, id: "tower", style: "tower", arrangement: "stacked" }, { across: { available: true, reason: null }, along: { available: false, reason: "tower_is_stacked" }, hidden: false }) },
    });
    const group = await screen.findByRole("radiogroup", { name: "Direction" });
    await waitFor(() => expect(within(group).getByRole("radio", { name: "Along" })).toBeDisabled());
    expect(within(group).getByRole("radio", { name: "Across" })).toBeChecked();
    expect(within(group).getByRole("radio", { name: "Automatic" })).toBeDisabled();
    expect(within(group).getByText("The Tower always stands across.")).toBeVisible();
  });

  it("Along on the 62 mm roll is off with the hub's reason", async () => {
    await open(keptItem("thing"), {
      routes: { "POST /api/v1/render/preview": answer(VARIANT, { across: { available: true, reason: null }, along: { available: false, reason: "ql62_across_only" }, hidden: false }) },
    });
    const group = await screen.findByRole("radiogroup", { name: "Direction" });
    await waitFor(() => expect(within(group).getByRole("radio", { name: "Along" })).toBeDisabled());
    expect(within(group).getByRole("radio", { name: "Across" })).toBeEnabled();
    expect(within(group).getByText("The 62 mm roll prints Kept labels across only.")).toBeVisible();
  });

  it("Across on this tape is off with the hub's reason", async () => {
    await onTape(keptItem("thing"), answer(VARIANT, { across: { available: false, reason: "tape_too_narrow_for_across" }, along: { available: true, reason: null }, hidden: false }), { tape_loaded: "12mm laminated", tape_width_mm: 12 });
    const group = await screen.findByRole("radiogroup", { name: "Direction" });
    await waitFor(() => expect(within(group).getByRole("radio", { name: "Across" })).toBeDisabled());
    expect(within(group).getByRole("radio", { name: "Along" })).toBeEnabled();
    expect(within(group).getByText("This tape is too narrow for an across label.")).toBeVisible();
  });

  it("the QR code note shows on 9 and 6 mm tape", async () => {
    await onTape(keptItem("thing"), answer({ ...VARIANT, id: "kept_tape_9_short", direction: "along", short_code_qr: true, width_mm: 56, height_mm: 9 }), { tape_loaded: "9mm laminated", tape_width_mm: 9 });
    expect(await screen.findByText("The QR code holds the short code, not the web address.")).toBeVisible();
    expect(screen.getByText(/On 9 mm and 6 mm tape the full address does not fit/)).toBeVisible();
  });

  it("there is no note where the code is the address", async () => {
    await open(keptItem("thing"), { routes: { "POST /api/v1/render/preview": answer() } });
    await screen.findByText(/Drawn as/);
    expect(screen.queryByText(/short code, not the web address/)).toBeNull();
    expect(screen.queryByText("Style changed")).toBeNull();
  });

  it("is hidden for a die-cut roll", async () => {
    await open(keptItem("thing"), { routes: { "POST /api/v1/render/preview": answer(VARIANT, { across: { available: true, reason: null }, along: { available: true, reason: null }, hidden: true }) } });
    await screen.findByText(/Drawn as/);
    await waitFor(() => expect(screen.queryByRole("radiogroup", { name: "Direction" })).toBeNull());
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
  const blocked = (kind: Kind = "container") => keptItem(kind, { label_blocked: "web_address_required", label_blocked_for: "address" });
  const refused = { routes: { "POST /api/v1/render/preview": NO_ADDRESS } };

  it("explains the missing address and links to the Kept connection settings", async () => {
    await open(blocked(), refused);
    const note = await screen.findByRole("alert", { name: /web address/i });
    expect(note).toHaveTextContent("Settings › Integrations › Kept");
    expect(within(note).getByRole("link", { name: /Public web address/ })).toHaveAttribute("href", "/settings/integrations/kept/connection");
  });

  it("asks the hub for the label: only where the hub says the variant needs the address, nothing prints", async () => {
    const { calls } = await open(blocked(), refused);
    await screen.findByRole("alert", { name: /web address/i });
    expect(printButton()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(previews(calls).length).toBeGreaterThan(0);
  });

  it("holds the print back until the hub has answered, without a note", async () => {
    let release: (r: Response) => void = () => {};
    const slow = () => new Promise<Response>((resolve) => (release = resolve));
    await open(blocked(), { routes: { "POST /api/v1/render/preview": slow } });
    await waitFor(() => expect(printButton()).toBeDisabled());
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    release(answer()());
    await waitFor(() => expect(printButton()).toBeEnabled());
  });

  it("a tape the code fits without the address prints without it: 9 mm, the short code", async () => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    mockApi({
      ...routes(blocked()),
      [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { tape_loaded: "9mm laminated", tape_width_mm: 9 }),
      "POST /api/v1/render/preview": answer({ ...VARIANT, id: "kept_tape_9_short", direction: "along", short_code_qr: true }),
    });
    await renderApp({ path: "/lookup/kept/7KQ4MZ", info: INFO_WITH_KEPT });
    expect(await screen.findByText("The QR code holds the short code, not the web address.")).toBeVisible();
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    expect(printButton()).toBeEnabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
  });

  it("a Kept item with an address shows no such note", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    expect(printButton()).toBeEnabled();
  });

  it("an admin gets the link to the setting, a print key is told to ask an admin", async () => {
    await open(blocked(), refused);
    const adminNote = await screen.findByRole("alert", { name: /web address/i });
    expect(within(adminNote).getByRole("link", { name: /Public web address/ })).toBeVisible();
    cleanup();
    mockApi(routes(blocked(), refused));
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
