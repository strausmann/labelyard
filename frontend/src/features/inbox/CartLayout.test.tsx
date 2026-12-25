// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "../../test-utils";
import { inboxLine, inboxRead, mockApi, pngResponse, PRINTER_A, PRINTER_B, seedCart, status } from "../test-api";

const BATCH = "cccccccc-0000-4000-8000-000000000001";

beforeEach(() => {
  localStorage.clear();
  seedCart();
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

const SPOOL = { kind: "content_type", content_type: "spool_classic" };

function inboxServer(lines: ReturnType<typeof inboxLine>[], printer: typeof PRINTER_B | typeof PRINTER_A, tape: Record<string, unknown>, extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/v1/inbox": () => inboxRead(lines),
    "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, paused: false, layout_defaults: { "62": { orientation: "across", preset: "small_qr" } } }],
    [`GET /api/v1/printers/${printer.id}/status`]: status(printer.id, tape),
    "POST /api/v1/inbox/preview": () => pngResponse(),
    "POST /api/v1/inbox/check": (init: RequestInit) => ({ results: (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => ({ item_id: i.id, ok: true })) }),
    [`POST /api/v1/inbox/print/${printer.id}`]: { batch_id: BATCH, printer_id: printer.id, queued_at: "x", job_ids: ["a"], data_sources: [], kept_changed: [], sub_job_size: 50 },
    "POST /api/v1/inbox/remove": { removed: [], revision: 2 },
    ...extra,
  });
}

