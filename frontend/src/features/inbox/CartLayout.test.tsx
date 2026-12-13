// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen } from "@testing-library/react";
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

// The inbox print takes no direction or arrangement: the server draws with the layout saved for the printer and tape
// (backend/app/api/routes/inbox_print.py), so the page offers no choice it could not honour.
describe("the QL 62 mm layout in the print inbox", () => {
  it("offers no direction choice and sends only the lines; the preview comes from the server", async () => {
    localStorage.setItem("lph.printer", PRINTER_B.id);
    const lines = [inboxLine("1", { title: "Cordless drill", source_app: "snipeit", item_ref: "42" })];
    const { calls } = mockApi({
      "GET /api/v1/inbox": () => inboxRead(lines),
      "GET /api/v1/printers": [PRINTER_A, { ...PRINTER_B, paused: false, layout_defaults: { "62": { orientation: "across", preset: "small_qr" } } }],
      [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id, { tape_loaded: "62mm", tape_width_mm: 62 }),
      "POST /api/v1/inbox/preview": () => pngResponse(),
      "POST /api/v1/inbox/check": { results: [{ item_id: lines[0]!.id, ok: true }] },
      [`POST /api/v1/inbox/print/${PRINTER_B.id}`]: { batch_id: BATCH, printer_id: PRINTER_B.id, queued_at: "x", job_ids: ["a"], data_sources: [], kept_changed: [], sub_job_size: 50 },
      "POST /api/v1/inbox/remove": { removed: [], revision: 2 },
    });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("img", { name: "Label preview" });
    expect(screen.queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    const preview = JSON.parse(calls.filter((c) => c.path === "/api/v1/inbox/preview").at(-1)!.body!);
    expect(preview).toEqual({ item_id: lines[0]!.id, printer_key: PRINTER_B.id });
    await userEvent.click(screen.getByRole("button", { name: "Print 1 of 1 label" }));
    await screen.findByText(/1 label sent to Office QL-820NWB/);
    const post = JSON.parse(calls.find((c) => c.path === `/api/v1/inbox/print/${PRINTER_B.id}`)!.body!);
    expect(Object.keys(post).sort()).toEqual(["items"]);
  });
});
