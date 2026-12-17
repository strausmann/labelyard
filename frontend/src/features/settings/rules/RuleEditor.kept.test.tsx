// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { mockApi } from "../../test-api";
import { fakeKeptRules, fakeRules, KEPT_RULE_IDS } from "./testkit";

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

describe("a migrated Classic rule in the old editor", () => {
  it("names the stored style in the layout select instead of calling the rule unconfigured, and saves it unchanged", async () => {
    const fake = fakeKeptRules();
    const classic = { kind: "kept_style", style: "classic", classic: { content_type: "qr_two_lines" } };
    const stored = fake.state.rules[0]!;
    fake.state.rules[0] = { ...stored, outcome: { kind: "print", decisions: [{ ...(stored.outcome as { decisions: any[] }).decisions[0], layout: classic }] } }; // eslint-disable-line @typescript-eslint/no-explicit-any
    const api = mockApi(fake.routes);
    await renderApp({ path: `/settings/rules/kept/${KEPT_RULE_IDS.things}` });
    await screen.findByRole("heading", { level: 2 });
    expect(within(decisionCard(1)).getByRole("button", { name: /Layout$/ })).toHaveTextContent("Classic (rc.2)");
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await vi.waitFor(() => expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)).toBeDefined());
    expect(sent(api.calls, "PATCH", `/rules/${KEPT_RULE_IDS.things}`)!.rule.outcome.decisions[0].layout).toEqual(classic);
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