describe("the QL 62 mm layout in the print inbox", () => {
  it("previews with the stored default and sends the choice with the check, the preview and the print", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const lines = [inboxLine("1", { title: "Cordless drill", source_app: "snipeit", item_ref: "42" })];
    const { calls } = inboxServer(lines, PRINTER_B, { tape_loaded: "62mm", tape_width_mm: 62 });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("radio", { name: "Small QR" })).toBeChecked();
    await screen.findByRole("img", { name: "Label preview" });
    expect(JSON.parse(calls.filter((c) => c.path === "/api/v1/inbox/preview").at(-1)!.body!)).toEqual({
      item_id: lines[0]!.id,
      printer_key: PRINTER_B.id,
      orientation: "across",
      layout_preset: "small_qr",
    });
    await userEvent.click(screen.getByRole("radio", { name: "Standard" }));
    await waitFor(() => expect(JSON.parse(calls.filter((c) => c.path === "/api/v1/inbox/check").at(-1)!.body!)).toMatchObject({ orientation: "across", layout_preset: "standard" }));
    await userEvent.click(screen.getByRole("button", { name: "Print 1 of 1 label" }));
    await screen.findByText(/1 label sent to Office QL-820NWB/);
    const post = JSON.parse(calls.find((c) => c.path === `/api/v1/inbox/print/${PRINTER_B.id}`)!.body!);
    expect(post).toEqual({ items: [{ id: lines[0]!.id, version: 1 }], orientation: "across", layout_preset: "standard" });
  });

  it("offers no choice on a P-touch printer and sends the print without one", async () => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    const lines = [inboxLine("1", { title: "Cordless drill", source_app: "snipeit", item_ref: "42" })];
    const { calls } = inboxServer(lines, PRINTER_A, { tape_loaded: "62mm", tape_width_mm: 62 });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 1 of 1 label" }));
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/inbox/print/${PRINTER_A.id}`)).toBe(true));
    expect(screen.queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    expect(JSON.parse(calls.find((c) => c.path === `/api/v1/inbox/print/${PRINTER_A.id}`)!.body!)).toEqual({ items: [{ id: lines[0]!.id, version: 1 }] });
  });

  it("a selection of spool labels only hides the picker and sends no direction", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const lines = [inboxLine("1", { title: "PLA red", source_app: "spoolman", item_ref: "7", layout: SPOOL })];
    const { calls } = inboxServer(lines, PRINTER_B, { tape_loaded: "62mm", tape_width_mm: 62 });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Print 1 of 1 label" }));
    await screen.findByText(/1 label sent to Office QL-820NWB/);
    const post = JSON.parse(calls.find((c) => c.path === `/api/v1/inbox/print/${PRINTER_B.id}`)!.body!);
    expect(Object.keys(post)).toEqual(["items"]);
  });

  it("a mixed selection keeps the picker", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const lines = [inboxLine("1", { title: "Cordless drill", source_app: "snipeit", item_ref: "42" }), inboxLine("2", { title: "PLA red", source_app: "spoolman", item_ref: "7", layout: SPOOL })];
    inboxServer(lines, PRINTER_B, { tape_loaded: "62mm", tape_width_mm: 62 });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("radiogroup", { name: "Direction" })).toBeVisible();
  });
});

describe("the layout of a Kept line in the print inbox (mockup P5b-4)", () => {
  const kept = (layout: Record<string, unknown>, version = 1) => inboxLine("1", { title: "Cordless drill", source_app: "kept", item_ref: "K7D2QX", layout, version });
  const BOTH = { across: { available: true, reason: null }, along: { available: true, reason: null }, hidden: false };
  const TOWER = { across: { available: true, reason: null }, along: { available: false, reason: "tower_is_stacked" }, hidden: false };
  const VARIANT = { id: "kept_compact", style: "kept", direction: "across", arrangement: "side_by_side", short_code_qr: false };
  const pngWith = (variant: object, directions: object) => () =>
    new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png", "X-Labelyard-Variant": JSON.stringify(variant), "X-Labelyard-Directions": JSON.stringify(directions) } });

  /** One Kept line whose layout the server changes on a PATCH, like the real one (the version goes up). */
  function keptServer(first: Record<string, unknown>) {
    let line = kept(first);
    const api = inboxServer([line], PRINTER_B, { tape_loaded: "62mm", tape_width_mm: 62 }, {
      "GET /api/v1/inbox": () => inboxRead([line]),
      "PATCH /api/v1/inbox/items/*": (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as { layout: Record<string, unknown>; version: number };
        line = kept(body.layout, body.version + 1);
        return line;
      },
      "POST /api/v1/inbox/check": (init: RequestInit) => ({
        results: (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => ({ item_id: i.id, ok: true, variant: VARIANT, directions: line.layout?.style === "tower" ? TOWER : BOTH })),
      }),
      "POST /api/v1/inbox/preview": () => pngWith({ ...VARIANT, style: line.layout?.style as string }, line.layout?.style === "tower" ? TOWER : BOTH)(),
    });
    return api;
  }
  const patches = (calls: { method: string; path: string; body?: string }[]) => calls.filter((c) => c.method === "PATCH").map((c) => JSON.parse(c.body!) as Record<string, unknown>);

  it("saves a chosen style as a kept_style layout and shows what the hub says about it", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const { calls } = keptServer({ kind: "kept_style", style: "kept", orientation: "auto" });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: /^Label layout of Cordless drill: Kept style · Automatic/ }));
    const panel = await screen.findByRole("group", { name: "Label layout for Cordless drill" });
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Tower/ }));
    await waitFor(() => expect(patches(calls)).toEqual([{ layout: { kind: "kept_style", style: "tower", orientation: "auto" }, version: 1 }]));
    // The Tower is stacked by nature: the hub's answer for the saved line fixes Across.
    const direction = await within(panel).findByRole("radiogroup", { name: "Direction" });
    await waitFor(() => expect(within(direction).getByRole("radio", { name: "Along" })).toBeDisabled());
    expect(within(direction).getByRole("radio", { name: "Across" })).toBeChecked();
    // The generic layout select is gone for a Kept line, and the page's own direction picker stays for the printer.
    expect(screen.queryByRole("combobox", { name: /Layout of Cordless drill/ })).toBeNull();
  });

  it("two choices in a row are two saves, the second against the version the first left", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const { calls } = keptServer({ kind: "kept_style", style: "kept", orientation: "auto" });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: /^Label layout of Cordless drill/ }));
    const panel = await screen.findByRole("group", { name: "Label layout for Cordless drill" });
    const direction = await within(panel).findByRole("radiogroup", { name: "Direction" });
    await userEvent.click(within(direction).getByRole("radio", { name: "Along" }));
    await userEvent.click(within(direction).getByRole("radio", { name: "Across" }));
    await waitFor(() => expect(patches(calls)).toHaveLength(2));
    expect(patches(calls).map((p) => p.version)).toEqual([1, 2]);
    expect(patches(calls).map((p) => (p.layout as { orientation: string }).orientation)).toEqual(["along", "across"]);
  });

  it("a Grocy line keeps its generic layout select", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    inboxServer([inboxLine("2", { title: "Oat milk", source_app: "grocy", item_ref: "p:12" })], PRINTER_B, { tape_loaded: "62mm", tape_width_mm: 62 });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("combobox", { name: "Layout of Oat milk" })).toBeVisible();
  });
});
