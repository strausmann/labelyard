// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor } from "@testing-library/react";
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
