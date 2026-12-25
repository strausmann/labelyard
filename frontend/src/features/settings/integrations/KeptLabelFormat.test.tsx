// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, PRINTER_B, apiErrorBody, mockApi, pngResponse, respond, settingView, settingsList, status, type Call } from "../../test-api";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const KINDS = ["container", "place", "thing"] as const;
const STYLES = ["kept", "name_first", "headline", "kind_bar", "tower", "classic"];
const CARDS = ["Kept style", "Name first", "Headline", "Kind bar", "Tower", "Classic"];
const kept = (stored: Partial<Record<(typeof KINDS)[number], string>> = { thing: "classic", container: "kept", place: "classic" }) => [
  ...settingsList(),
  ...KINDS.flatMap((kind) => [
    settingView(`integrations.kept.label.${kind}.style`, "enum", { value: stored[kind], choices: STYLES }),
    settingView(`integrations.kept.label.${kind}.orientation`, "enum", { value: "auto", choices: ["auto", "across", "along"] }),
    settingView(`integrations.kept.label.${kind}.classic_content_type`, "enum", { value: "qr_three_lines", choices: ["qr_only", "qr_one_line", "qr_two_lines", "qr_three_lines"] }),
    settingView(`integrations.kept.label.${kind}.classic_layout_preset`, "enum", { value: "compact", choices: ["compact", "small_qr", "standard"] }),
    settingView(`integrations.kept.label.${kind}.copies`, "int", { value: kind === "container" ? 2 : 1 }),
  ]),
];
/** The preview answer of the hub: the picture and, for a Kept label, the variant and the directions of the tape. */
const VARIANT = { id: "tower", style: "tower", direction: "across", arrangement: "stacked", short_code_qr: false, width_mm: 48.5, height_mm: 62 };
const DIRECTIONS = { across: { available: true, reason: null }, along: { available: false, reason: "tower_is_stacked" }, hidden: false };
const answer = (variant: object | null = VARIANT, directions: object | null = DIRECTIONS) => () => {
  const headers = new Headers({ "Content-Type": "image/png" });
  if (variant !== undefined && directions) headers.set("X-Labelyard-Variant", JSON.stringify(variant));
  if (directions) headers.set("X-Labelyard-Directions", JSON.stringify(directions));
  return new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers });
};
const CONFIGURED = [{ name: "kept" as const, configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: true }];
const key = (kind: string, field: string) => `integrations.kept.label.${kind}.${field}`;

async function open(over: Record<string, unknown> = {}, language: "en" | "de" = "en", stored?: Parameters<typeof kept>[0]) {
  const api = mockApi({
    "GET /api/v1/settings": kept(stored),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "GET /api/v1/printers": [PRINTER_B],
    [`GET /api/v1/printers/${PRINTER_B.id}/status`]: status(PRINTER_B.id, { tape_loaded: "62mm continuous", tape_width_mm: 62 }),
    "PUT /api/v1/settings": () => kept(),
    "POST /api/v1/render/preview": () => pngResponse(),
    ...over,
  });
  await renderApp({ path: "/settings/integrations/kept/labels", info: { integrations: CONFIGURED }, language });
  const card = await screen.findByRole("group", { name: language === "de" ? "Etikettenformat" : "Label format" });
  return { ...api, card };
}
const puts = (calls: Call[]) => calls.filter((c) => c.method === "PUT" && c.path === "/api/v1/settings").map((c) => JSON.parse(c.body!) as { values: Record<string, unknown> });
const previews = (calls: Call[]) => calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as Record<string, any>); // eslint-disable-line @typescript-eslint/no-explicit-any
const pickKind = (card: HTMLElement, name: string) => userEvent.click(within(card).getByRole("radio", { name }));
const cards = (card: HTMLElement) => within(within(card).getByRole("radiogroup", { name: "Style" })).getAllByRole("radio");

