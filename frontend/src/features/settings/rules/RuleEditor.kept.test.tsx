// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, mockApi, respond } from "../../test-api";
import { fakeKeptRules, fakeRules, KEPT_MIGRATED_LAYOUT, KEPT_RULE_IDS } from "./testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 20_000 });
widenAppWaits();

const openKept = async (path = "/settings/rules/kept/new") => {
  const fake = fakeKeptRules();
  const api = mockApi(fake.routes);
  const app = await renderApp({ path });
  await screen.findByRole("heading", { level: 2 });
  return { ...fake, ...api, ...app };
};
const condition = (n: number) => screen.getByRole("group", { name: `Condition ${n}` });
const decisionCard = (n: number) => screen.getByRole("group", { name: `Decision ${n}` });
const choose = async (scope: HTMLElement, field: string, option: string) => {
  await userEvent.click(within(scope).getByRole("button", { name: new RegExp(`${field}$`) }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
};
/** Options with a description line are named by their label first. */
const pick = async (scope: HTMLElement, field: string, option: string) => {
  await userEvent.click(within(scope).getByRole("button", { name: new RegExp(`${field}$`) }));
  await userEvent.click(await screen.findByRole("option", { name: new RegExp(`^${option}`) }));
  // The list leaves before the card is asked again: a closing popover has no root the name lookup can walk.
  await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
};
const sent = (calls: { method: string; path: string; body: string | undefined }[], method: string, suffix: string) => {
  const call = calls.filter((c) => c.method === method && c.path.endsWith(suffix)).at(-1);
  return call?.body ? (JSON.parse(call.body) as Record<string, any>) : undefined; // eslint-disable-line @typescript-eslint/no-explicit-any
};

describe("the rule editor with the Kept source", () => {
  it("the Kept editor lists the seven properties with their operators", async () => {
    await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    const row = condition(1);
    await userEvent.click(within(row).getByRole("button", { name: /Property$/ }));
    const names = within(await screen.findByRole("listbox")).getAllByRole("option").map((o) => o.textContent);
    // Each option says what it is for: the name, a hint and the kind of value.
    expect(names).toHaveLength(7);
    expect(names[0]).toMatch(/^Kind/);
    expect(names[0]).toContain("Thing, container or place");
    expect(names[0]).toContain("choice");
    expect(names[5]).toContain("number");
    expect(names[2]).toMatch(/^Place kind/);
    expect(names[2]).toContain("Shelf, room (places only)");
    expect(names[6]).toMatch(/^Parameters/);
    expect(names[6]).toContain("name=value pairs");
    await userEvent.keyboard("{Escape}");
    // Operators follow the type of the property: text has contains, a number has comparisons.
    const operators = async (field: string) => {
      await userEvent.click(within(row).getByRole("button", { name: /Operator$/ }));
      const found = within(await screen.findByRole("listbox")).getAllByRole("option").map((o) => o.textContent);
      await userEvent.keyboard("{Escape}");
      expect(field).toBeTruthy();
      return found;
    };
    expect(await operators("kind")).toEqual(["is", "is not", "is one of", "is none of"]);
    await choose(row, "Property", "Tags");
    expect(await operators("tags")).toContain("contains");
    await choose(row, "Property", "Copies");
    expect(await operators("copies")).toEqual(["is", "is not", "is less than", "is at most", "is greater than", "is at least"]);
    // The value of "kind" is a choice between the three kinds.
    await choose(row, "Property", "Kind");
    expect(within(row).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Thing", "Container", "Place"]);
  });

  it("copies is a read-only note for Kept and a stepper for Grocy (Kept part)", async () => {
    await openKept();
    const card = decisionCard(1);
    expect(within(card).getByText("As chosen in Kept")).toBeVisible();
    // The note is one group named Copies, described by its reason.
    expect(within(card).getByRole("group", { name: "Copies" })).toHaveAccessibleDescription("Kept's print dialog sets the number. A rule cannot change it.");
    expect(within(card).getByText("Kept's print dialog sets the number. A rule cannot change it.")).toBeVisible();
    expect(within(card).queryByRole("button", { name: "More copies" })).toBeNull();
    expect(within(card).queryByRole("button", { name: "Fewer copies" })).toBeNull();
    expect(screen.getByText(/Copies are not part of a Kept decision\./)).toBeVisible();
  });

  it("Grocy keeps the copies stepper", async () => {
    mockApi(fakeRules().routes);
    await renderApp({ path: "/settings/rules/grocy/new" });
    await screen.findByRole("heading", { level: 2 });
    expect(within(decisionCard(1)).getByRole("button", { name: "More copies" })).toBeVisible();
    expect(within(decisionCard(1)).queryByText("As chosen in Kept")).toBeNull();
    expect(screen.queryByText(/Copies are not part of a Kept decision\./)).toBeNull();
  });

  it("a Kept decision saves copies as one", async () => {
    const { calls } = await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Container" }));
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "POST", "/kept/rules")).toBeDefined());
    const body = sent(calls, "POST", "/kept/rules")!;
    expect(body.rule.outcome.decisions).toHaveLength(1);
    expect(body.rule.outcome.decisions[0].copies).toBe(1);
  });

  it("a stored Kept decision with more copies is saved as one", async () => {
    const fake = fakeKeptRules();
    // A rule written before the source said "copies from source" (or by hand through the API) carries a number.
    fake.state.rules[0] = { ...fake.state.rules[0]!, outcome: { kind: "print", decisions: [{ ...(fake.state.rules[0]!.outcome as { decisions: any[] }).decisions[0], copies: 3 }] } }; // eslint-disable-line @typescript-eslint/no-explicit-any
    const api = mockApi(fake.routes);
    await renderApp({ path: `/settings/rules/kept/${KEPT_RULE_IDS.things}` });
    await screen.findByRole("heading", { level: 2 });
    // Nothing the person can change shows the number; the rule says it in words.
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("copies as chosen in Kept");
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)!.rule.outcome.decisions[0].copies).toBe(1);
  });

  it("the live sentence says copies as chosen in Kept", async () => {
    await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Place" }));
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("Kept · kind is place → Print in the inbox, copies as chosen in Kept");
  });
});

