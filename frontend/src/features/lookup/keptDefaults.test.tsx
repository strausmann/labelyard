// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO, renderApp } from "../../test-utils";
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
const KEPT = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: true, asn: false } as never;
const INFO_WITH_KEPT = { integrations: [...INFO.integrations, KEPT] };
const QL = (layout_defaults: Record<string, unknown> = {}) => ({ ...PRINTER_B, paused: false, layout_defaults });
const wide = status(PRINTER_B.id, { tape_loaded: "62mm", tape_width_mm: 62 });

type Kind = "container" | "place" | "thing";
const defaults = (kind: Kind, over: Record<string, unknown> = {}) => ({
  content_type: "qr_three_lines",
  layout_preset: "compact",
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
    const odd = defaults("thing", { content_type: "qr_two_lines", layout_preset: "standard", copies: 3 });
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
    await userEvent.click(screen.getByRole("button", { name: "Print now" }));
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
    ["an unknown content type", { content_type: "fancy" }],
    ["copies out of range", { copies: 99 }],
    ["a preset the hub does not know", { layout_preset: "huge" }],
  ])("%s in the defaults is ignored: the start is the one of an item the hub gave no defaults", async (_name, bad) => {
    await open(keptItem("container", { label_defaults: defaults("container", bad) }));
    // The printer's own stored layout, one copy, and the layout a Kept item has when it is added without a lookup.
    expect(await screen.findByRole("radio", { name: "Small QR" })).toBeChecked();
    expect(copies()).toHaveValue(1);
    expect(screen.getByRole("combobox", { name: "Layout" })).toHaveValue("qr_three_lines");
    expect(screen.queryByRole("region", { name: "Where each line comes from" })).toBeNull();
  });
});

describe("the preview shows where each line comes from (mockup P4-6)", () => {
  const panel = async () => screen.findByRole("region", { name: "Where each line comes from" });

  it("a container: name, brand and model, the code, and the QR address from the lookup", async () => {
    await open(keptItem("container"));
    const section = await panel();
    expect(within(section).getByText("QR code")).toBeVisible();
    expect(within(section).getByText("https://kept.example.invalid/l/7KQ4MZ")).toBeVisible();
    expect(within(section).getByText("BOX-022-001")).toBeVisible();
    expect(within(section).getByText(/brand and model/i)).toBeVisible();
    expect(within(section).getByText("Kept 7KQ-4MZ")).toBeVisible();
    expect(within(section).getByText(/The place is left off on purpose/)).toBeVisible();
  });

  it("a place: its name, its path, the code", async () => {
    await open(keptItem("place"));
    const section = await panel();
    expect(within(section).getByText("Shelf B")).toBeVisible();
    expect(within(section).getByText(/path of the place/i)).toBeVisible();
    expect(within(section).queryByText(/The place is left off/)).toBeNull();
  });

  it("a thing: its name, where it is, the code", async () => {
    await open(keptItem("thing"));
    const section = await panel();
    expect(within(section).getByText("Cordless drill")).toBeVisible();
    expect(within(section).getByText(/where it is/i)).toBeVisible();
  });

  it("the copies hint of a container names the two sides of the box", async () => {
    await open(keptItem("container"));
    expect(await screen.findByText("Two labels: one for each side of the box.")).toBeVisible();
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
    expect(screen.getByRole("button", { name: "Print now" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
    expect(previews(calls)).toEqual([]);
  });

  it("a Kept item with an address shows no such note", async () => {
    await open(keptItem("container"));
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Print now" })).toBeEnabled();
  });
});
