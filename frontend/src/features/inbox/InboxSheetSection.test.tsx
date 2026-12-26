// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { APP_WAIT, renderApp, widenAppWaits } from "../../test-utils";
import { apiErrorBody, inboxLine, inboxRead, mockApi, PAGE_PRINTER, pageStatus, PRINTER_A, respond, seedCart, SHEET_TYPE, sheetRead, type Call } from "../test-api";
import { previewFor, reason, routes, sheet, USED_17 } from "../sheets/print/testkit";
import type * as Debounced from "../sheets/print/useDebounced";
import { MAX_SHEET_LINES } from "./InboxSheetSection";
import type * as Section from "./InboxSheetSection";
import { SELECTION_KEY } from "./selection";

// The page renders the section without a limit; the cap test lowers it here so seven rows reach it (the real 500 is asserted as a constant).
const lowered = vi.hoisted(() => ({ maxLines: undefined as number | undefined }));
vi.mock("./InboxSheetSection", async (importOriginal) => {
  const real = await importOriginal<typeof Section>();
  const Wrapped = (props: Section.InboxSheetSectionProps) => <real.InboxSheetSection {...props} maxLines={lowered.maxLines ?? props.maxLines} />;
  return { ...real, InboxSheetSection: Wrapped };
});

// The preview is asked for 400 ms after the last change (the debounce has its own counter-test below); here the wait is 20 ms.
vi.mock("../sheets/print/useDebounced", async (importOriginal) => {
  const real = await importOriginal<typeof Debounced>();
  return { useDebounced: <T,>(value: T, ms: number) => real.useDebounced(value, Math.min(ms, 20)) };
});
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const P = PAGE_PRINTER.id;
const PREVIEW = `/api/v1/inbox/sheet/preview/${P}`;
const PRINT = `/api/v1/inbox/sheet/print/${P}`;
const CODE = "L4736-0001";
type Line = ReturnType<typeof inboxLine>;

const oat = () => inboxLine("1", { title: "Oat milk", source_app: "grocy", item_ref: "p:12" });
const flour = () => inboxLine("2", { title: "Wheat flour", source_app: "grocy", item_ref: "s:5f" });
const petg = () => inboxLine("3", { title: "PETG Orange", source_app: "spoolman", item_ref: "44", copies: 4 });
const router = () => inboxLine("4", { title: "Router", source_app: "snipeit", item_ref: "AT-1" });

beforeEach(() => {
  localStorage.clear();
  seedCart();
});
afterEach(() => {
  vi.unstubAllGlobals();
  lowered.maxLines = undefined;
});

interface Plan {
  cap?: number;
  notPrintable?: string[];
  /** Why the not printable lines are left out (default: the sheet type cannot show them). */
  reason?: string;
  /** The structured values of the refusal (an ambiguous code: its candidates and total). */
  detail?: Record<string, unknown>;
  fallback?: string[];
}

/** The hub's answer for a request: the first `cap` printable copies on the sheet, the rest named as next sheet. */
function planner(lines: Line[], plan: Plan = {}) {
  return (init: RequestInit) => {
    const body = JSON.parse(String(init.body)) as { items: { id: string }[] };
    const picked = body.items.map((i) => lines.find((l) => l.id === i.id)!);
    const printable = picked.filter((l) => !(plan.notPrintable ?? []).includes(l.id)).flatMap((l) => Array.from({ length: l.copies }, (_, k) => ({ l, k })));
    const onSheet = printable.slice(0, plan.cap ?? 9);
    const fresh = onSheet.map((_, i) => 18 + i);
    const next = [...new Set(printable.slice(onSheet.length).map((e) => e.l.id))].map((id) => {
      const line = lines.find((l) => l.id === id)!;
      return { inbox_item_id: id, copies_placed: onSheet.filter((e) => e.l.id === id).length, copies_total: line.copies };
    });
    return previewFor(CODE, fresh, USED_17, {
      placed: onSheet.length,
      remaining: printable.length - onSheet.length,
      item_map: onSheet.map((e, i) => ({ index: i, inbox_item_id: e.l.id, copy: e.k + 1, source_app: e.l.source_app, title: e.l.title })),
      next_sheet: next,
      not_printable: (plan.notPrintable ?? []).map((id) => ({ inbox_item_id: id, reason: plan.reason ?? "content_type_not_supported", ...(plan.detail ? { detail: plan.detail } : {}) })),
      data_sources: picked.map((l) => ({ item_id: l.id, data_source: (plan.fallback ?? []).includes(l.id) ? "snapshot_fallback" : "fresh" })),
    } as never);
  };
}

