// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { INFO_KEY, SESSION_KEY } from "../../app/session";
import { initI18n } from "../../i18n";
import { INFO, SIGNED_IN } from "../../test-utils";
import { inboxLine, mockApi } from "../test-api";
import { InboxLineView, type InboxLineViewProps } from "./InboxLine";
import type { KeptEditorProps } from "./KeptLayoutSelect";

afterEach(() => vi.unstubAllGlobals());

const STYLES = ["Kept style", "Name first", "Headline", "Kind bar", "Tower", "Classic"];
const GENERIC = ["QR code, code and title", "QR code and code", "QR code, code, title and detail", "QR code only", "Code and title, no QR code", "Code only, no QR code"];

const dirs = (across: string | null, along: string | null, hidden = false) => ({
  across: { available: across === null, reason: across },
  along: { available: along === null, reason: along },
  hidden,
});
const BOTH = dirs(null, null);
const variant = (over: Record<string, unknown> = {}) => ({ id: "kept_compact", style: "kept", direction: "across", arrangement: "side_by_side", short_code_qr: false, width_mm: 58.9, height_mm: 23, ...over });
const answer = (v: object | null, d: object | null) => () => {
  const headers = new Headers({ "Content-Type": "image/png" });
  if (v) headers.set("X-Labelyard-Variant", JSON.stringify(v));
  if (d) headers.set("X-Labelyard-Directions", JSON.stringify(d));
  return new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers });
};

const keptLine = (layout: Record<string, unknown> | null, id = "1") => inboxLine(id, { title: "Drill", source_app: "kept", item_ref: "K7D2QX", layout });
const NOTE_STORED = "This line was parked without the item's Kept details and cannot look them up again, so it prints its generic label. Park it again from Kept to choose a style.";
const NOTE_SNAPSHOT = "This line has no Kept details stored, and the inbox prints from stored data. Refresh the line, or let the inbox look items up again in the inbox settings, to choose a style.";
const NOTE = NOTE_STORED;
const tower = { kind: "kept_style", style: "tower", orientation: "auto" };

interface Options {
  line?: ReturnType<typeof inboxLine>;
  directions?: object | null;
  variant?: object | null;
  /** The answer of the preview route; by default one with the given variant and directions. */
  preview?: () => Response;
  props?: Partial<InboxLineViewProps>;
  editor?: Partial<KeptEditorProps>;
  routes?: Record<string, unknown>;
  /** The key's scope: the rules read (Classic's options) is for admins. */
  scope?: "print" | "admin";
}

async function renderKept(o: Options = {}) {
  await initI18n("en");
  const line = o.line ?? keptLine({ kind: "kept_style", style: "kept", orientation: "auto" });
  const api = mockApi({ "POST /api/v1/inbox/preview": o.preview ?? answer(o.variant === undefined ? variant() : o.variant, o.directions === undefined ? BOTH : o.directions), ...o.routes });
  const onChange = vi.fn(async () => true);
  const editor: KeptEditorProps = { printerKey: "p1", tape: 62, sheetType: null, verdict: undefined, onChange, ...o.editor };
  const props: InboxLineViewProps = {
    line,
    selected: false,
    readOnly: false,
    tabbable: true,
    flag: null,
    layouts: null,
    keptEditor: editor,
    claimed: false,
    onToggle: vi.fn(),
    onFocusRow: vi.fn(),
    onCopies: vi.fn(async () => {}),
    onLayout: vi.fn(),
    onRemove: vi.fn(),
    onError: vi.fn(),
    ...o.props,
  };
  const root = createRootRoute({ component: () => <ul><InboxLineView {...props} /></ul> });
  const item = createRoute({ getParentRoute: () => root, path: "/lookup/$app/$id", component: () => null });
  const router = createRouter({ routeTree: root.addChildren([item]), history: createMemoryHistory({ initialEntries: ["/"] }) });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(INFO_KEY, INFO);
  client.setQueryData(SESSION_KEY, { ...SIGNED_IN, scope: o.scope ?? "print" });
  render(
    <QueryClientProvider client={client}>
      <I18nProvider i18n={i18n}>
        <RouterProvider router={router} />
      </I18nProvider>
    </QueryClientProvider>,
  );
  await act(async () => {
    await router.load();
  });
  return { ...api, props, editor, onChange, line };
}

/** Opens the editor of the line under its chip. */
const openEditor = async () => {
  await userEvent.click(screen.getByRole("button", { name: /^Label layout of Drill:/ }));
  return screen.getByRole("group", { name: "Label layout for Drill" });
};
const directionGroup = (panel: HTMLElement) => within(panel).getByRole("radiogroup", { name: "Direction" });
const radio = (group: HTMLElement, name: string) => within(group).getByRole("radio", { name });