const layoutOf = (calls: Parameters<typeof sent>[0], method: string, suffix: string) => sent(calls, method, suffix)!.rule.outcome.decisions[0].layout;
const styleButton = (card: HTMLElement) => within(card).getByRole("button", { name: /Style$/ });
const directionsOf = (card: HTMLElement) => within(within(card).getByRole("radiogroup", { name: "Direction" })).getAllByRole("radio").map((r) => ({ name: r.getAttribute("aria-label"), checked: (r as HTMLInputElement).checked, disabled: (r as HTMLInputElement).disabled }));

describe("a Kept decision names a style and a direction", () => {
  it("offers the six styles and the direction, and no generic content type", async () => {
    await openKept();
    const card = decisionCard(1);
    // The generic Layout select is gone: a Kept decision has a Style.
    expect(within(card).queryByRole("button", { name: /Layout$/ })).toBeNull();
    await userEvent.click(styleButton(card));
    const names = (await screen.findAllByRole("option")).map((o) => o.textContent ?? "");
    expect(names).toHaveLength(7);
    expect(names[0]).toMatch(/^The kind's format/);
    expect(names.slice(1).map((n) => n.replace(/(Kept style|Name first|Headline|Kind bar|Tower|Classic).*/, "$1"))).toEqual(["Kept style", "Name first", "Headline", "Kind bar", "Tower", "Classic"]);
    expect(names.join(" ")).not.toMatch(/QR code with (one|two|three) lines?|QR code only/);
    await userEvent.keyboard("{Escape}");
    // The direction is three choices; the editor cannot know the tape, so none is disabled.
    expect(within(card).getByRole("radiogroup", { name: "Direction" })).toBeVisible();
    expect(directionsOf(card).map((d) => d.name)).toEqual(["Automatic", "Across", "Along"]);
  });

  it("says what the direction does when the medium cannot print it", async () => {
    await openKept();
    await pick(decisionCard(1), "Style", "Kept style");
    expect(within(decisionCard(1)).getByText("If the loaded medium cannot print this direction, the other one is used. The 62 mm roll prints Kept labels across only, and the Tower is always across.")).toBeVisible();
    // The rule names no medium, so Along stays a choice: it applies on tape and on the 29 mm roll.
    expect(directionsOf(decisionCard(1)).find((d) => d.name === "Along")?.disabled).toBe(false);
  });

  it("a new decision names no layout until a style is chosen: the kind's style prints", async () => {
    const { calls } = await openKept();
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("The kind's format");
    // Without a style there is nowhere to keep a direction.
    expect(directionsOf(card).every((d) => d.disabled)).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Thing" }));
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "POST", "/kept/rules")).toBeDefined());
    expect(layoutOf(calls, "POST", "/kept/rules")).toBeNull();
  });

  it("names the kind's format when the integration default has no layout", async () => {
    await openKept();
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("The kind's format");
    await userEvent.click(styleButton(card));
    expect((await screen.findAllByRole("option"))[0]).toHaveTextContent("The format set for its kind in Settings › Integrations › Kept › Label format.");
  });

  it("names what a decision without a layout inherits when the integration default has one", async () => {
    const fake = fakeKeptRules();
    fake.state.default = { ...fake.state.default, layout: KEPT_MIGRATED_LAYOUT };
    mockApi(fake.routes);
    await renderApp({ path: "/settings/rules/kept/new" });
    await screen.findByRole("heading", { level: 2 });
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("Same as the integration default (Classic)");
    expect(styleButton(card)).not.toHaveTextContent("kind's format");
    await userEvent.click(styleButton(card));
    expect((await screen.findAllByRole("option"))[0]).toHaveTextContent("Falls back to the kind's format where the default names none.");
  });

  it("saves the chosen style and direction as a kept_style layout", async () => {
    const { calls } = await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Thing" }));
    const card = decisionCard(1);
    await pick(card, "Style", "Name first");
    expect(styleButton(card)).toHaveTextContent("Name first");
    expect(directionsOf(card).every((d) => !d.disabled)).toBe(true);
    expect(directionsOf(card).find((d) => d.checked)?.name).toBe("Automatic");
    await userEvent.click(within(card).getByRole("radio", { name: "Across" }));
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("style Name first, direction Across, copies as chosen in Kept");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "POST", "/kept/rules")).toBeDefined());
    expect(layoutOf(calls, "POST", "/kept/rules")).toEqual({ kind: "kept_style", style: "name_first", orientation: "across" });
  });

  // An explicit across turns a sheet cell and the Tower no longer fits it; Automatic is across on rolls and tape and
  // keeps the cell, so it is what a rule writes for the Tower.
  it("the Tower takes Automatic: the direction is fixed, shown and saved as such", async () => {
    const { calls } = await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Place" }));
    const card = decisionCard(1);
    await pick(card, "Style", "Tower");
    expect(directionsOf(card)).toEqual([
      { name: "Automatic", checked: true, disabled: false },
      { name: "Across", checked: false, disabled: true },
      { name: "Along", checked: false, disabled: true },
    ]);
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("style Tower, direction Automatic");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "POST", "/kept/rules")).toBeDefined());
    expect(layoutOf(calls, "POST", "/kept/rules")).toEqual({ kind: "kept_style", style: "tower", orientation: "auto" });
  });

  it("Classic shows the content type and the preset, the other styles hide them", async () => {
    const { calls } = await openKept();
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Container" }));
    const card = decisionCard(1);
    await pick(card, "Style", "Headline");
    expect(within(card).queryByRole("button", { name: /Content type$/ })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Layout preset$/ })).toBeNull();
    await pick(card, "Style", "Classic");
    expect(within(card).getByRole("button", { name: /Content type$/ })).toHaveTextContent("QR code with three lines");
    expect(within(card).getByRole("button", { name: /Layout preset$/ })).toHaveTextContent("Compact");
    await pick(card, "Content type", "QR code only");
    // Going to another style drops Classic's two values: coming back starts from the first of each again.
    await pick(card, "Style", "Kind bar");
    expect(within(card).queryByRole("button", { name: /Content type$/ })).toBeNull();
    await pick(card, "Style", "Classic");
    expect(within(card).getByRole("button", { name: /Content type$/ })).toHaveTextContent("QR code with three lines");
    await pick(card, "Content type", "QR code only");
    await pick(card, "Layout preset", "Small QR code");
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("style Classic (QR code only, Small QR code), direction Automatic");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "POST", "/kept/rules")).toBeDefined());
    expect(layoutOf(calls, "POST", "/kept/rules")).toEqual({ kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_only", layout_preset: "small_qr" } });
  });

  it("a stored style shows as chosen and a refusal of the layout stands under the Style field", async () => {
    const fake = fakeKeptRules();
    const api = mockApi({
      ...fake.routes,
      "PATCH /api/v1/print-rules/kept/rules/*": () => respond(422, apiErrorBody("layout_not_offered", "This integration does not offer this layout.", { field: "rule.outcome.decisions[0].layout" })),
    });
    await renderApp({ path: `/settings/rules/kept/${KEPT_RULE_IDS.things}` });
    await screen.findByRole("heading", { level: 2 });
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("Kept style");
    expect(directionsOf(card).find((d) => d.checked)?.name).toBe("Automatic");
    await pick(card, "Style", "Headline");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(await within(card).findByText("This integration does not offer this layout.")).toBeVisible();
    expect(api.calls.some((c) => c.method === "PATCH")).toBe(true);
  });
});