const accepted = (cells: number[]) => ({
  batch_id: "cccccccc-0000-4000-8000-000000000009",
  pages: [{ job_id: "44444444-4444-4444-8444-444444444444", sheet_code: CODE, cells, id_cell: null, id_not_printed: false, margin_band: null, margin_id: false, feed_mark: false, feed_mark_pending: false, id_pending: false, back_side_pending: false }],
  placed: cells.length,
  remaining: 0,
  data_sources: [],
  next_sheet: [],
  not_printable: [],
  kept_changed: [],
  unsettled: [],
});

async function open(lines: Line[], extra: Record<string, unknown> = {}, plan: Plan = {}, path = `/inbox?sheet=${CODE}`) {
  const api = mockApi(routes({ extra: { "GET /api/v1/inbox": () => inboxRead(lines), [`POST ${PREVIEW}`]: planner(lines, plan), ...extra } }));
  const app = await renderApp({ path });
  await screen.findByRole("heading", { level: 2, name: "Print onto a sheet" });
  return { ...api, ...app };
}
const previews = (calls: Call[]) => calls.filter((c) => c.path === PREVIEW);
const printButton = (name: string | RegExp) => screen.findByRole("button", { name });
const cellRow = (n: number) => document.querySelector<HTMLElement>(`[data-cell-row="${n}"]`)!;
const gridCell = (n: number) => document.querySelector<SVGElement>(`[data-cell="${n}"]`)!;

