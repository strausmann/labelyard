// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { mockApi, pngResponse } from "../../test-api";
import { fakeKeptRules, KEPT_CALL_IDS, KEPT_MIGRATED_LAYOUT, KEPT_STYLE_LAYOUT, TAPE_PRINTER, KEPT_SAMPLES, KEPT_TEST_PAYLOAD, keptTesterResult, webhookCall } from "./testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 20_000 });
widenAppWaits();

type Call = { method: string; path: string; body: string | undefined };
const open = async (over: Record<string, unknown> = {}) => {
  const fake = fakeKeptRules();
  const api = mockApi({
    ...fake.routes,
    "POST /api/v1/print-rules/test": keptTesterResult(),
    "POST /api/v1/render/preview": () => pngResponse(),
    "GET /api/v1/admin/webhook-calls": [
      webhookCall(KEPT_CALL_IDS.test, { route: "kept/label", integration: "kept", outcome: "test", received_at: "2026-12-16T14:02:00Z" }),
      webhookCall(KEPT_CALL_IDS.delivery, { route: "kept/label", integration: "kept", outcome: "parked", received_at: "2026-12-16T15:03:00Z" }),
    ],
    [`GET /api/v1/admin/webhook-calls/${KEPT_CALL_IDS.test}`]: { ...webhookCall(KEPT_CALL_IDS.test, { outcome: "test" }), payload: KEPT_TEST_PAYLOAD },
    [`GET /api/v1/admin/webhook-calls/${KEPT_CALL_IDS.delivery}`]: { ...webhookCall(KEPT_CALL_IDS.delivery), payload: KEPT_SAMPLES[1]!.payload },
    ...over,
  });
  const app = await renderApp({ path: "/settings/rules/test" });
  await screen.findByRole("heading", { level: 2, name: "Test rules" });
  return { ...fake, ...api, ...app };
};
const tests = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.path === "/api/v1/print-rules/test");
const lastBody = (calls: Call[]) => JSON.parse(tests(calls).at(-1)!.body!) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
const previews = (calls: Call[]) => calls.filter((c) => c.path === "/api/v1/render/preview").map((c) => JSON.parse(c.body!) as Record<string, any>); // eslint-disable-line @typescript-eslint/no-explicit-any
const run = async () => userEvent.click(await screen.findByRole("button", { name: "Run test" }));
const result = () => screen.findByRole("region", { name: "Result" });
const happens = (panel: HTMLElement) => within(panel).getByRole("heading", { name: "What would happen" }).parentElement!;

