// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { APP_WAIT, renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import type * as Ql from "../layout/ql";
import { apiErrorBody, inboxLine, inboxRead, mockApi, pngResponse, PRINTER_A, respond, seedCart, status } from "../test-api";
import { SELECTION_KEY } from "./selection";

// The check, the previews and the copies are sent 400 ms after the last change (tested in layout/ql.test.ts and
// InboxLine.test.tsx); here the wait is cut to 20 ms.
vi.mock("../layout/ql", async (importOriginal) => {
  const real = await importOriginal<typeof Ql>();
  return { ...real, useDebounced: <T,>(value: T, ms: number) => real.useDebounced(value, Math.min(ms, 20)) };
});

vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const BATCH = "cccccccc-0000-4000-8000-000000000001";
type Line = ReturnType<typeof inboxLine>;
const oat = () => inboxLine("1", { title: "Oat milk", source_app: "grocy", item_ref: "p:12", origin: "webhook", origin_detail: "grocy" });
const flour = () => inboxLine("2", { title: "Wheat flour", source_app: "grocy", item_ref: "s:5f", copies: 2 });
const spool = () => inboxLine("3", { title: "PLA red", source_app: "spoolman", item_ref: "7", layout: { kind: "content_type", content_type: "spool_classic" } });
const banner = () =>
  inboxLine("4", { kind: "image", title: "Shelf banner", source_app: "api", item_ref: null, snapshot: null, image: { width_px: 696, height_px: 306, mime: "image/png", size_bytes: 10 }, origin: "api", origin_detail: "label-bot" });