describe("the sheet section of the print inbox", () => {
  it("never shows a Kept database id as the name of a line without a title", async () => {
    const bare = inboxLine("5", { title: null, snapshot: null, source_app: "kept", item_ref: "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31" });
    await open([bare]);
    await printButton("Print 1 of 1 label onto L4736-0001");
    const cells = await screen.findByRole("list", { name: "Cell to item" });
    expect(cells).toHaveTextContent(/kept · An item/i);
    expect(cells).not.toHaveTextContent("place:");
    expect(cells).not.toHaveTextContent("0199b0a2");
  });

  it("one preview request for three quick changes", async () => {
    const lines = [oat(), flour(), petg(), router()];
    const { calls } = await open(lines);
    await printButton(/^Print \d+ of \d+ labels? onto/);
    const before = previews(calls).length;
    for (const name of ["Oat milk", "Wheat flour", "Router"]) fireEvent.click(screen.getByRole("checkbox", { name: `Select ${name}` }));
    await printButton("Print 4 of 4 labels onto L4736-0001");
    await waitFor(() => expect(previews(calls).length).toBe(before + 1), APP_WAIT);
    // And nothing more follows: the three changes were one request.
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(previews(calls).length).toBe(before + 1);
  });

  it("the preview sends the selected lines with their versions and the chosen sheet and tray", async () => {
    const { calls } = await open([oat(), flour()]);
    await printButton("Print 2 of 2 labels onto L4736-0001");
    // The tray arrives with the printer's status: the request then names it.
    await waitFor(() => expect((JSON.parse(previews(calls).at(-1)!.body!) as { tray: string | null }).tray).toBe("main"), APP_WAIT);
    const body = JSON.parse(previews(calls).at(-1)!.body!) as { items: unknown[]; placements: unknown[]; tray: string };
    expect(body.items).toEqual([expect.objectContaining({ id: oat().id, version: 1 }), expect.objectContaining({ id: flour().id, version: 1 })]);
    expect(body.placements).toEqual([{ sheet: CODE, cells: "first_free" }]);
    expect(body.tray).toBe("main");
  });

  it("cell list and picture agree and highlight both ways", async () => {
    await open([oat(), flour(), petg()]);
    await printButton(/^Print 6 of 6 labels onto/);
    const list = screen.getByRole("list", { name: "Cell to item" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(6);
    expect(cellRow(18)).toHaveTextContent("Cell 18→Grocy · Oat milk");
    expect(cellRow(20)).toHaveTextContent("Cell 20→Spoolman · PETG Orange (1/4)");
    expect(cellRow(23)).toHaveTextContent("PETG Orange (4/4)");
    // Every row has its cell in the picture.
    for (const n of [18, 19, 20, 21, 22, 23]) expect(gridCell(n)).not.toBeNull();
    // Hover is only a visual hint: a dashed ring on the cell, a tint on the row, nothing announced as "current".
    await userEvent.hover(cellRow(19));
    expect(gridCell(19).querySelector("[data-hovered]")).not.toBeNull();
    expect(gridCell(19).querySelector("[data-highlighted]")).toBeNull();
    expect(cellRow(19)).toHaveAttribute("data-active", "true");
    expect(cellRow(19)).not.toHaveAttribute("aria-current");
    expect(gridCell(18).querySelector("[data-hovered]")).toBeNull();
    await userEvent.unhover(cellRow(19));
    expect(document.querySelector("[data-hovered]")).toBeNull();
    // The other way: a cell in the picture that gets focus is the current one, and its row says so.
    fireEvent.focus(gridCell(21));
    expect(cellRow(21)).toHaveAttribute("aria-current", "true");
    expect(gridCell(21).querySelector("[data-highlighted]")).not.toBeNull();
    expect(cellRow(20)).not.toHaveAttribute("aria-current");
    // A tap on a row makes it the current one.
    await userEvent.click(cellRow(22));
    await userEvent.unhover(cellRow(22));
    expect(cellRow(22)).toHaveAttribute("aria-current", "true");
    expect(gridCell(22).querySelector("[data-highlighted]")).not.toBeNull();
    // A change of the selection ends the pin: the cell numbers may mean other lines now.
    await userEvent.click(screen.getByRole("checkbox", { name: "Select Oat milk" }));
    await waitFor(() => expect(document.querySelector("[data-cell-row][aria-current], [data-highlighted]")).toBeNull(), APP_WAIT);
  });

  it("a pinned cell is dropped by Escape or a press outside the list and the picture, not by a press on them", async () => {
    await open([oat(), flour(), petg()]);
    await printButton(/^Print 6 of 6 labels onto/);
    const pinned = () => document.querySelector("[data-cell-row][aria-current]");
    await userEvent.click(cellRow(22));
    expect(cellRow(22)).toHaveAttribute("aria-current", "true");
    // A press on another row pins that one instead of dropping the pin first.
    await userEvent.click(cellRow(19));
    expect(cellRow(19)).toHaveAttribute("aria-current", "true");
    expect(pinned()).toBe(cellRow(19));
    await userEvent.keyboard("{Escape}");
    expect(pinned()).toBeNull();
    expect(document.querySelector("[data-highlighted]")).toBeNull();
    await userEvent.click(cellRow(22));
    expect(pinned()).toBe(cellRow(22));
    await userEvent.click(screen.getByRole("heading", { name: "Cell → item" }));
    expect(pinned()).toBeNull();
    // A tap on a cell of the picture pins it and the press itself does not drop it.
    fireEvent.pointerDown(gridCell(21));
    fireEvent.focus(gridCell(21));
    expect(cellRow(21)).toHaveAttribute("aria-current", "true");
  });

  it("next sheet shows n of m copies and the lines stay selected", async () => {
    await open([oat(), petg(), flour()], {}, { cap: 3 });
    await printButton("Print 3 of 6 labels onto L4736-0001");
    const next = screen.getByRole("region", { name: "Next sheet" });
    expect(within(next).getByText("Spoolman · PETG Orange")).toBeVisible();
    expect(within(next).getByText("2 of 4 copies")).toBeVisible();
    expect(within(next).getByText("Grocy · Wheat flour")).toBeVisible();
    expect(within(next).getByText("1 label")).toBeVisible();
    for (const name of ["Oat milk", "PETG Orange", "Wheat flour"]) expect(screen.getByRole("checkbox", { name: `Select ${name}` })).toBeChecked();
    expect(screen.getByText(/6 labels are selected\. 3 fit on this sheet\./)).toBeVisible();
  });

  it("not printable lists the reason", async () => {
    const lines = [oat(), router()];
    await open(lines, {}, { notPrintable: [router().id] });
    await printButton("Print 1 of 2 labels onto L4736-0001");
    const box = screen.getByRole("region", { name: "Not printable here" });
    expect(within(box).getByText("Snipe-IT · Router")).toBeVisible();
    expect(within(box).getByText(/The layout “QR code, code and title” is not available on sheet type/)).toBeVisible();
    expect(screen.getByText(/1 cannot print on this sheet type\./)).toBeVisible();
  });

  it.each([
    ["app-lookup-ambiguous", /Several entries in the app have this code\. Rename one of them there\./],
    ["app-lookup-too-broad", /The code is too short for the app to tell its entries apart\./],
  ])("a refused reference (%s) says what to fix, not that the app did not answer", async (reason, words) => {
    const lines = [oat(), router()];
    await open(lines, {}, { notPrintable: [router().id], reason });
    await printButton("Print 1 of 2 labels onto L4736-0001");
    const box = screen.getByRole("region", { name: "Not printable here" });
    expect(within(box).getByText(words)).toBeVisible();
    expect(within(box).queryByText(/did not answer/)).toBeNull();
  });

  it("an ambiguous reference lists the clashing entries like the lookup page, long names wrapped", async () => {
    const lines = [oat(), router()];
    const long = `SH-1 - ${"very-long-title-".repeat(20)}`;
    const detail = { candidates: [{ id: 4, name: "SH-1" }, { id: 9, name: long }], total: 12 };
    await open(lines, {}, { notPrintable: [router().id], reason: "app-lookup-ambiguous", detail });
    await printButton("Print 1 of 2 labels onto L4736-0001");
    const box = screen.getByRole("region", { name: "Not printable here" });
    expect(within(box).getByText("SH-1")).toBeVisible();
    expect(within(box).getByText(long)).toHaveClass("break-words");
    expect(within(box).getByText(/#9/)).toBeVisible();
    expect(within(box).getByText(/and 10 more/)).toBeVisible();
  });

  it("the print button counts placed labels only", async () => {
    await open([oat(), petg()], {}, { cap: 3 });
    const button = await printButton("Print 3 of 5 labels onto L4736-0001");
    await waitFor(() => expect(button).toBeEnabled(), APP_WAIT);
  });

  it("marks the lines that print from their snapshot because the source did not answer", async () => {
    await open([oat(), router()], {}, { fallback: [router().id] });
    await printButton("Print 2 of 2 labels onto L4736-0001");
    expect(cellRow(19)).toHaveTextContent("snapshot");
    expect(cellRow(18)).not.toHaveTextContent("snapshot");
    expect(screen.getByText(/The source did not answer\. 1 label prints from its stored data/)).toBeVisible();
  });

  it("the snapshot note counts labels, not lines", async () => {
    const triple = inboxLine("4", { title: "Router", source_app: "snipeit", item_ref: "AT-1", copies: 3 });
    await open([oat(), triple], {}, { fallback: [triple.id] });
    await printButton("Print 4 of 4 labels onto L4736-0001");
    expect(screen.getByText(/The source did not answer\. 3 labels print from their stored data/)).toBeVisible();
  });

  it("keeps the button name whole and gives a phone a shorter visible text", async () => {
    await open([oat(), petg()], {}, { cap: 3 });
    const button = await printButton("Print 3 of 5 labels onto L4736-0001");
    expect(button).toHaveAttribute("aria-label", "Print 3 of 5 labels onto L4736-0001");
    expect(within(button).getByText("Print 3 of 5 labels onto L4736-0001")).toHaveClass("max-sm:hidden");
    expect(within(button).getByText("Print 3 of 5 labels")).toHaveClass("sm:hidden");
  });

  it("places only the first maxLines lines and says so", async () => {
    lowered.maxLines = 5;
    const many = Array.from({ length: 7 }, (_, i) => inboxLine(String(i + 1), { title: `Item ${i + 1}`, item_ref: `p:${i + 1}` }));
    const { calls } = await open(many, {}, { cap: 9 });
    await screen.findByText(/Only the first 5 of the 7 selected lines are placed/);
    await waitFor(() => expect(previews(calls).length).toBeGreaterThan(0), APP_WAIT);
    expect((JSON.parse(previews(calls).at(-1)!.body!) as { items: unknown[] }).items).toHaveLength(5);
    // The count in the button is the placed labels of the 5 lines, not of all 7.
    expect(await printButton("Print 5 of 5 labels onto L4736-0001")).toBeVisible();
  });

  it("a stopped printer with nothing placeable shows a disabled Add to print queue", async () => {
    // The label says "queue" while no count can be named (nothing fits); with a count it reads "Print N of M labels".
    const status = pageStatus(P, { printer_state: "stopped", state_reasons: [reason("toner-empty", "error", true)] });
    await open([oat()], { [`GET /api/v1/printers/${P}/status`]: status }, { cap: 0 });
    const queue = await printButton("Add to print queue");
    expect(queue).toBeDisabled();
  });

  it("the limit of lines in one request is the server's 500", () => {
    expect(MAX_SHEET_LINES).toBe(500);
  });

  it("sends the plan the preview promised and says what was queued", async () => {
    const { calls } = await open([oat(), flour()], { [`POST ${PRINT}`]: accepted([18, 19]) });
    await userEvent.click(await printButton("Print 2 of 2 labels onto L4736-0001"));
    expect(await screen.findByText("Sent to the print queue", undefined, APP_WAIT)).toBeVisible();
    const sent = JSON.parse(calls.find((c) => c.path === PRINT)!.body!) as { expected_cells: unknown[]; items: unknown[] };
    expect(sent.expected_cells).toEqual([{ sheet: CODE, cells: [18, 19], id_cell: null }]);
    expect(sent.items).toHaveLength(2);
  });

  it("plan_changed shows the new plan and asks again", async () => {
    let answer = 0;
    const { calls } = await open([oat(), flour()], {
      [`POST ${PRINT}`]: () => (answer++ === 0 ? respond(409, apiErrorBody("plan_changed", "The plan changed.", { plan: [{ sheet: CODE, cells: [19, 20], id_cell: null }] })) : accepted([19, 20])),
    });
    await userEvent.click(await printButton("Print 2 of 2 labels onto L4736-0001"));
    expect(await screen.findByText(/Another computer changed L4736-0001 while you were looking\./, undefined, APP_WAIT)).toBeVisible();
    const again = await printButton("Print with the new plan");
    await waitFor(() => expect(again).toBeEnabled(), APP_WAIT);
    await userEvent.click(again);
    expect(await screen.findByText("Sent to the print queue", undefined, APP_WAIT)).toBeVisible();
    expect(calls.filter((c) => c.path === PRINT)).toHaveLength(2);
  });

  it("a line another device is printing is named in words and nothing is sent twice", async () => {
    const { calls } = await open([oat()], { [`POST ${PRINT}`]: () => respond(409, apiErrorBody("inbox_item_printing", "Printing.", { item_ids: [oat().id] })) });
    await userEvent.click(await printButton("Print 1 of 1 label onto L4736-0001"));
    expect(await screen.findByText(/Another device is printing some of these lines right now/, undefined, APP_WAIT)).toBeVisible();
    expect(calls.filter((c) => c.path === PRINT)).toHaveLength(1);
  });

  it("says in words that nothing can be printed on this sheet type", async () => {
    await open([oat()], { [`POST ${PREVIEW}`]: () => respond(422, apiErrorBody("nothing_printable", "None.")) });
    expect(await screen.findByText(/None of the selected labels can be printed onto this sheet type/, undefined, APP_WAIT)).toBeVisible();
  });

  it("says which lines stayed and which could not be taken out after a print", async () => {
    await open([oat(), flour()], { [`POST ${PRINT}`]: { ...accepted([18]), kept_changed: [flour().id], unsettled: [oat().id] } });
    await userEvent.click(await printButton("Print 2 of 2 labels onto L4736-0001"));
    expect(await screen.findByText("1 line stayed in the print inbox because it changed while printing.", undefined, APP_WAIT)).toBeVisible();
    expect(screen.getByText("1 printed line could not be taken out of the print inbox. Remove it by hand.")).toBeVisible();
  });

  it("pages queued before a stop are named with their job links", async () => {
    await open([oat(), flour()], { [`POST ${PRINT}`]: () => respond(502, apiErrorBody("print_interrupted", "Stopped.", { job_ids: ["aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"], batch_id: "b" })) });
    await userEvent.click(await printButton("Print 2 of 2 labels onto L4736-0001"));
    expect(await screen.findByText(/Some pages were queued and will print\. Their lines were taken out of the print inbox/, undefined, APP_WAIT)).toBeVisible();
    expect(screen.getByRole("link", { name: "View job for page 1" })).toHaveAttribute("href", "/jobs/aaaaaaaa-0000-4000-8000-000000000001");
    expect(screen.getByRole("link", { name: "View job for page 2" })).toBeVisible();
    expect(screen.queryByText("Sent to the print queue")).toBeNull();
  });

  it("cells another computer took are named, and the next press is the second confirmation", async () => {
    let answer = 0;
    const { calls } = await open([oat()], { [`POST ${PRINT}`]: () => (answer++ === 0 ? respond(409, apiErrorBody("cells_taken", "Taken.", { cells: [18] })) : accepted([19])) });
    await userEvent.click(await printButton("Print 1 of 1 label onto L4736-0001"));
    expect(await screen.findByText(/Another computer used cells on L4736-0001 while you were looking\./, undefined, APP_WAIT)).toBeVisible();
    const again = await printButton("Print with the new plan");
    await waitFor(() => expect(again).toBeEnabled(), APP_WAIT);
    await userEvent.click(again);
    expect(await screen.findByText("Sent to the print queue", undefined, APP_WAIT)).toBeVisible();
    expect(calls.filter((c) => c.path === PRINT)).toHaveLength(2);
  });

  it("a network error on the print is words, and the lines stay selected", async () => {
    await open([oat()], {
      [`POST ${PRINT}`]: () => {
        throw new TypeError("network");
      },
    });
    await userEvent.click(await printButton("Print 1 of 1 label onto L4736-0001"));
    expect(await screen.findByText("The server cannot be reached.", undefined, APP_WAIT)).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "Select Oat milk" })).toBeChecked();
  });

  it("after a print that empties the inbox the page keeps the section and its result", async () => {
    let lines = [oat(), flour()];
    await open(lines, {
      "GET /api/v1/inbox": () => inboxRead(lines),
      [`POST ${PRINT}`]: () => {
        lines = [];
        return accepted([18, 19]);
      },
    });
    await userEvent.click(await printButton("Print 2 of 2 labels onto L4736-0001"));
    expect(await screen.findByText("Sent to the print queue", undefined, APP_WAIT)).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("checkbox", { name: "Select Oat milk" })).toBeNull(), APP_WAIT);
    // The inbox is empty now, yet the result is still there to read.
    expect(screen.getByRole("heading", { level: 2, name: "Print onto a sheet" })).toBeVisible();
    expect(screen.getByText("Sent to the print queue")).toBeVisible();
    expect(screen.queryByText("The print inbox is empty.")).toBeNull();
  });

  it("a read-only key sees the preview and cannot print", async () => {
    mockApi(routes({ extra: { "GET /api/v1/inbox": () => inboxRead([oat()]), [`POST ${PREVIEW}`]: planner([oat()]) } }));
    await renderApp({ path: `/inbox?sheet=${CODE}`, session: { signed_in: true, scope: "read", source: "api-key", user: null, bootstrap: false, csrf_token: "x" } });
    const button = await printButton("Print 1 of 1 label onto L4736-0001");
    expect(button).toBeDisabled();
    expect(screen.getByText("Printing needs a print or admin key.")).toBeVisible();
  });

  it("upstream text in the cell list is text", async () => {
    const hostile = `<img src=x onerror=alert(1)>${"y".repeat(300)}`;
    await open([inboxLine("9", { title: hostile, source_app: "grocy", item_ref: "p:9" })]);
    await printButton(/^Print 1 of 1 label onto/);
    expect(cellRow(18).querySelector("img")).toBeNull();
    expect(cellRow(18)).toHaveTextContent(hostile);
    expect(document.querySelectorAll("[onerror]")).toHaveLength(0);
  });

  it("only the selected lines are placed, whatever else the inbox holds", async () => {
    localStorage.setItem(SELECTION_KEY, JSON.stringify([flour().id]));
    const { calls } = await open([oat(), flour()]);
    await printButton("Print 1 of 1 label onto L4736-0001");
    expect((JSON.parse(previews(calls).at(-1)!.body!) as { items: unknown[] }).items).toHaveLength(1);
    expect(screen.getByText("1 selected")).toBeVisible();
  });
});