describe("the rule tester with the Kept source", () => {
  it("the tester offers a sample for each kind", async () => {
    const { calls } = await open();
    const samples = await screen.findByRole("radiogroup", { name: "Start from a Kept sample" });
    expect(within(samples).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Thing", "Container", "Place"]);
    // A sample fills the form with its values; every one of them can be changed.
    await userEvent.click(within(samples).getByRole("radio", { name: "Container" }));
    const form = screen.getByRole("group", { name: "Sample values" });
    expect(within(form).getByRole("textbox", { name: "Type" })).toHaveValue("Box");
    expect(within(form).getByRole("textbox", { name: "Location" })).toHaveValue("Home");
    expect(within(form).getByRole("textbox", { name: "Tags" })).toHaveValue("outdoor, camping");
    expect(within(form).getByRole("textbox", { name: "Place kind" })).toHaveValue("");
    expect(within(form).getByText("2×")).toBeVisible();
    await userEvent.clear(within(form).getByRole("textbox", { name: "Type" }));
    await userEvent.type(within(form).getByRole("textbox", { name: "Type" }), "Crate");
    await userEvent.clear(screen.getByRole("textbox", { name: "Name on the label" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name on the label" }), "Camping gear box");
    await userEvent.click(within(form).getByRole("button", { name: "More copies" }));
    await run();
    await result();
    // The values go into the delivery of the sample: the label is drawn from a body, so the tester gets a payload.
    const body = lastBody(calls);
    expect(Object.keys(body)).toEqual(["integration", "payload"]);
    expect(body.integration).toBe("kept");
    expect(body.payload.kind).toBe("container");
    expect(body.payload.details.type).toBe("Crate");
    expect(body.payload.name).toBe("Camping gear box");
    expect(body.payload.copies).toBe(3);
    expect(body.payload.short_code).toBe("C4F8WM");
    expect(body.payload.details.tags).toEqual(["outdoor", "camping"]);
  });

  it("a sample sent without changes is the sample", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Place" }));
    await run();
    await result();
    expect(lastBody(calls).payload).toEqual(KEPT_SAMPLES[2]!.payload);
  });

  it("an emptied field leaves the property out and a value of Parameters is read as name=value pairs", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Container" }));
    const form = screen.getByRole("group", { name: "Sample values" });
    await userEvent.clear(within(form).getByRole("textbox", { name: "Type" }));
    await userEvent.type(within(form).getByRole("textbox", { name: "Parameters" }), "printer=garage; size=big");
    await run();
    await result();
    const payload = lastBody(calls).payload;
    expect(payload.details).not.toHaveProperty("type");
    expect(payload.params).toEqual({ printer: "garage", size: "big" });
  });

  it("the tester renders the label of the winning decision without printing", async () => {
    const { calls } = await open();
    await run();
    const panel = await result();
    expect(await within(panel).findByRole("heading", { name: "The label this decision would print" })).toBeVisible();
    expect(await within(panel).findByRole("img", { name: "Label preview" })).toBeVisible();
    await waitFor(() => expect(previews(calls)).toHaveLength(1));
    const preview = previews(calls)[0]!;
    // The label the hub answered is drawn as it is, with the content type the hub fitted.
    expect(preview.content_type).toBe("qr_three_lines");
    expect(preview.data).toEqual(keptTesterResult().label);
    expect(typeof preview.tape_mm).toBe("number");
    expect(preview).not.toHaveProperty("item");
    // Nothing is printed or stored: the tester and the picture are the only writes.
    const writes = calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.path}`);
    expect([...new Set(writes)].sort()).toEqual(["POST /api/v1/print-rules/test", "POST /api/v1/render/preview"]);
    expect(within(panel).getByText("Nothing was printed or stored")).toBeVisible();
  });

  const VARIANT = { id: "kept_compact", style: "kept", direction: "across", arrangement: "side_by_side", short_code_qr: false, width_mm: 58.9, height_mm: 23 };
  const BOTH = { across: { available: true, reason: null }, along: { available: true, reason: null }, hidden: false };
  /** The picture the hub draws, with the variant and the directions it answers in two headers. */
  const drawn = (variant: object = VARIANT) => () =>
    new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png", "X-Labelyard-Variant": JSON.stringify(variant), "X-Labelyard-Directions": JSON.stringify(BOTH) } });

  it("the tester shows the variant, the direction and the size the winning decision is drawn as", async () => {
    const { calls } = await open({ "POST /api/v1/render/preview": drawn() });
    await run();
    const panel = await result();
    await within(panel).findByRole("img", { name: "Label preview" });
    // The decision's own layout goes with the picture, so the hub draws the label its style and direction describe.
    await waitFor(() => expect(previews(calls)).toHaveLength(1));
    expect(previews(calls)[0]!.kept_layout).toEqual(KEPT_STYLE_LAYOUT);
    const line = await within(panel).findByText(/Drawn as/);
    expect(line).toHaveTextContent("Drawn as Kept style, across · side by side · 58.9 × 23 mm");
    // A style and a direction of the decision are named in the words of the rule, too.
    expect(happens(panel)).toHaveTextContent("Print in the inbox, style Kept style, direction Automatic, copies as chosen in Kept");
  });

  it("says what the hub changed: the style it fell back to and the direction it printed instead", async () => {
    await open({ "POST /api/v1/render/preview": drawn({ ...VARIANT, id: "kept_tape_12", direction: "along", fallback_from: "tower", direction_note: "tape_too_narrow_for_across" }) });
    await run();
    const panel = await result();
    expect(await within(panel).findByText("Style changed")).toBeVisible();
    expect(within(panel).getByText("Tower is not available on this tape. Drawn as Kept style.")).toBeVisible();
    expect(within(panel).getByText("Direction changed")).toBeVisible();
    expect(within(panel).getByText(/This tape is too narrow for an across label\. Printed along\./)).toBeVisible();
  });

  it("a migrated Classic decision is drawn with its stored content type", async () => {
    const decisions = [{ ...keptTesterResult().decisions[0]!, layout: KEPT_MIGRATED_LAYOUT }];
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ decisions }), "POST /api/v1/render/preview": drawn({ ...VARIANT, id: "classic", style: "classic" }) });
    await run();
    const panel = await result();
    await within(panel).findByRole("img", { name: "Label preview" });
    expect(previews(calls)[0]!.kept_layout).toEqual(KEPT_MIGRATED_LAYOUT);
    expect(await within(panel).findByText(/Drawn as/)).toHaveTextContent("Drawn as Classic, across");
    expect(happens(panel)).toHaveTextContent("Print in the inbox, style Classic (QR code with two lines, Compact), direction like the kind, copies as chosen in Kept");
  });

  it("a decision without a layout is drawn in the kind's style and names none", async () => {
    const decisions = [{ ...keptTesterResult().decisions[0]!, layout: null }];
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ decisions }), "POST /api/v1/render/preview": drawn() });
    await run();
    const panel = await result();
    await within(panel).findByRole("img", { name: "Label preview" });
    expect(previews(calls)[0]).not.toHaveProperty("kept_layout");
    expect(await within(panel).findByText(/Drawn as/)).toBeVisible();
    expect(happens(panel)).toHaveTextContent("Print in the inbox, copies as chosen in Kept");
    expect(happens(panel)).not.toHaveTextContent("style");
  });

  it("a picture the hub answers without a variant says nothing about it", async () => {
    await open();
    await run();
    const panel = await result();
    await within(panel).findByRole("img", { name: "Label preview" });
    expect(within(panel).queryByText(/Drawn as/)).toBeNull();
  });

  it("an inbox decision is drawn on the 62 mm reference and asks no printer", async () => {
    const { calls } = await open();
    await run();
    const panel = await result();
    expect(await within(panel).findByText(/Shown on a 62 mm roll as a reference; the sheet or the tape decides the real size\./)).toBeVisible();
    expect(previews(calls)[0]!.tape_mm).toBe(62);
    expect(calls.some((c) => /\/printers\/.+\/status$/.test(c.path))).toBe(false);
  });

  it("a page printer decision is drawn on the reference too", async () => {
    const decisions = [{ ...keptTesterResult().decisions[0]!, target: "print_now" as const, printer: "office-laser", printer_name: "Office laser", sheet_type: "x" }];
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ decisions }) });
    await run();
    const panel = await result();
    expect(await within(panel).findByText(/as a reference/)).toBeVisible();
    expect(previews(calls)[0]!.tape_mm).toBe(62);
    expect(calls.some((c) => /\/printers\/.+\/status$/.test(c.path))).toBe(false);
  });

  const tapeDecision = () => [{ ...keptTesterResult().decisions[0]!, target: "print_now" as const, printer: TAPE_PRINTER.slug, printer_name: TAPE_PRINTER.name }];

  it("a tape decision is drawn for the tape its printer reports", async () => {
    const { calls } = await open({
      "POST /api/v1/print-rules/test": keptTesterResult({ decisions: tapeDecision() }),
      [`GET /api/v1/printers/${TAPE_PRINTER.id}/status`]: { tape_loaded: "24mm", tape_width_mm: 24 },
    });
    await run();
    const panel = await result();
    expect(await within(panel).findByText(/Drawn for the 24 mm tape the printer reports\./)).toBeVisible();
    await waitFor(() => expect(previews(calls)).toHaveLength(1));
    expect(previews(calls)[0]!.tape_mm).toBe(24);
  });

  it("a tape decision whose printer does not report its tape says the width is assumed", async () => {
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ decisions: tapeDecision() }) });
    await run();
    const panel = await result();
    expect(await within(panel).findByText(/The printer did not report its tape, so 12 mm is assumed\./)).toBeVisible();
    await waitFor(() => expect(previews(calls)).toHaveLength(1));
    expect(previews(calls)[0]!.tape_mm).toBe(12);
  });

  it("with several decisions the heading names the one that is drawn", async () => {
    const [first] = keptTesterResult().decisions;
    await open({ "POST /api/v1/print-rules/test": keptTesterResult({ decisions: [first!, { ...first!, target: "print_now", printer: TAPE_PRINTER.slug }] }) });
    await run();
    const panel = await result();
    expect(await within(panel).findByRole("heading", { name: "The label of decision 2" })).toBeVisible();
    expect(within(panel).queryByRole("heading", { name: "The label this decision would print" })).toBeNull();
  });

  it("a skip draws no label", async () => {
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ outcome: "skip", decisions: [], label: null, label_content_type: null }) });
    await run();
    const panel = await result();
    expect(within(panel).queryByRole("heading", { name: "The label this decision would print" })).toBeNull();
    expect(previews(calls)).toHaveLength(0);
  });

  it("the preview says when the picture could not be drawn", async () => {
    await open({ "POST /api/v1/render/preview": () => new Response(JSON.stringify({ error_code: "render_failed", error_message: "x" }), { status: 500, headers: { "Content-Type": "application/json" } }) });
    await run();
    const panel = await result();
    expect(await within(panel).findByText("No preview for this tape.")).toBeVisible();
  });

  it("a recorded test webhook can be chosen as input", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "From call log" }));
    const list = await screen.findByRole("radiogroup", { name: "Recorded calls" });
    // The test webhooks come first, in a group of their own; the deliveries follow.
    expect(await within(list).findByText("Test webhooks")).toBeVisible();
    expect(within(list).getByText("Deliveries")).toBeVisible();
    const rows = within(list).getAllByRole("radio");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.closest("label")).toHaveTextContent("Test");
    // The log keeps no parameters: the tester says so.
    expect(screen.getByText(/The log keeps no parameters of a call/)).toBeVisible();
    await userEvent.click(rows[0]!);
    await run();
    await result();
    expect(lastBody(calls)).toEqual({ integration: "kept", payload: KEPT_TEST_PAYLOAD });
    expect(calls.some((c) => c.path === `/api/v1/admin/webhook-calls/${KEPT_CALL_IDS.test}`)).toBe(true);
    expect(await screen.findByText(/Testing it here prints nothing, and nothing was printed when Kept sent it\./)).toBeVisible();
  });

  it("a recorded delivery is not called a test", async () => {
    await open();
    await userEvent.click(await screen.findByRole("radio", { name: "From call log" }));
    const list = await screen.findByRole("radiogroup", { name: "Recorded calls" });
    await userEvent.click(within(list).getAllByRole("radio")[1]!);
    await run();
    await result();
    expect(screen.queryByText(/nothing was printed when Kept sent it/)).toBeNull();
  });

  it("the tester decision text says copies as chosen in Kept", async () => {
    await open();
    await run();
    const panel = await result();
    const happens = within(panel).getByRole("heading", { name: "What would happen" }).parentElement!;
    expect(happens).toHaveTextContent("Print in the inbox, style Kept style, direction Automatic, copies as chosen in Kept");
    // No "1 copy" for a source whose sender chooses the number.
    expect(happens).not.toHaveTextContent("1 copy");
    // The number that Kept sent is among the values the hub read.
    expect(within(panel).getByText("Copies").nextElementSibling).toHaveTextContent("2");
  });

  it("the values the hub could not read are shown as a dash", async () => {
    await open();
    await run();
    const panel = await result();
    expect(within(panel).getByText("Place kind").nextElementSibling).toHaveTextContent("—");
    expect(within(panel).getByText("Parameters").nextElementSibling).toHaveTextContent("—");
  });

  it("the tester says a web address is needed when label_blocked is web_address_required", async () => {
    const { calls } = await open({ "POST /api/v1/print-rules/test": keptTesterResult({ label_blocked: "web_address_required", label: { items: [], secondary: ["Stackbox 22 l", "Kept C4F-8WM"], primary_id: "Camping gear box", title: "Stackbox 22 l", qr_payload: null } }) });
    await run();
    const panel = await result();
    const notice = await within(panel).findByRole("note", { name: "A web address is needed" });
    expect(notice).toHaveTextContent("Kept has no web address yet");
    expect(within(notice).getByRole("link", { name: "Set the web address" })).toHaveAttribute("href", "/settings/integrations/kept/connection");
    // The preview is shown without the code: a layout without QR, and the label carries none.
    await waitFor(() => expect(previews(calls)).toHaveLength(1));
    expect(previews(calls)[0]!.content_type).toBe("text_two_lines");
    expect(previews(calls)[0]!.data.qr_payload ?? null).toBeNull();
    expect(await within(panel).findByRole("img", { name: "Label preview" })).toBeVisible();
    // The captions name the layout that is drawn, not the one a delivery would print, and say it is not what is printed.
    expect(within(panel).getByText(/Layout: Code and title, no QR code\./)).toBeVisible();
    expect(within(panel).queryByText(/Layout: QR code, code, title and detail/)).toBeNull();
    expect(within(panel).getByText(/Not what a delivery prints: it would be refused until a web address is set\./)).toBeVisible();
  });

  it("the tester shows no notice when the label has its code", async () => {
    await open();
    await run();
    const panel = await result();
    await within(panel).findByRole("img", { name: "Label preview" });
    expect(within(panel).queryByRole("note", { name: "A web address is needed" })).toBeNull();
    expect(within(panel).queryByText(/no web address yet/)).toBeNull();
    expect(within(panel).queryByText(/Not what a delivery prints/)).toBeNull();
  });

  it("paste mode says what the field takes", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Paste payload" }));
    expect(screen.getByText("The body Kept sends, as JSON. Fields Labelyard does not read are ignored and not stored.")).toBeVisible();
    await userEvent.click(screen.getByRole("textbox", { name: "Payload" }));
    await userEvent.paste('{"event":"label.print","kind":"place","name":"Shelf B"}');
    await run();
    await result();
    expect(lastBody(calls)).toEqual({ integration: "kept", payload: { event: "label.print", kind: "place", name: "Shelf B" } });
  });
});
