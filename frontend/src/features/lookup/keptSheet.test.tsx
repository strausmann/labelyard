// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { INFO, renderApp } from "../../test-utils";
import { mockApi, PAGE_PRINTER, pngResponse, PRINTER_A } from "../test-api";
import { conflict, previewFor, routes, P } from "../sheets/print/testkit";

// A Kept item without a web address, with a QR layout, on a page printer (Codex on #545): the sheet section stays, and the
// sheet type decides. A type without QR draws the layout as text; one with QR is refused by the hub.
const KEPT = { name: "kept", configured: true, searchable: true, lookup: true, search: true, details: false, asn: false, label_defaults: true } as never;
const ITEM = {
  app: "kept",
  id: "7KQ4MZ",
  name: "BOX-022-001",
  url: null,
  extra: {
    label_blocked: "web_address_required",
    label_defaults: {
      sources: [],
      style: "classic",
      classic_content_type: "qr_three_lines",
      classic_layout_preset: "compact",
      orientation: "across",
      copies: 1,
      medium: "A4 sheet",
      kind: "container",
      has_facts: true,
    },
  },
};

beforeEach(() => localStorage.setItem("lph.printer", PAGE_PRINTER.id));
afterEach(() => cleanup());

const open = async (preview: unknown) => {
  const api = mockApi(
    routes({
      printers: [PRINTER_A, PAGE_PRINTER],
      preview,
      extra: { "GET /api/v1/lookup/kept/7KQ4MZ": ITEM },
    }),
  );
  await renderApp({ path: "/lookup/kept/7KQ4MZ", info: { integrations: [...INFO.integrations, KEPT] } });
  return api;
};

describe("a Kept item without a web address, printed on a sheet", () => {
  it("a sheet type without QR codes takes it: the sheet section is there and the preview is asked for", async () => {
    const mapped = previewFor("L4736-0001", [18]);
    mapped.pages[0]!.cells = mapped.pages[0]!.cells.map((c) => (c.state === "new" ? { ...c, mapped: true } : c));
    const { calls } = await open(mapped);
    expect(await screen.findByRole("combobox", { name: "Sheet type" })).toBeVisible();
    expect(screen.queryByRole("alert", { name: /web address/i })).toBeNull();
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/print/${P}/sheet/preview`)).toBe(true));
    expect(screen.getByText(/A sheet type without QR codes prints this label as text/)).toBeVisible();
  });

  it("a style picked for a tape printer is not sent for a sheet: the page says the sheet follows the kind", { timeout: 15000 }, async () => {
    localStorage.setItem("lph.printer", PRINTER_A.id);
    const { calls } = mockApi(
      routes({
        printers: [PRINTER_A, PAGE_PRINTER],
        preview: previewFor("L4736-0001", [18]),
        extra: {
          "GET /api/v1/lookup/kept/7KQ4MZ": ITEM,
          "POST /api/v1/render/preview": () => pngResponse(),
          "POST /api/v1/inbox/items": { revision: 2, results: [{ index: 0, outcome: "parked", item_id: "00000000-0000-4000-8000-000000000001", duplicate: false }] },
        },
      }),
    );
    await renderApp({ path: "/lookup/kept/7KQ4MZ", info: { integrations: [...INFO.integrations, KEPT] } });
    await userEvent.click(await screen.findByRole("button", { name: /Style/ }, { timeout: 8000 }));
    await userEvent.click(await screen.findByRole("option", { name: /Tower/ }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Printer" }), PAGE_PRINTER.id);
    expect(await screen.findByText(/A sheet label follows the default of its kind/)).toBeVisible();
    // What the sheet draws and what the inbox stores carry the kind's layout (the item's defaults), not the pick.
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/print/${P}/sheet/preview`)).toBe(true));
    expect(calls.filter((c) => c.path === `/api/v1/print/${P}/sheet/preview`).at(-1)!.body).not.toContain("tower");
    for (const [index, button] of screen.getAllByRole("button", { name: "Add to print inbox" }).entries()) {
      await userEvent.click(button);
      await waitFor(() => expect(calls.filter((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")).toHaveLength(index + 1));
    }
    for (const call of calls.filter((c) => c.method === "POST" && c.path === "/api/v1/inbox/items")) {
      const sent = JSON.parse(call.body!).items[0] as Record<string, unknown>;
      expect(sent.layout).toEqual({ kind: "kept_style", style: "classic", orientation: "across", classic: { content_type: "qr_three_lines", layout_preset: "compact" } });
    }
  });

  it("a sheet type with QR codes is refused by the hub, and the page says why", { timeout: 15000 }, async () => {
    await open(() => conflict(422, "web_address_required", "Kept needs its public web address before labels can be printed."));
    expect(await screen.findByRole("alert", {}, { timeout: 8000 })).toHaveTextContent(/no public web address yet/i);
    expect(screen.getByRole("combobox", { name: "Sheet type" })).toBeVisible();
  });
});