describe("the printer and sheet of /inbox?sheet=<code>", () => {
  const OTHER_PAGE = { ...PAGE_PRINTER, id: "55555555-5555-4555-8555-555555555555", name: "Hall laser", slug: "hall-laser" };
  const hint = async (printers: unknown[], lines: Line[], extra: Record<string, unknown> = {}) => {
    mockApi(routes({ printers, extra: { "GET /api/v1/inbox": () => inboxRead(lines), [`POST ${PREVIEW}`]: planner(lines), [`GET /api/v1/printers/${OTHER_PAGE.id}/status`]: routes()[`GET /api/v1/printers/${P}/status`], ...extra } }));
    await renderApp({ path: `/inbox?sheet=${CODE}` });
    await screen.findByRole("heading", { level: 2, name: "Print onto a sheet" });
  };
  /** The printer the picker shows. */
  const chosen = async () => {
    const select = (await screen.findByLabelText("Printer")) as HTMLSelectElement;
    return select.selectedOptions[0]?.textContent ?? "";
  };

  it("the link names the sheet, and with one page printer that printer is the one", async () => {
    await hint([PAGE_PRINTER, PRINTER_A], [oat()]);
    expect(await screen.findByText(/Print 1 of 1 label onto L4736-0001/, undefined, APP_WAIT)).toBeVisible();
    expect(await chosen()).toContain("Office laser");
  });

  it("the page printer that last printed onto the sheet wins over the intended printer", async () => {
    const job = { id: "dddddddd-0000-4000-8000-000000000001", printer_id: OTHER_PAGE.id, state: "completed" };
    const sheet = routes()[`GET /api/v1/sheets/${CODE}`] as { cells: unknown[] };
    await hint([PAGE_PRINTER, OTHER_PAGE], [inboxLine("1", { title: "Oat milk", intended_printer_id: P })], {
      [`GET /api/v1/sheets/${CODE}`]: { ...sheet, cells: [{ cell: 1, state: "used", source: "grocy", job_id: job.id, printed_at: "2026-12-11T16:00:00Z", updated_at: null, purpose: null, ref: null, is_id_cell: false, marked_by_hand: false }] },
      [`GET /api/v1/jobs/${job.id}`]: job,
    });
    await waitFor(async () => expect(await chosen()).toContain("Hall laser"), APP_WAIT);
  });

  it("falls back to the intended printer, then to the only page printer", async () => {
    await hint([PAGE_PRINTER, OTHER_PAGE], [inboxLine("1", { title: "Oat milk", intended_printer_id: OTHER_PAGE.id })]);
    await waitFor(async () => expect(await chosen()).toContain("Hall laser"), APP_WAIT);
  });

  it("a discarded or unknown sheet keeps today's notes", async () => {
    mockApi(routes({ extra: { "GET /api/v1/inbox": () => inboxRead([oat()]), [`POST ${PREVIEW}`]: planner([oat()]), "GET /api/v1/sheets/L4736-9999": () => respond(404, apiErrorBody("sheet_not_found", "No sheet.")) } }));
    await renderApp({ path: "/inbox?sheet=L4736-9999" });
    expect(await screen.findByText("The hub does not know a sheet L4736-9999.", undefined, APP_WAIT)).toBeVisible();
  });
});