beforeEach(() => {
  localStorage.clear();
  seedCart();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

/** A server whose inbox is `lines` and which accepts a print; `extra` overrides any route. */
function server(lines: Line[], extra: Record<string, unknown> = {}) {
  let current = lines;
  const routes: Record<string, unknown> = {
    "GET /api/v1/inbox": () => inboxRead(current),
    "GET /api/v1/printers": [PRINTER_A],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { tape_loaded: "24mm", tape_width_mm: 24 }),
    "POST /api/v1/inbox/preview": () => pngResponse(),
    "POST /api/v1/inbox/check": (init: RequestInit) => ({ results: (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => ({ item_id: i.id, ok: true })) }),
    [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: (init: RequestInit) => {
      const ids = (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => i.id);
      current = current.filter((l) => !ids.includes(l.id));
      return { batch_id: BATCH, printer_id: PRINTER_A.id, queued_at: "x", job_ids: ["a"], data_sources: [], kept_changed: [], sub_job_size: 50 };
    },
    "POST /api/v1/inbox/remove": (init: RequestInit) => {
      const ids = (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => i.id);
      current = current.filter((l) => !ids.includes(l.id));
      return { removed: ids, revision: 2 };
    },
    "DELETE /api/v1/inbox/items/*": (_init: RequestInit, url: URL) => {
      const id = url.pathname.split("/").pop()!;
      current = current.filter((l) => l.id !== id);
      return { removed: [id], revision: 2 };
    },
    "PATCH /api/v1/inbox/items/*": (init: RequestInit, url: URL) => {
      const line = current.find((l) => l.id === url.pathname.split("/").pop())!;
      const body = JSON.parse(String(init.body)) as { copies?: number; layout?: Line["layout"]; version: number };
      if (body.version !== line.version) return respond(409, apiErrorBody("inbox_item_changed", "changed"));
      Object.assign(line, { copies: body.copies ?? line.copies, layout: body.layout ?? line.layout, version: line.version + 1 });
      return line;
    },
    ...extra,
  };
  return { ...mockApi(routes), set: (next: Line[]) => (current = next) };
}
const printCalls = (calls: { method: string; path: string; body?: string }[]) => calls.filter((c) => c.method === "POST" && c.path === `/api/v1/inbox/print/${PRINTER_A.id}`);

describe("InboxPage", () => {
  it("renders upstream text as text everywhere", async () => {
    const hostile = `<img src=x onerror=alert(1)>‮‏${"y".repeat(500)}`;
    server([inboxLine("1", { title: hostile, source_app: "grocy", item_ref: "p:1" })]);
    await renderApp({ path: "/inbox" });
    const list = await screen.findByRole("list", { name: "Print inbox" });
    expect(list.querySelector("img")).toBeNull();
    expect(within(list).getByRole("link")).toHaveTextContent(hostile);
    expect(screen.getByRole("checkbox", { name: `Select ${hostile}` })).toBeVisible();
    expect(screen.getByRole("button", { name: "Print 1 of 1 label" })).toBeVisible();
    expect(document.querySelectorAll("[onerror]")).toHaveLength(0);
  });

  it("lists every line kind with its app and id, and selects the label lines by default", async () => {
    server([oat(), spool(), banner()]);
    await renderApp({ path: "/inbox" });
    const list = await screen.findByRole("list", { name: "Print inbox" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Print 2 of 3 labels" })).toBeEnabled();
    expect(screen.getByText("2 selected")).toBeVisible();
  });

  it("the name link goes to the item view and never to upstream", async () => {
    server([oat()]);
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("link", { name: "Oat milk" })).toHaveAttribute("href", "/lookup/grocy/p%3A12");
  });

  it("tri-state header: all selected clears, partly selected selects all", async () => {
    server([oat(), flour(), spool()]);
    await renderApp({ path: "/inbox" });
    const header = await screen.findByRole("checkbox", { name: "Select all lines" });
    expect(header).toBeChecked();
    await userEvent.click(header);
    expect(screen.getByRole("button", { name: /^Print 0 of 4 labels/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Oat milk" }));
    expect((header as HTMLInputElement).indeterminate).toBe(true);
    expect(screen.getByRole("button", { name: "Clear selection" })).toBeVisible();
    await userEvent.click(header);
    expect(screen.getByRole("button", { name: "Print 4 of 4 labels" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByRole("button", { name: "Clear selection" })).toBeNull();
  });

  it("Space toggles the focused row, arrow keys move focus, and there is one tab stop", async () => {
    server([oat(), flour(), spool()]);
    await renderApp({ path: "/inbox" });
    await screen.findByRole("list", { name: "Print inbox" });
    const rows = ["Oat milk", "Wheat flour", "PLA red"].map((n) => screen.getByRole("checkbox", { name: `Select ${n}` }));
    expect(rows.map((r) => r.tabIndex)).toEqual([0, -1, -1]);
    rows[0]!.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(rows[1]).toHaveFocus();
    expect(rows.map((r) => r.tabIndex)).toEqual([-1, 0, -1]);
    await userEvent.keyboard(" ");
    expect(rows[1]).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Print 2 of 4 labels" })).toBeVisible();
    await userEvent.keyboard("{ArrowUp}{ArrowUp}");
    expect(rows[0]).toHaveFocus();
  });

  it("the whole row toggles but the copies field and Remove do not", async () => {
    server([oat(), flour()]);
    await renderApp({ path: "/inbox" });
    const row = (await screen.findByRole("link", { name: "Oat milk" })).closest("li")!;
    await userEvent.click(row);
    expect(screen.getByRole("button", { name: "Print 2 of 3 labels" })).toBeVisible();
    await userEvent.click(within(row).getByRole("spinbutton", { name: "Copies of Oat milk" }));
    expect(screen.getByRole("button", { name: "Print 2 of 3 labels" })).toBeVisible();
  });

  it("the selection survives a reload of the page on this device", async () => {
    server([oat(), flour()]);
    const first = await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Oat milk" }));
    first.unmount();
    expect(JSON.parse(localStorage.getItem(SELECTION_KEY)!)).toEqual([flour().id]);
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("button", { name: "Print 2 of 3 labels" })).toBeVisible();
  });

  it("print button names count and total in labels", async () => {
    server([oat(), flour()]);
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Oat milk" }));
    expect(screen.getByRole("button", { name: "Print 2 of 3 labels" })).toBeVisible();
  });

  it("over 500 labels is disabled with its reason", async () => {
    server(Array.from({ length: 51 }, (_, n) => inboxLine(String(n + 1), { copies: 10 })));
    await renderApp({ path: "/inbox" });
    const button = await screen.findByRole("button", { name: /^Print 510 of 510 labels/ });
    expect(button).toBeDisabled();
    expect(screen.getByText("At most 500 labels per print")).toBeVisible();
  });

  it("read-only: no print button, no copies, no remove, and says why; selection still works", async () => {
    server([oat(), flour()]);
    await renderApp({ path: "/inbox", session: { ...SIGNED_IN, scope: "read" } });
    await screen.findByRole("list", { name: "Print inbox" });
    expect(screen.queryByRole("button", { name: /^Print \d/ })).toBeNull();
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove/ })).toBeNull();
    expect(screen.getByText("Printing needs a print key.")).toBeVisible();
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Oat milk" }));
    expect(screen.getByRole("checkbox", { name: "Select Oat milk" })).not.toBeChecked();
  });

  it("on a phone the sticky bottom bar holds Clear selection and the print button, and the panel has none", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }));
    server([oat(), flour()]);
    await renderApp({ path: "/inbox" });
    const bar = (await screen.findByRole("button", { name: "Print 3 of 3 labels" })).parentElement!;
    expect(within(bar).getByRole("button", { name: "Clear selection" })).toBeVisible();
    expect(bar.className).toContain("fixed");
    // Above the shell's tab bar (5.5 rem + the home indicator) and above the keyboard, like the other action bars.
    expect(bar.className).toContain("bottom-[max(calc(5.5rem_+_env(safe-area-inset-bottom,0px))");
    expect(bar.className).toContain("var(--vvh)");
    expect(bar.className).not.toContain("bottom-0");
    // Focus scrolling keeps clear of it (index.css: html:has(.action-bar)).
    expect(bar).toHaveClass("action-bar");
    expect(within(bar).getByText("2 selected")).toBeVisible();
    const panel = screen.getByRole("region", { name: "Print" });
    expect(within(panel).queryByRole("button", { name: /^Print \d/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Print \d/ })).toHaveLength(1);
  });

  // "3 von 3 Etiketten drucken" wrapped to three lines inside the fixed 44 px height at 390 px and spilled out of the button.
  it("the print button grows with its label and the phone bar wraps it onto its own row instead of squeezing it", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }));
    server([oat(), flour()]);
    await renderApp({ path: "/inbox" });
    const button = await screen.findByRole("button", { name: "Print 3 of 3 labels" });
    expect(button.className).toContain("min-h-11");
    expect(button.className).not.toMatch(/(^|\s)h-11(\s|$)/);
    expect(button.parentElement!.className).toContain("flex-wrap");
    // The page leaves room for a two-row bar on a phone, but only for the one thin row from lg up (1024 to 1279 px show it too).
    const page = button.closest(".pb-56");
    expect(page?.className).toContain("lg:pb-28");
  });

  it("Clear selection is reachable on a phone for a read-only key and for a page printer", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }));
    server([oat(), flour()]);
    await renderApp({ path: "/inbox", session: { ...SIGNED_IN, scope: "read" } });
    await userEvent.click(await screen.findByRole("button", { name: "Clear selection" }));
    expect(screen.queryByRole("button", { name: "Clear selection" })).toBeNull();
    vi.unstubAllGlobals();
  });

  it("Clear selection is reachable on a phone with a page printer", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {} }));
    const PAGE = { ...PRINTER_A, id: "22222222-2222-4222-8222-222222222222", backend: "ipp", name: "Office laser" };
    server([oat(), flour()], { "GET /api/v1/printers": [PAGE], [`GET /api/v1/printers/${PAGE.id}/status`]: status(PAGE.id) });
    await renderApp({ path: "/inbox" });
    const clear = await screen.findByRole("button", { name: "Clear selection" });
    expect(screen.queryByRole("button", { name: /^Print \d+ of/ })).toBeNull();
    await userEvent.click(clear);
    expect(screen.queryByRole("button", { name: "Clear selection" })).toBeNull();
  });

  it("an image line is not selectable and shows its thumbnail", async () => {
    server([oat(), banner()]);
    await renderApp({ path: "/inbox" });
    const row = (await screen.findByText("Shelf banner")).closest("li")!;
    expect(within(row).getByRole("checkbox")).toBeDisabled();
    expect(within(row).getByRole("img", { name: "Thumbnail of the line" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Print 1 of 2 labels" })).toBeVisible();
  });

  it("print sends only the selected ids and versions and clears them from the selection", async () => {
    const { calls } = server([oat(), flour(), spool()]);
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Wheat flour" }));
    await userEvent.click(screen.getByRole("button", { name: "Print 2 of 4 labels" }));
    expect(await screen.findByText(/2 labels sent to Workshop PT-P750W/)).toBeVisible();
    const sent = JSON.parse(printCalls(calls)[0]!.body!);
    expect(sent.items).toEqual([{ id: oat().id, version: 1 }, { id: spool().id, version: 1 }]);
    await waitFor(() => expect(screen.queryByRole("link", { name: "Oat milk" })).toBeNull());
    expect(screen.getByRole("link", { name: "Wheat flour" })).toBeVisible();
    expect(JSON.parse(localStorage.getItem(SELECTION_KEY)!)).toEqual([]);
  });

  it("says in words which lines stayed because they changed meanwhile, and which could not be taken out", async () => {
    server([oat(), flour()], {
      [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: { batch_id: BATCH, printer_id: PRINTER_A.id, queued_at: "x", job_ids: ["a"], data_sources: [], sub_job_size: 50, kept_changed: [flour().id], unsettled: [oat().id] },
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 3 of 3 labels" }));
    expect(await screen.findByText("1 line stayed in the print inbox because it changed while printing.")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("1 printed line could not be taken out of the print inbox. Remove it by hand.");
  });

  it("a claim error shows the other-device message and keeps every line", async () => {
    server([oat()], { [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: respond(409, apiErrorBody("inbox_item_printing", "Another device is printing this line.")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 1 of 1 label" }));
    expect(await screen.findByText("Another device is printing these lines.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Oat milk" })).toBeVisible();
  });

  it("a claim that names the lines marks exactly those with a chip", async () => {
    server([oat(), flour()], {
      [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: respond(409, apiErrorBody("inbox_item_printing", "Another device is printing this line.", { item_ids: [oat().id] })),
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 3 of 3 labels" }));
    await screen.findByText("Another device is printing these lines.");
    const chips = screen.getAllByText("Printing on another device");
    expect(chips).toHaveLength(1);
    expect(chips[0]!.closest("li")).toBe(screen.getByRole("link", { name: "Oat milk" }).closest("li"));
  });

  it("a stale version on print reloads and says so", async () => {
    server([oat()], { [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: respond(409, apiErrorBody("inbox_item_changed", "changed")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 1 of 1 label" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Another device changed the print inbox first. It was reloaded; try again.");
  });

  it("a refused print keeps the lines and says why", async () => {
    server([oat()], { [`POST /api/v1/inbox/print/${PRINTER_A.id}`]: respond(409, apiErrorBody("no_tape_loaded", "No tape is loaded.")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Print 1 of 1 label" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No tape is loaded.");
    expect(screen.getByRole("link", { name: "Oat milk" })).toBeVisible();
  });

  it("a copies edit sends the version and a 409 keeps the typed value", async () => {
    let reads = 0;
    const { calls } = server([oat()], { "GET /api/v1/inbox": () => (reads++, inboxRead([oat()])), "PATCH /api/v1/inbox/items/*": () => respond(409, apiErrorBody("inbox_item_changed", "changed")) });
    await renderApp({ path: "/inbox" });
    const input = await screen.findByRole("spinbutton", { name: "Copies of Oat milk" });
    const before = reads;
    await userEvent.clear(input);
    await userEvent.type(input, "5");
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(JSON.parse(calls.find((c) => c.method === "PATCH")!.body!)).toEqual({ copies: 5, version: 1 });
    await waitFor(() => expect(reads).toBeGreaterThan(before));
    expect(screen.getByRole("spinbutton", { name: "Copies of Oat milk" })).toHaveValue(5);
  });

  it("after a 409 the page takes the new version from the refetch", async () => {
    const line = oat();
    let stale = true;
    const { calls } = server([line], {
      "GET /api/v1/inbox": () => inboxRead([{ ...line, version: stale ? 1 : 3 }]),
      "PATCH /api/v1/inbox/items/*": (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as { version: number };
        if (body.version === 1) {
          stale = false; // a claim by another device bumped the version
          return respond(409, apiErrorBody("inbox_item_changed", "changed"));
        }
        return { ...line, version: 4, copies: 3 };
      },
    });
    await renderApp({ path: "/inbox" });
    const input = await screen.findByRole("spinbutton", { name: "Copies of Oat milk" });
    fireEvent.change(input, { target: { value: "4" } });
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(1));
    await screen.findByRole("alert");
    fireEvent.change(input, { target: { value: "3" } });
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(2));
    expect(JSON.parse(calls.filter((c) => c.method === "PATCH")[1]!.body!)).toEqual({ copies: 3, version: 3 });
  });

  it("the per-line Layout select sends a PATCH with layout and version", async () => {
    const { calls } = server([oat()]);
    await renderApp({ path: "/inbox" });
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Layout of Oat milk" }), "qr_only");
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(JSON.parse(calls.find((c) => c.method === "PATCH")!.body!)).toEqual({ layout: { kind: "content_type", content_type: "qr_only" }, version: 1 });
  });

  it("Remove takes one line out by id and version", async () => {
    const { calls } = server([oat(), flour()]);
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Remove Oat milk" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Oat milk" })).toBeNull());
    const del = calls.find((c) => c.method === "DELETE")!;
    expect(del.path).toBe(`/api/v1/inbox/items/${oat().id}`);
    expect(del.search).toBe("?version=1");
  });

  it("a refused change shows why", async () => {
    server([oat()], { "DELETE /api/v1/inbox/items/*": respond(403, apiErrorBody("forbidden", "no")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Remove Oat milk" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This key may not change the print inbox.");
  });

  it("Empty the print inbox takes out every line the page shows, manual and image lines too", async () => {
    const manual = inboxLine("5", { title: "Shelf note", source_app: "manual", item_ref: null });
    const { calls } = server([oat(), banner(), manual]);
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Empty the print inbox" }));
    await waitFor(() => expect(screen.getByText("The print inbox is empty.")).toBeVisible());
    const body = JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/remove")!.body!);
    expect(body.items.map((i: { id: string }) => i.id).sort()).toEqual([oat().id, banner().id, manual.id].sort());
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/v1/inbox")).toBe(false);
  });

  it("an empty inbox says what to do and shows no print panel", async () => {
    server([]);
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("The print inbox is empty.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Scan an item" })).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Print \d/ })).toBeNull();
  });

  it("a full inbox says so", async () => {
    server([oat()], { "GET /api/v1/inbox": () => inboxRead([oat()], { summary: { lines: 212, labels: 500, waiting: 0, expiring_soon: { count: 0, labels: 0 } } }) });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("The print inbox is full: 500 of 500 labels.")).toBeVisible();
  });

  it("asks for no printer status and no preview while no printer is selected", async () => {
    const { calls } = server([oat()], { "GET /api/v1/printers": [] });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("list", { name: "Print inbox" });
    expect(calls.filter((c) => /\/printers\/\/status/.test(c.path) || c.path === "/api/v1/inbox/preview" || c.path === "/api/v1/inbox/check")).toEqual([]);
  });
});

describe("InboxPage previews and checks", () => {
  it("the preview panel draws one preview per layout through the server route, also for a line with no lookup", async () => {
    const manual = inboxLine("5", { title: "Shelf note", source_app: "manual", item_ref: null, layout: { kind: "content_type", content_type: "text_one_line" } });
    const { calls } = server([oat(), flour(), manual]);
    await renderApp({ path: "/inbox" });
    await waitFor(() => expect(screen.getAllByRole("img", { name: "Label preview" })).toHaveLength(2), APP_WAIT);
    expect(screen.getByRole("region", { name: "Preview of Oat milk" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Preview of Shelf note" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Preview of Wheat flour" })).toBeNull();
    const asked = calls.filter((c) => c.path === "/api/v1/inbox/preview").map((c) => JSON.parse(c.body!));
    expect(asked).toEqual(expect.arrayContaining([{ item_id: oat().id, printer_key: PRINTER_A.id }, { item_id: manual.id, printer_key: PRINTER_A.id }]));
    expect(calls.some((c) => c.path.startsWith("/api/v1/lookup") || c.path === "/api/v1/render/preview")).toBe(false);
  });

  it("two Kept lines of different styles are drawn twice, each captioned from the hub's answer, not as a three-line layout", async () => {
    const kept = (n: string, name: string, style: string, direction = "auto") => inboxLine(n, { title: name, source_app: "kept", item_ref: `K${n}`, layout: { kind: "kept_style", style, orientation: direction } });
    const tower = kept("6", "Box Tower", "tower");
    const plain = kept("7", "Box Plain", "kept", "along");
    const variants: Record<string, object> = {
      [tower.id]: { id: "tower", style: "tower", direction: "across", arrangement: "stacked", short_code_qr: false, width_mm: 29, height_mm: 42 },
      [plain.id]: { id: "kept_compact", style: "kept", direction: "along", arrangement: "side_by_side", short_code_qr: false, width_mm: 46, height_mm: 9.9 },
    };
    server([tower, plain], {
      "POST /api/v1/inbox/preview": (init: RequestInit) => {
        const id = (JSON.parse(String(init.body)) as { item_id: string }).item_id;
        return new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png", "X-Labelyard-Variant": JSON.stringify(variants[id]) } });
      },
    });
    await renderApp({ path: "/inbox" });
    const towerPreview = await screen.findByRole("region", { name: "Preview of Box Tower" }, APP_WAIT);
    const plainPreview = await screen.findByRole("region", { name: "Preview of Box Plain" }, APP_WAIT);
    expect(await within(towerPreview).findByText("Tower, across · 29 × 42 mm, for example Box Tower.", {}, APP_WAIT)).toBeVisible();
    expect(await within(plainPreview).findByText("Kept style, along · 46 × 9.9 mm, for example Box Plain.", {}, APP_WAIT)).toBeVisible();
    expect(screen.queryByText(/three lines|QR code, code and title/)).toBeNull();
  });

  it("two quick changes of a Kept line are saved one after the other, the second against the version the first left", async () => {
    const line = inboxLine("8", { title: "Box Quick", source_app: "kept", item_ref: "K8", layout: { kind: "kept_style", style: "kept", orientation: "auto" } });
    const versions: number[] = [];
    let first = true;
    const { calls } = server([line], {
      "PATCH /api/v1/inbox/items/*": async (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as { layout: Line["layout"]; version: number };
        versions.push(body.version);
        // The first save is slow: a second request sent at once would still name the old version.
        if (first) {
          first = false;
          await new Promise((resolve) => setTimeout(resolve, 300));
        }
        if (body.version !== line.version) return respond(409, apiErrorBody("inbox_item_changed", "changed"));
        Object.assign(line, { layout: body.layout, version: line.version + 1 });
        return line;
      },
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: /^Label layout of Box Quick/ }, APP_WAIT));
    const panel = await screen.findByRole("group", { name: "Label layout for Box Quick" });
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Headline/ }));
    await userEvent.click(within(panel).getByRole("radio", { name: "Along" }));
    await waitFor(() => expect(versions).toHaveLength(2), APP_WAIT);
    await waitFor(() => expect(line.version).toBe(3), APP_WAIT);
    expect(versions).toEqual([1, 2]);
    expect(line.layout).toMatchObject({ style: "headline", orientation: "along" });
    expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(2);
    expect(screen.queryByRole("alert", { name: /changed/i })).toBeNull();
  });

  it("says how many layouts are not shown", async () => {
    const types = ["qr_only", "qr_one_line", "qr_two_lines", "qr_three_lines", "text_one_line", "text_two_lines"];
    server(types.map((t, n) => inboxLine(String(n + 1), { title: `Item ${n + 1}`, layout: { kind: "content_type", content_type: t } })));
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("2 more layouts are not shown.")).toBeVisible();
    expect(screen.getAllByRole("region", { name: /^Preview of / })).toHaveLength(4);
  });

  it("check flags show per line and never show a qr payload", async () => {
    const { calls } = server([oat(), flour()], {
      "POST /api/v1/inbox/check": {
        results: [
          { item_id: oat().id, ok: false, error_code: "qr_payload_too_long", error_detail: { length: 812, max_bytes: 122 }, error_message: "English sentence from the server." },
          { item_id: flour().id, ok: true },
        ],
      },
    });
    await renderApp({ path: "/inbox" });
    const row = (await screen.findByRole("link", { name: "Oat milk" })).closest("li")!;
    expect(await within(row).findByText("The QR code does not fit this tape: 812 of at most 122 bytes.")).toBeVisible();
    expect(row).toHaveAccessibleDescription("The QR code does not fit this tape: 812 of at most 122 bytes.");
    expect(screen.queryByText(/English sentence/)).toBeNull();
    expect(screen.getByText("1 item will not print.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Print 3 of 3 labels" })).toBeEnabled();
    const body = JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/check")!.body!);
    expect(body.printer_key).toBe(PRINTER_A.id);
    expect(body.items).toEqual([{ id: oat().id, version: 1 }, { id: flour().id, version: 1 }]);
    expect(JSON.stringify(body)).not.toMatch(/payload|snapshot/);
  });

  it("a line whose app has no web address says so in words, not the server's English sentence", async () => {
    server([oat()], {
      "POST /api/v1/inbox/check": {
        results: [{ item_id: oat().id, ok: false, error_code: "web_address_required", error_message: "English sentence from the server." }],
      },
    });
    await renderApp({ path: "/inbox" });
    const row = (await screen.findByRole("link", { name: "Oat milk" })).closest("li")!;
    expect(await within(row).findByText("Its QR code needs the public web address of the app. Set it under Settings › Integrations.")).toBeVisible();
    expect(screen.queryByText(/English sentence/)).toBeNull();
  });

  it("the web address flag reads in German too", async () => {
    server([oat()], {
      "POST /api/v1/inbox/check": {
        results: [{ item_id: oat().id, ok: false, error_code: "web_address_required", error_message: "English sentence from the server." }],
      },
    });
    await renderApp({ path: "/inbox", language: "de" });
    const row = (await screen.findByRole("link", { name: "Oat milk" })).closest("li")!;
    expect(await within(row).findByText("Der QR-Code braucht die öffentliche Webadresse der App. Trage sie unter Einstellungen › Integrationen ein.")).toBeVisible();
  });

  it("a failed check shows no flags and says the print still checks", async () => {
    server([oat()], { "POST /api/v1/inbox/check": respond(429, apiErrorBody("rate_limit_exceeded", "Slow down.")) });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("Could not check the items; the print still checks them.")).toBeVisible();
    expect(screen.queryByText(/will not print/)).toBeNull();
  });

  it("no check without a known tape", async () => {
    const { calls } = server([oat()], { [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { tape_loaded: null, tape_width_mm: null }) });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("list", { name: "Print inbox" });
    await waitFor(() => expect(calls.some((c) => c.path === `/api/v1/printers/${PRINTER_A.id}/status`)).toBe(true));
    expect(calls.filter((c) => c.path === "/api/v1/inbox/check")).toEqual([]);
  });
});