describe("the select of a Kept line (mockup P5b-4)", () => {
  it("lists the six styles and none of the six generic layouts", async () => {
    await renderKept();
    expect(screen.queryByRole("combobox", { name: /Layout of Drill/ })).toBeNull();
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    const options = within(await screen.findByRole("listbox")).getAllByRole("option");
    expect(options.map((o) => within(o).getAllByText(/./)[0]!.textContent)).toEqual(STYLES);
    for (const generic of GENERIC) expect(screen.queryByText(generic)).toBeNull();
  });

  it("another source's line still lists its own layouts", async () => {
    await renderKept({
      line: inboxLine("2", { title: "Oat milk", source_app: "grocy", item_ref: "p:12" }),
      props: { layouts: ["qr_two_lines", "qr_only"], keptEditor: null },
    });
    const select = screen.getByRole("combobox", { name: "Layout of Oat milk" });
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["QR code, code and title", "QR code only"]);
    expect(screen.queryByRole("button", { name: /^Label layout of/ })).toBeNull();
  });

  it("a stored-only Kept line without stored facts shows a note and no style editor", async () => {
    await renderKept({ line: inboxLine("3", { title: "Fresh Thing", source_app: "kept", item_ref: "thing-id", refreshable: false, layout: { kind: "content_type", content_type: "qr_three_lines" }, has_kept_facts: false }) });
    expect(screen.getByText(NOTE)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Label layout of/ })).toBeNull();
    expect(screen.queryByRole("group", { name: /^Label layout for/ })).toBeNull();
  });

  it("a refreshable Kept line without facts (the inbox prints from stored data) names the cause and both ways out", async () => {
    await renderKept({ line: inboxLine("5", { title: "Drill", source_app: "kept", item_ref: "K7D2QX", refreshable: true, layout: { kind: "content_type", content_type: "qr_three_lines" }, has_kept_facts: false }) });
    expect(screen.getByText(NOTE_SNAPSHOT)).toBeVisible();
    expect(screen.queryByText(NOTE_STORED)).toBeNull();
    expect(screen.queryByRole("button", { name: /^Label layout of/ })).toBeNull();
  });

  it("a Kept line parked before styles existed (an rc.2 snapshot without Kept data, refreshable) keeps its editor and prints the chosen style", async () => {
    const rc2 = inboxLine("4", { title: "Drill", source_app: "kept", item_ref: "K7D2QX", refreshable: true, snapshot: { title: "Drill", primary_id: "Cordless drill" }, layout: { kind: "content_type", content_type: "qr_three_lines" }, has_kept_facts: true });
    const { onChange } = await renderKept({ line: rc2 });
    expect(screen.queryByText(NOTE)).toBeNull();
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Headline/ }));
    expect(onChange).toHaveBeenCalledWith({ kind: "kept_style", style: "headline", orientation: "auto" });
  });

  it("a Kept line with facts shows no such note (counter-test)", async () => {
    await renderKept();
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.getByRole("button", { name: /^Label layout of Drill:/ })).toBeVisible();
  });

  it("the chip names the stored style and direction, and a click opens the editor", async () => {
    await renderKept({ line: keptLine({ kind: "kept_style", style: "name_first", orientation: "along" }) });
    const chip = screen.getByRole("button", { name: "Label layout of Drill: Name first · Along" });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("group", { name: "Label layout for Drill" })).toBeNull();
    await userEvent.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("group", { name: "Label layout for Drill" })).toBeVisible();
  });

  it("choosing a style saves {\"kind\": \"kept_style\", …} with the direction the line has", async () => {
    const { onChange } = await renderKept({ line: keptLine({ kind: "kept_style", style: "kept", orientation: "along" }) });
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Headline/ }));
    expect(onChange).toHaveBeenCalledWith({ kind: "kept_style", style: "headline", orientation: "along" });
  });

  it("a layout without a direction shows Automatic and saves the direction written out", async () => {
    const { onChange } = await renderKept({ line: keptLine({ kind: "kept_style", style: "kept" }) });
    const panel = await openEditor();
    expect(radio(directionGroup(panel), "Automatic")).toBeChecked();
    await userEvent.click(radio(directionGroup(panel), "Along"));
    expect(onChange).toHaveBeenCalledWith({ kind: "kept_style", style: "kept", orientation: "along" });
  });

  it("shows the choice at once, and goes back to the stored one when the hub refuses the save", async () => {
    const onChange = vi.fn(async () => false);
    await renderKept({ editor: { onChange } });
    const panel = await openEditor();
    await userEvent.click(radio(directionGroup(panel), "Along"));
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    await waitFor(() => expect(radio(directionGroup(panel), "Automatic")).toBeChecked());
  });

  it("a read key has no editor", async () => {
    await renderKept({ props: { readOnly: true } });
    expect(screen.queryByRole("button", { name: /^Label layout of/ })).toBeNull();
  });
});