describe("the print inbox never offers an ASN sheet", () => {
  // The tightest fit for one label is the ASN sheet (18 free against 31): without the rule it would be picked.
  const ASN = sheet("L4736-0009", 30, { asn: true });
  const hub = async (path: string) => {
    const lines = [oat()];
    const asnRead = sheetRead("L4736-0009", { used: USED_17 }, { asn: true, used: 30, free: 18 });
    const api = mockApi(routes({ sheets: [ASN, sheet(CODE, 17)], extra: { "GET /api/v1/inbox": () => inboxRead(lines), [`POST ${PREVIEW}`]: planner(lines), "GET /api/v1/sheets/L4736-0009": asnRead } }));
    await renderApp({ path });
    await screen.findByRole("heading", { level: 2, name: "Print onto a sheet" });
    return api;
  };
  const placements = (calls: Call[]) => (JSON.parse(previews(calls).at(-1)!.body!) as { placements: unknown[] }).placements;

  it("the sheet it picks by itself is an ordinary one", async () => {
    const { calls } = await hub("/inbox");
    await waitFor(() => expect(placements(calls)).toEqual([{ sheet: CODE, cells: "first_free" }]), APP_WAIT);
  });

  it("a sheet named in the link is not taken, and the page says why", async () => {
    const { calls } = await hub("/inbox?sheet=L4736-0009");
    expect(await screen.findByText("L4736-0009 is reserved for ASN labels and takes no other label.", undefined, APP_WAIT)).toBeVisible();
    await waitFor(() => expect(previews(calls).length).toBeGreaterThan(0), APP_WAIT);
    expect(previews(calls).every((c) => (JSON.parse(c.body!) as { placements: Array<{ sheet?: string }> }).placements.every((p) => p.sheet !== "L4736-0009"))).toBe(true);
  });
});