describe("the Kept Label format tab (P5b-2)", () => {
  it("is the tab between Connection and Label webhook", async () => {
    await open();
    expect(within(screen.getByRole("navigation", { name: "Integration tabs" })).getAllByRole("link").map((l) => l.textContent)).toEqual(["Connection", "Label format", "Label webhook"]);
  });

  it("shows the six styles in the fixed order for each kind, the box first selected, with what is saved named", async () => {
    const { card } = await open();
    expect(within(card).getAllByRole("radio", { name: /^(Thing|Container|Place)$/ }).map((r) => r.closest("label")?.textContent)).toEqual(["Thing", "Container", "Place"]);
    expect(within(card).getByRole("radio", { name: "Container" })).toBeChecked();
    expect(cards(card).map((r) => r.getAttribute("aria-label"))).toEqual(CARDS);
    expect(within(card).getByRole("radio", { name: "Kept style" })).toBeChecked();
    expect(within(card).getByText("Saved: Thing: Classic · Container: Kept style · Place: Classic")).toBeVisible();
    await pickKind(card, "Thing");
    expect(cards(card).map((r) => r.getAttribute("aria-label"))).toEqual(CARDS);
    expect(within(card).getByRole("radio", { name: "Classic" })).toBeChecked();
  });

  it("choosing a style saves the style of that kind", async () => {
    const { card, calls } = await open();
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts(calls)).toEqual([{ values: { [key("container", "style")]: "tower" } }]));
  });

  it("Classic shows its content type and layout preset and saves them; the other styles hide them", async () => {
    const { card, calls } = await open();
    expect(within(card).queryByRole("button", { name: /Content type$/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Layout preset$/ })).toBeNull();
    await userEvent.click(within(card).getByRole("radio", { name: "Classic" }));
    const settings = within(card).getByRole("group", { name: "Classic settings" });
    await userEvent.click(within(settings).getByRole("button", { name: /Content type$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "QR code with two lines" }));
    await userEvent.click(within(settings).getByRole("button", { name: /Layout preset$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Small QR code" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(puts(calls)).toEqual([{ values: { [key("container", "style")]: "classic", [key("container", "classic_content_type")]: "qr_two_lines", [key("container", "classic_layout_preset")]: "small_qr" } }]),
    );
    await userEvent.click(within(card).getByRole("radio", { name: "Headline" }));
    expect(within(card).queryByRole("group", { name: "Classic settings" })).toBeNull();
  });

  it("the old fields are gone: no select for the style, for the content type outside Classic or for the preset", async () => {
    const { card } = await open();
    expect(within(card).queryByRole("button", { name: /Style$/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Classic: (content|layout)/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Direction$/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Content type$/ })).toBeNull();
  });

  it("the direction is Automatic, Across or Along and saves the orientation", async () => {
    const { card, calls } = await open();
    const direction = within(card).getByRole("radiogroup", { name: "Direction" });
    expect(within(direction).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Automaticthe medium decides", "AcrossQR code on top", "AlongQR code on the left"]);
    expect(within(direction).getByRole("radio", { name: "Automatic" })).toBeChecked();
    await userEvent.click(within(direction).getByRole("radio", { name: "Along" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts(calls)).toEqual([{ values: { [key("container", "orientation")]: "along" } }]));
  });

  it("the copies count saves and stays between 1 and 10", async () => {
    const { card, calls } = await open();
    await userEvent.click(within(card).getByRole("button", { name: "More copies" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts(calls)).toEqual([{ values: { [key("container", "copies")]: 3 } }]));
  });

  it("the preview comes from the preview route, drawn from the chosen style and direction, for the printer's tape", async () => {
    const { card, calls } = await open();
    await waitFor(() => expect(previews(calls).length).toBeGreaterThan(0));
    const first = previews(calls).at(-1)!;
    expect(first).toMatchObject({ content_type: "kept_label", tape_mm: 62 });
    expect(first.data.kept).toMatchObject({ kind: "container", style: "kept" });
    expect(first.data.kept.classic ?? null).toBeNull();
    expect(first.orientation).toBeUndefined();
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("radio", { name: "Across" }));
    await waitFor(() => expect(previews(calls).at(-1)!.data.kept).toMatchObject({ style: "tower", orientation: "across" }));
    expect(previews(calls).at(-1)!.orientation).toBe("across");
    expect(await within(card).findByRole("img", { name: "Label preview" })).toBeVisible();
    expect(within(card).getByText("Tower, across")).toBeVisible();
  });

  it("Classic's preview carries its content type and preset", async () => {
    const { card, calls } = await open();
    await userEvent.click(within(card).getByRole("radio", { name: "Classic" }));
    await waitFor(() => expect(previews(calls).at(-1)!.data.kept).toMatchObject({ style: "classic", classic: { content_type: "qr_three_lines", layout_preset: "compact" } }));
  });

  it("with no tape printer the preview is drawn for a reference roll, and the select says so", async () => {
    const { card, calls } = await open({ "GET /api/v1/printers": [] });
    await waitFor(() => expect(previews(calls).at(-1)?.tape_mm).toBe(62));
    expect(within(card).getByRole("button", { name: /Preview for$/ })).toHaveTextContent("Reference roll · 62 mm");
  });

  it("a failed save shows the error, keeps what is saved as it was and keeps the choice to try again", async () => {
    const { card } = await open({ "PUT /api/v1/settings": () => respond(500, apiErrorBody("internal", "boom")) });
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    expect(await within(card).findByRole("alert")).toBeVisible();
    expect(within(card).getByText("Saved: Thing: Classic · Container: Kept style · Place: Classic")).toBeVisible();
    expect(within(card).queryByText("Saved", { selector: "p[role=status]" })).toBeNull();
    expect(within(card).getByRole("radio", { name: "Tower" })).toBeChecked();
    expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("Cancel drops the unsaved choice", async () => {
    const { card } = await open();
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("button", { name: "Cancel" }));
    expect(within(card).getByRole("radio", { name: "Kept style" })).toBeChecked();
    expect(within(card).getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("is German too: cards, the saved line, the direction hint and the copies buttons", async () => {
    const { card } = await open({}, "de");
    const styles = within(card).getByRole("radiogroup", { name: "Stil" });
    expect(within(styles).getAllByRole("radio").map((r) => r.getAttribute("aria-label"))).toEqual(["Kept-Stil", "Name zuerst", "Überschrift", "Art-Balken", "Turm", "Klassisch"]);
    expect(within(card).getByText("Gespeichert: Ding: Klassisch · Behälter: Kept-Stil · Stelle: Klassisch")).toBeVisible();
    const direction = within(card).getByRole("radiogroup", { name: "Richtung" });
    expect(within(direction).getByText("Quer setzt den QR-Code über den Inhalt, längs setzt ihn nach links. Automatisch überlässt es dem Medium.")).toBeVisible();
    expect(within(card).getByRole("button", { name: "Weniger Kopien" })).toBeVisible();
    expect(within(card).getByRole("button", { name: "Mehr Kopien" })).toBeVisible();
  });

  it("the caption names the variant the hub drew, with its size", async () => {
    const { card } = await open({ "POST /api/v1/render/preview": answer() });
    expect(await within(card).findByText("Tower, across")).toBeVisible();
    expect(within(card).getByText(/48\.5 × 62 mm/)).toBeVisible();
  });

  it("a direction the tape cannot draw is off, with the hub's reason, and a saved one stays shown as chosen", async () => {
    const stored = kept().map((v) => (v.key === key("container", "orientation") ? { ...v, value: "along" } : v));
    const { card } = await open({ "GET /api/v1/settings": stored, "POST /api/v1/render/preview": answer() });
    const direction = within(card).getByRole("radiogroup", { name: "Direction" });
    await waitFor(() => expect(within(direction).getByRole("radio", { name: "Along" })).toBeDisabled());
    expect(within(direction).getByRole("radio", { name: "Along" })).toBeChecked();
    expect(within(direction).getByText("The Tower always stands across.")).toBeVisible();
    expect(within(direction).getByRole("radio", { name: "Across" })).toBeEnabled();
    expect(within(direction).getByRole("radio", { name: "Automatic" })).toBeEnabled();
  });

  it("a saved direction the tape cannot draw now survives a style save: only the style is sent", async () => {
    const stored = kept().map((v) => (v.key === key("container", "orientation") ? { ...v, value: "along" } : v));
    const after = stored.map((v) => (v.key === key("container", "style") ? { ...v, value: "tower" } : v));
    const { card, calls } = await open({ "GET /api/v1/settings": stored, "PUT /api/v1/settings": () => after, "POST /api/v1/render/preview": answer() });
    await waitFor(() => expect(within(card).getByRole("radio", { name: "Along" })).toBeDisabled());
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts(calls)).toEqual([{ values: { [key("container", "style")]: "tower" } }]));
    await waitFor(() => expect(within(card).getByRole("radio", { name: "Along" })).toBeChecked());
  });

  it("a saved Along on the 62 mm roll is off with its reason and stays shown as chosen", async () => {
    const stored = kept().map((v) => (v.key === key("container", "orientation") ? { ...v, value: "along" } : v));
    const { card } = await open({
      "GET /api/v1/settings": stored,
      "POST /api/v1/render/preview": answer({ ...VARIANT, direction: "across" }, { across: { available: true, reason: null }, along: { available: false, reason: "ql62_across_only" }, hidden: false }),
    });
    await waitFor(() => expect(within(card).getByRole("radio", { name: "Along" })).toBeDisabled());
    expect(within(card).getByRole("radio", { name: "Along" })).toBeChecked();
    expect(within(card).getByText("The 62 mm roll prints Kept labels across only.")).toBeVisible();
  });

  it("a style the tape cannot draw says what it is drawn as, on its card and under the preview", async () => {
    const fallback = { ...VARIANT, id: "kept_tape_12", style: "kept", direction: "along", arrangement: "side_by_side", fallback_from: "tower", width_mm: 40, height_mm: 10 };
    const { card } = await open({ "POST /api/v1/render/preview": answer(fallback, { across: { available: false, reason: "tape_too_narrow_for_across" }, along: { available: true, reason: null }, hidden: false }) });
    await userEvent.click(within(card).getByRole("radio", { name: "Tower" }));
    expect(await within(card).findByText("Tower is not drawn on this tape: the hub draws it as Kept style.")).toBeVisible();
    expect(within(card).getByText("Drawn like Kept style for this printer.")).toBeVisible();
    expect(await within(card).findByText("This tape is too narrow for an across label.")).toBeVisible();
    expect(within(card).getByText("Kept style, along")).toBeVisible();
  });

  it("Classic on a roll the hub does not draw it on says so from the hub's answer", async () => {
    const fallback = { ...VARIANT, id: "kept_ql29", style: "kept", direction: "along", arrangement: "side_by_side", fallback_from: "classic" };
    const { card } = await open({ "POST /api/v1/render/preview": answer(fallback) });
    await userEvent.click(within(card).getByRole("radio", { name: "Classic" }));
    expect(await within(card).findByText("Classic is not drawn on this tape: the hub draws it as Kept style.")).toBeVisible();
    expect(within(card).getByText(/QL 29 rolls and on P-touch tape of 9 mm and narrower/)).toBeVisible();
  });

  it("a preview answer without the headers keeps the caption of the choice and every direction on", async () => {
    const { card } = await open();
    expect(await within(card).findByText("Kept style, automatic direction")).toBeVisible();
    for (const name of ["Automatic", "Across", "Along"]) expect(within(card).getByRole("radio", { name })).toBeEnabled();
  });
});