describe("a migrated Classic rule", () => {
  const open = () => openKept(`/settings/rules/kept/${KEPT_RULE_IDS.boxes}`);

  it("shows Classic with its stored content type and preset, and says they came with the rule", async () => {
    await open();
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("Classic");
    expect(within(card).getByRole("button", { name: /Content type$/ })).toHaveTextContent("QR code with two lines");
    // The stored layout has no preset: that is the compact one.
    expect(within(card).getByRole("button", { name: /Layout preset$/ })).toHaveTextContent("Compact");
    expect(within(card).getByText("Migrated: Classic")).toBeVisible();
    expect(within(card).getAllByText("Stored with the rule before the update.")).toHaveLength(2);
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("style Classic (QR code with two lines, Compact), direction like the kind");
    // The stored layout has no direction: the hub applies the kind's, so no choice is shown as made.
    const group = within(card).getByRole("radiogroup", { name: "Direction" });
    expect(within(group).getAllByRole("radio").every((r) => !(r as HTMLInputElement).checked)).toBe(true);
    expect(within(card).getByText("Like the kind: the hub applies the direction set for its kind.")).toBeVisible();
  });

  it("test_a_migrated_rule_saved_unchanged_keeps_its_classic_content_type_and_preset", async () => {
    const { calls } = await open();
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toBeDefined());
    // The layout goes back exactly as the migration wrote it: not qr_three_lines, no preset added.
    expect(layoutOf(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toEqual(KEPT_MIGRATED_LAYOUT);
    // Byte for byte: no key added, none reordered.
    expect(JSON.stringify(layoutOf(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`))).toBe(JSON.stringify(KEPT_MIGRATED_LAYOUT));
  });

  it("choosing a style on a rule without a direction keeps the direction like the kind's", async () => {
    const { calls } = await open();
    await pick(decisionCard(1), "Style", "Headline");
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("style Headline, direction like the kind");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toBeDefined());
    expect(JSON.stringify(layoutOf(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`))).toBe(JSON.stringify({ kind: "kept_style", style: "headline" }));
  });

  it("changing the preset keeps the stored content type", async () => {
    const { calls } = await open();
    await pick(decisionCard(1), "Layout preset", "Standard");
    // The note that the values were stored with the rule goes once one of them is changed.
    expect(within(decisionCard(1)).queryByText("Migrated: Classic")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toBeDefined());
    expect(layoutOf(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toEqual({ kind: "kept_style", style: "classic", classic: { content_type: "qr_two_lines", layout_preset: "standard" } });
  });

  it("a direction chosen on a migrated rule keeps the content type", async () => {
    const { calls } = await open();
    await userEvent.click(within(decisionCard(1)).getByRole("radio", { name: "Along" }));
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toBeDefined());
    expect(layoutOf(calls, "PATCH", `/rules/${KEPT_RULE_IDS.boxes}`)).toEqual({ kind: "kept_style", style: "classic", orientation: "along", classic: { content_type: "qr_two_lines" } });
  });
});

describe("a stored layout this editor has no control for", () => {
  const withLayout = async (layout: Record<string, unknown>) => {
    const fake = fakeKeptRules();
    const stored = fake.state.rules[0]!;
    fake.state.rules[0] = { ...stored, outcome: { kind: "print", decisions: [{ ...(stored.outcome as { decisions: any[] }).decisions[0], layout }] } }; // eslint-disable-line @typescript-eslint/no-explicit-any
    const api = mockApi(fake.routes);
    await renderApp({ path: `/settings/rules/kept/${KEPT_RULE_IDS.things}` });
    await screen.findByRole("heading", { level: 2 });
    return api;
  };

  it.each([
    ["an old content_type layout", { kind: "content_type", content_type: "qr_two_lines" }],
    ["a style this build does not know", { kind: "kept_style", style: "mystery", orientation: "auto" }],
  ])("%s is named as the previous layout, offers no direction and is saved as stored", async (_name, layout) => {
    const api = await withLayout(layout);
    const card = decisionCard(1);
    expect(styleButton(card)).toHaveTextContent("Previous layout");
    expect(within(card).queryByRole("radiogroup", { name: "Direction" })).toBeNull();
    expect(within(card).queryByRole("button", { name: /Content type$/ })).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(layoutOf(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toEqual(layout);
  });

  it.each([
    ["Classic with preset and direction", { kind: "kept_style", style: "classic", orientation: "along", classic: { content_type: "qr_one_line", layout_preset: "standard" } }],
    ["Tower across", { kind: "kept_style", style: "tower", orientation: "across" }],
    ["Name first automatic", { kind: "kept_style", style: "name_first", orientation: "auto" }],
    ["Kind bar without a direction", { kind: "kept_style", style: "kind_bar" }],
  ])("%s saved unchanged is byte-identical", async (_name, layout) => {
    const api = await withLayout(layout);
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(JSON.stringify(layoutOf(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`))).toBe(JSON.stringify(layout));
  });

  it("a stored Tower across stays shown as stored and can be set to Automatic", async () => {
    const api = await withLayout({ kind: "kept_style", style: "tower", orientation: "across" });
    const card = decisionCard(1);
    expect(directionsOf(card).find((d) => d.checked)?.name).toBe("Across");
    await userEvent.click(within(card).getByRole("radio", { name: "Automatic" }));
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(layoutOf(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toEqual({ kind: "kept_style", style: "tower", orientation: "auto" });
  });

  it("a style chosen over a previous layout replaces it", async () => {
    const api = await withLayout({ kind: "kept_style", style: "mystery", orientation: "auto" });
    await pick(decisionCard(1), "Style", "Headline");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(layoutOf(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toEqual({ kind: "kept_style", style: "headline", orientation: "auto" });
  });
});

describe("the rule list with the Kept source", () => {
  it("lists Kept as its own group and says the copies come from Kept", async () => {
    await openKept("/settings/rules");
    const group = await screen.findByRole("group", { name: "Kept" });
    expect(within(group).getByRole("heading", { name: "Kept" })).toBeVisible();
    const rows = within(within(group).getByRole("list", { name: "Kept rules" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Kept · kind is thing → Print now on");
    expect(rows[0]).toHaveTextContent("copies as chosen in Kept");
    expect(rows.at(-1)).toHaveTextContent(/^Otherwise → Print in the inbox.*copies as chosen in Kept/);
  });
});