describe("a picked target belongs to the type it was picked for", () => {
  const OLD = { ...SHEET_TYPE, key: "OLDTYPE", product_codes: ["OLD-1"], vendor: "Old", archived_at: "2026-11-01T00:00:00Z" };
  const oldSheet = (code: string, used: number) => sheet(code, used, { type_key: "OLDTYPE", type_label: "Old OLD-1" });
  const oldRead = (code: string, used: number) =>
    sheetRead(code, { used: Array.from({ length: used }, (_, i) => i + 1) }, { type_key: "OLDTYPE", type_label: "Old OLD-1", used, free: 48 - used });

  function fakeStream() {
    const sources: Array<{ emit: (type: string, printerId: string | null, data: unknown) => void }> = [];
    class FakeEventSource {
      private listeners = new Map<string, Array<(e: MessageEvent) => void>>();
      onopen: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor() {
        sources.push(this);
      }
      addEventListener(type: string, fn: (e: MessageEvent) => void) {
        this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
      }
      close() {}
      emit(type: string, printerId: string | null, data: unknown) {
        const payload = JSON.stringify({ channel: "hub", printer_id: printerId, type, ts: "2026-01-01T00:00:00Z", data });
        for (const fn of this.listeners.get(type) ?? []) fn(new MessageEvent(type, { data: payload }));
      }
    }
    vi.stubGlobal("EventSource", FakeEventSource);
    return { stream: () => sources.at(-1)!, ready: () => waitFor(() => expect(sources.length).toBeGreaterThan(0)) };
  }
  const fullEvent = (code: string) => ({ code, free: 0, total: 48, changed: [48], state: "active" });
  const lastPlacements = (calls: Call[]) => (JSON.parse(previews(calls).at(-1)!.body!) as { placements: unknown[] }).placements;

  it("a sheet picked next to the linked sheet does not follow the type when an event fills the type", async () => {
    const { stream, ready } = fakeStream();
    let taken = false;
    const { calls } = await open([oat()], {
      "GET /api/v1/sheet-types": [SHEET_TYPE, OLD],
      "GET /api/v1/sheets": () => [oldSheet("OLDX-0001", taken ? 48 : 47), oldSheet("OLDX-0002", taken ? 48 : 47), sheet("L4736-0001", 17)],
      "GET /api/v1/sheets/OLDX-0001": () => oldRead("OLDX-0001", taken ? 48 : 47),
      "GET /api/v1/sheets/OLDX-0002": () => oldRead("OLDX-0002", taken ? 48 : 47),
    }, {}, "/inbox?sheet=OLDX-0001");
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Sheet" })).toHaveValue("OLDX-0001"));
    await userEvent.click(await screen.findByRole("combobox", { name: "Sheet" }));
    await userEvent.click(await screen.findByRole("option", { name: /OLDX-0002/ }));
    await waitFor(() => expect(lastPlacements(calls)).toEqual([{ sheet: "OLDX-0002", cells: "first_free" }]));
    await ready();
    taken = true;
    await act(async () => {
      stream().emit("sheet.updated", null, fullEvent("OLDX-0001"));
      stream().emit("sheet.updated", null, fullEvent("OLDX-0002"));
    });
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Sheet" })).toHaveValue("L4736-0001"), { timeout: 3000 });
    await waitFor(() => expect(lastPlacements(calls)).toEqual([{ sheet: "L4736-0001", cells: "first_free" }]), { timeout: 3000 });
  }, 20_000);

  it("the link preselects that sheet and its type", async () => {
    const { calls } = await open([oat()], { "GET /api/v1/sheets": [sheet("L4736-0001", 17), sheet("L4736-0002", 3)], "GET /api/v1/sheets/L4736-0002": sheetRead("L4736-0002", { used: [1, 2, 3] }, { used: 3, free: 45 }) }, {}, "/inbox?sheet=L4736-0002");
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Sheet" })).toHaveValue("L4736-0002"));
    await waitFor(() => expect(lastPlacements(calls)).toEqual([{ sheet: "L4736-0002", cells: "first_free" }]));
  });
});