describe("the direction control (spec 5.5)", () => {
  it("the Tower fixes Across: Automatic and Along are off, with the hub's reason", async () => {
    await renderKept({ line: keptLine(tower), variant: variant({ id: "tower", style: "tower", arrangement: "stacked" }), directions: dirs(null, "tower_is_stacked") });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Along")).toBeDisabled());
    expect(radio(group, "Across")).toBeChecked();
    expect(radio(group, "Across")).toBeEnabled();
    expect(radio(group, "Automatic")).toBeDisabled();
    expect(within(group).getByText("The Tower always stands across.")).toBeVisible();
  });

  it("Along is never enabled for the Tower, whatever the line stored", async () => {
    const { onChange } = await renderKept({ line: keptLine({ ...tower, orientation: "along" }), variant: variant({ style: "tower" }), directions: dirs(null, "tower_is_stacked") });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Along")).toBeDisabled());
    await userEvent.click(radio(group, "Along"));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("Across on 12 mm tape is off with the hub's reason, Along stays", async () => {
    await renderKept({ directions: dirs("tape_too_narrow_for_across", null) });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Across")).toBeDisabled());
    expect(radio(group, "Along")).toBeEnabled();
    expect(radio(group, "Automatic")).toBeEnabled();
    expect(within(group).getByText("This tape is too narrow for an across label.")).toBeVisible();
  });

  it("on a QL 29 roll Across is off for the Kept style and on for the Tower", async () => {
    await renderKept({ directions: dirs("ql29_across_tower_only", null) });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Across")).toBeDisabled());
    expect(within(group).getByText("QL 29 prints across for the Tower only.")).toBeVisible();
  });

  it("on a QL 29 roll the Tower can run across", async () => {
    await renderKept({ line: keptLine(tower), directions: dirs(null, "tower_is_stacked"), variant: variant({ style: "tower", direction: "across" }) });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Along")).toBeDisabled());
    expect(radio(group, "Across")).toBeEnabled();
  });

  it("on the 62 mm roll Along is off with its reason, and a stored Along stays shown as chosen", async () => {
    const { onChange } = await renderKept({
      line: keptLine({ kind: "kept_style", style: "kept", orientation: "along" }),
      variant: variant({ direction_note: "ql62_across_only" }),
      directions: dirs(null, "ql62_across_only"),
    });
    const panel = await openEditor();
    const group = directionGroup(panel);
    await waitFor(() => expect(radio(group, "Along")).toBeDisabled());
    expect(radio(group, "Along")).toBeChecked();
    expect(radio(group, "Across")).toBeEnabled();
    expect(radio(group, "Automatic")).toBeEnabled();
    expect(within(group).getByText("The 62 mm roll prints Kept labels across only.")).toBeVisible();
    expect(within(panel).getByText("Direction changed")).toBeVisible();
    expect(within(panel).getByText("The 62 mm roll prints Kept labels across only. Printed across.")).toBeVisible();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a turned cell with no variant of the style falls back and says so", async () => {
    await renderKept({
      line: keptLine({ ...tower, orientation: "across" }),
      variant: variant({ id: "kept_cell", style: "kept", direction: "across", fallback_from: "tower", width_mm: 70, height_mm: 36 }),
      directions: BOTH,
    });
    const panel = await openEditor();
    expect(await within(panel).findByText("Style changed")).toBeVisible();
    expect(within(panel).getByText("Tower is not available on this tape. Drawn as Kept style.")).toBeVisible();
  });

  it("the hub's direction note says which direction was printed instead", async () => {
    await renderKept({
      line: keptLine({ kind: "kept_style", style: "kind_bar", orientation: "across" }),
      variant: variant({ id: "kept_tape_12", style: "kept", direction: "along", fallback_from: "kind_bar", direction_note: "tape_too_narrow_for_across" }),
      directions: dirs("tape_too_narrow_for_across", null),
    });
    const panel = await openEditor();
    expect(await within(panel).findByText("Direction changed")).toBeVisible();
    expect(within(panel).getByText("This tape is too narrow for an across label. Printed along.")).toBeVisible();
  });

  it("Classic: a turned cell and a P-touch tape show Across off with the hub's reason", async () => {
    const classic = { kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_three_lines", layout_preset: "compact" } };
    await renderKept({ line: keptLine(classic), directions: dirs("classic_cell_is_not_turned", null) });
    let group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Across")).toBeDisabled());
    expect(within(group).getByText("Classic is not turned in a sheet cell.")).toBeVisible();
    cleanup();
    await renderKept({ line: keptLine(classic), directions: dirs("tape_has_no_across_layout", null) });
    group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Across")).toBeDisabled());
    expect(within(group).getByText("This tape has no across layout.")).toBeVisible();
  });

  it("is hidden when the hub says the medium has no direction (a die-cut roll), and says why", async () => {
    // The roll is refused, so the preview cannot be drawn: the check carries the answer.
    await renderKept({
      preview: () => new Response(JSON.stringify({ error_code: "media_type_mismatch" }), { status: 409 }),
      editor: { verdict: { item_id: "x", ok: false, error_code: "media_type_mismatch", directions: dirs(null, null, true) } },
    });
    const panel = await openEditor();
    expect(await within(panel).findByText("Die-cut rolls are not supported.")).toBeVisible();
    expect(within(panel).queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    expect(within(panel).getByText("Direction does not apply to a die-cut roll: the die fixes width and length.")).toBeVisible();
  });

  it("takes the directions of the check when the preview could not be drawn", async () => {
    await renderKept({
      preview: () => new Response(JSON.stringify({ error_code: "render_failed" }), { status: 422 }),
      editor: { verdict: { item_id: "x", ok: false, error_code: "render_failed", directions: dirs("tape_too_narrow_for_across", null) } },
    });
    const group = directionGroup(await openEditor());
    await waitFor(() => expect(radio(group, "Across")).toBeDisabled());
  });

  it("without any answer every direction is on", async () => {
    await renderKept({ directions: null, variant: null });
    const group = directionGroup(await openEditor());
    for (const name of ["Automatic", "Across", "Along"]) expect(radio(group, name)).toBeEnabled();
  });
});

describe("Classic in the select", () => {
  const classic = (over: Record<string, unknown> = {}) => ({ kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_two_lines", layout_preset: "standard" }, ...over });

  it("shows its content type and preset with the stored values, and the other styles hide them", async () => {
    await renderKept({ line: keptLine(classic()) });
    const panel = await openEditor();
    expect(within(panel).getByRole("button", { name: /Content type/ })).toHaveTextContent("QR code with two lines");
    expect(within(panel).getByRole("button", { name: /Layout preset/ })).toHaveTextContent("Standard");
  });

  it("the other styles show neither select", async () => {
    await renderKept({ line: keptLine({ kind: "kept_style", style: "headline", orientation: "auto" }) });
    const panel = await openEditor();
    expect(within(panel).queryByRole("button", { name: /Content type/ })).toBeNull();
    expect(within(panel).queryByRole("button", { name: /Layout preset/ })).toBeNull();
  });

  it("choosing Classic saves it with its content type and preset", async () => {
    const { onChange } = await renderKept();
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Classic/ }));
    expect(onChange).toHaveBeenCalledWith({ kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_three_lines", layout_preset: "compact" } });
  });

  it("the options of the selects come from the hub's rules read for an admin", async () => {
    await renderKept({
      line: keptLine(classic()),
      scope: "admin",
      routes: { "GET /api/v1/print-rules": { integrations: [{ integration: "kept", classic_content_types: ["qr_only", "qr_two_lines"], classic_presets: ["standard"] }], layout_kinds: [] } },
    });
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Content type/ }));
    expect(within(await screen.findByRole("listbox")).getAllByRole("option").map((o) => o.textContent)).toEqual(["QR code only", "QR code with two lines"]);
  });

  it("any other key starts from the values the hub accepts and asks for no rules", async () => {
    const { calls } = await renderKept({ line: keptLine(classic()) });
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Content type/ }));
    expect(within(await screen.findByRole("listbox")).getAllByRole("option")).toHaveLength(4);
    expect(calls.some((c) => c.path === "/api/v1/print-rules")).toBe(false);
  });

  it("changing the content type saves it with the preset kept", async () => {
    const { onChange } = await renderKept({ line: keptLine(classic()) });
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Content type/ }));
    await userEvent.click(await screen.findByRole("option", { name: "QR code only" }));
    expect(onChange).toHaveBeenCalledWith(classic({ classic: { content_type: "qr_only", layout_preset: "standard" } }));
  });

  it("changing the preset saves it with the content type kept", async () => {
    const { onChange } = await renderKept({ line: keptLine(classic()) });
    const panel = await openEditor();
    await userEvent.click(within(panel).getByRole("button", { name: /Layout preset/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Compact" }));
    expect(onChange).toHaveBeenCalledWith(classic({ classic: { content_type: "qr_two_lines", layout_preset: "compact" } }));
  });
});

describe("a line with a layout from before Kept styles", () => {
  const old = () => keptLine({ kind: "content_type", content_type: "qr_two_lines" });

  it("shows Previous layout as the read-only current entry and keeps it", async () => {
    const { onChange } = await renderKept({ line: old() });
    expect(screen.getByRole("button", { name: "Label layout of Drill: Previous layout (QR code, code and title)" })).toBeVisible();
    const panel = await openEditor();
    expect(within(panel).getByText("This line keeps its old layout.")).toBeVisible();
    expect(within(panel).getByRole("button", { name: /Style/ })).toHaveTextContent("Previous layout: QR code, code and title");
    expect(onChange).not.toHaveBeenCalled();
    // The entry is listed first, read-only: it cannot be chosen again.
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    const options = within(await screen.findByRole("listbox")).getAllByRole("option");
    expect(options).toHaveLength(7);
    expect(options[0]).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(options[0]!);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers no direction until a style is chosen, and choosing one replaces the layout", async () => {
    const { onChange } = await renderKept({ line: old() });
    const panel = await openEditor();
    expect(within(panel).queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    await userEvent.click(within(panel).getByRole("button", { name: /Style/ }));
    await userEvent.click(await screen.findByRole("option", { name: /Name first/ }));
    expect(onChange).toHaveBeenCalledWith({ kind: "kept_style", style: "name_first", orientation: "auto" });
  });

  it("a line with no layout at all says it follows the default of its kind", async () => {
    await renderKept({ line: keptLine(null) });
    expect(screen.getByRole("button", { name: "Label layout of Drill: The default of its kind" })).toBeVisible();
  });
});

describe("the label as the hub draws it", () => {
  it("shows the variant, its arrangement and size", async () => {
    await renderKept({ variant: variant({ style: "name_first", direction: "along", arrangement: "side_by_side", width_mm: 52.9, height_mm: 9.9 }) });
    const panel = await openEditor();
    expect(await within(panel).findByText("Name first, along")).toBeVisible();
    expect(within(panel).getByText(/side by side/)).toBeVisible();
    expect(within(panel).getByText(/52\.9 × 9\.9 mm/)).toBeVisible();
  });

  it("names the stacked arrangement", async () => {
    await renderKept({ variant: variant({ style: "tower", direction: "across", arrangement: "stacked" }) });
    expect(await within(await openEditor()).findByText(/stacked/)).toBeVisible();
  });

  it("asks the preview for this line, the printer and the tape", async () => {
    const { calls, line } = await renderKept();
    await openEditor();
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/inbox/preview")).toBe(true));
    expect(JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/preview")!.body!)).toEqual({ item_id: line.id, printer_key: "p1" });
  });

  it("draws a page printer's cell for its sheet type", async () => {
    const { calls } = await renderKept({ editor: { sheetType: "L4736" } });
    await openEditor();
    await waitFor(() => expect(calls.some((c) => c.path === "/api/v1/inbox/preview")).toBe(true));
    expect(JSON.parse(calls.find((c) => c.path === "/api/v1/inbox/preview")!.body!)).toMatchObject({ sheet_type: "L4736" });
  });

  it("without a printer there is nothing to draw and the editor says so", async () => {
    const { calls } = await renderKept({ editor: { printerKey: null } });
    const panel = await openEditor();
    expect(within(panel).getByText("Choose a printer to see the label.")).toBeVisible();
    expect(calls.filter((c) => c.path === "/api/v1/inbox/preview")).toEqual([]);
  });

  it("the QR code note shows on 9 and 6 mm tape, where the code holds the short code", async () => {
    await renderKept({ variant: variant({ id: "kept_tape_9_short", short_code_qr: true, direction: "along" }) });
    const panel = await openEditor();
    expect(await within(panel).findByText("The QR code holds the short code, not the web address.")).toBeVisible();
    expect(within(panel).getByText(/On 9 mm and 6 mm tape the full address does not fit/)).toBeVisible();
  });

  it("no note where the code is the address", async () => {
    await renderKept();
    const panel = await openEditor();
    await within(panel).findByText(/Drawn as/);
    expect(within(panel).queryByText(/short code, not the web address/)).toBeNull();
    expect(within(panel).queryByText("Style changed")).toBeNull();
  });
});
