// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, mockApi, respond } from "../../test-api";
import { fakeRules, RULE_IDS, type FakeRulesState } from "./testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 20_000 });
widenAppWaits();

type Call = { method: string; path: string; body: string | undefined };
const open = async (path: string, seed: Partial<FakeRulesState> = {}, extra: Record<string, unknown> = {}) => {
  const fake = fakeRules(seed);
  const api = mockApi({ ...fake.routes, ...extra });
  const app = await renderApp({ path });
  await screen.findByRole("heading");
  return { ...fake, ...api, ...app };
};
const sent = (calls: Call[], method: string, suffix: string) => {
  const call = calls.filter((c) => c.method === method && c.path.endsWith(suffix)).at(-1);
  return call?.body ? (JSON.parse(call.body) as Record<string, any>) : undefined; // eslint-disable-line @typescript-eslint/no-explicit-any
};
const condition = (n: number) => screen.getByRole("group", { name: `Condition ${n}` });
const decisionCard = (n: number) => screen.getByRole("group", { name: `Decision ${n}` });
const choose = async (scope: HTMLElement, field: string, option: string) => {
  await userEvent.click(within(scope).getByRole("button", { name: new RegExp(`${field}$`) }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
};
const optionsOf = async (scope: HTMLElement, field: string) => {
  await userEvent.click(within(scope).getByRole("button", { name: new RegExp(`${field}$`) }));
  const names = within(await screen.findByRole("listbox")).getAllByRole("option").map((o) => o.textContent);
  await userEvent.keyboard("{Escape}");
  return names;
};
const saveButton = () => screen.getByRole("button", { name: "Save rule" });

describe("the rule editor: conditions", () => {
  it("operators follow the property type", async () => {
    await open("/settings/rules/grocy/new");
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    const row = condition(1);
    expect(await optionsOf(row, "Operator")).toEqual(["is", "is not", "is one of", "is none of"]);
    await choose(row, "Property", "Name");
    // Grocy's name can be matched by text operators; "is not set" is not offered because the API does not list it.
    expect(await optionsOf(row, "Operator")).toEqual(["is", "is not", "is one of", "is none of", "contains", "starts with", "is set"]);
    await choose(row, "Property", "Grocy ID");
    expect(await optionsOf(row, "Operator")).toEqual(["is", "is not", "is less than", "is at most", "is greater than", "is at least", "is set"]);
    await choose(row, "Property", "Gift");
    expect(await optionsOf(row, "Operator")).toEqual(["is"]);
  });

  it("value controls follow the type", async () => {
    await open("/settings/rules/grocy/new");
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    const row = condition(1);
    // enum, one value: a choice of one
    expect(within(row).getAllByRole("radio")).toHaveLength(5);
    // enum, list: several choices
    await choose(row, "Operator", "is one of");
    expect(within(row).getAllByRole("checkbox")).toHaveLength(5);
    // text: a text field; a list of text: one value per line
    await choose(row, "Property", "Name");
    expect(within(row).getByRole("textbox", { name: "Value" })).toBeVisible();
    await choose(row, "Operator", "is one of");
    expect(within(row).getByRole("textbox", { name: "Values, one per line" }).tagName).toBe("TEXTAREA");
    await choose(row, "Operator", "is set");
    expect(within(row).queryByRole("textbox")).toBeNull();
    // number
    await choose(row, "Property", "Grocy ID");
    await choose(row, "Operator", "is at least");
    expect(within(row).getByRole("textbox", { name: "Value" })).toHaveAttribute("inputmode", "decimal");
    // bool
    await choose(row, "Property", "Gift");
    expect(within(row).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["Yes", "No"]);
  });

  it("Save is disabled with the reason, and each field says what is wrong", async () => {
    await open("/settings/rules/grocy/new");
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await choose(condition(1), "Property", "Name");
    expect(saveButton()).toBeDisabled();
    expect(within(condition(1)).getByText("Enter a value. An empty text would fit every label.")).toBeVisible();
    expect(screen.getByText("1 field needs attention")).toBeVisible();
    await userEvent.type(within(condition(1)).getByRole("textbox", { name: "Value" }), "milk");
    expect(saveButton()).toBeEnabled();
    expect(screen.queryByText("1 field needs attention")).toBeNull();
  });

  it("the live sentence restates the rule", async () => {
    await open("/settings/rules/grocy/new");
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Stock entry" }));
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await choose(condition(2), "Property", "Name");
    await choose(condition(2), "Operator", "contains");
    await userEvent.type(within(condition(2)).getByRole("textbox", { name: "Value" }), "milk");
    const sentence = screen.getByRole("status", { name: "This rule says" });
    expect(sentence).toHaveTextContent("Grocy · label type is stock entry and name contains milk → Print in the inbox");
  });
});

describe("the rule editor: segmented control", () => {
  // jsdom has no layout: the German tester ("Aus dem Aufrufprotokoll") overflowed a 390 px phone by 13 px because the segments could not shrink.
  it("a segment can shrink below its word and is tighter on a phone", async () => {
    await open("/settings/rules/grocy/new");
    const segment = screen.getByRole("radio", { name: "Do not print" }).closest("label")!;
    expect(segment.className).toContain("min-w-0");
    expect(segment.className).toContain("px-2");
    expect(segment.className).toContain("sm:px-4");
    expect(segment.className).toContain("text-center");
  });
});

describe("the rule editor: decisions", () => {
  it("skip hides the decision cards", async () => {
    await open("/settings/rules/grocy/new");
    expect(decisionCard(1)).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: "Do not print" }));
    expect(screen.queryByRole("group", { name: "Decision 1" })).toBeNull();
    expect(screen.getByRole("status", { name: "This rule says" })).toHaveTextContent("Grocy · any label → Do not print");
  });

  it("at most four decisions can be added", async () => {
    await open("/settings/rules/grocy/new");
    const add = screen.getByRole("button", { name: "Add decision" });
    await userEvent.click(add);
    await userEvent.click(add);
    await userEvent.click(add);
    expect(screen.getAllByRole("group", { name: /^Decision \d$/ })).toHaveLength(4);
    expect(add).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Remove decision 4" }));
    expect(add).toBeEnabled();
  });

  it("a page printer needs a sheet type, a tape printer does not", async () => {
    const { calls } = await open("/settings/rules/grocy/new");
    const card = decisionCard(1);
    await userEvent.click(within(card).getByRole("radio", { name: "Print now" }));
    expect(within(card).queryByRole("button", { name: /Sheet type$/ })).toBeNull();
    await choose(card, "Printer", "Office laser");
    expect(within(card).getByText("Choose a sheet type. Office laser prints onto sheets.")).toBeVisible();
    expect(saveButton()).toBeDisabled();
    await choose(card, "Sheet type", "Example Labels L4736REV-25");
    expect(saveButton()).toBeEnabled();
    await choose(card, "Printer", "Workshop PT-P750W");
    expect(within(card).queryByRole("button", { name: /Sheet type$/ })).toBeNull();
    await userEvent.click(saveButton());
    await waitFor(() => expect(sent(calls, "POST", "/grocy/rules")).toBeDefined());
    // A tape printer carries no sheet type.
    expect(sent(calls, "POST", "/grocy/rules")!.rule.outcome.decisions[0]).toMatchObject({ target: "print_now", printer: "workshop-pt", sheet_type: null });
  });

  it("copies are stepped and sent", async () => {
    const { calls } = await open("/settings/rules/grocy/new");
    await userEvent.click(within(decisionCard(1)).getByRole("button", { name: "More copies" }));
    await userEvent.click(saveButton());
    await waitFor(() => expect(sent(calls, "POST", "/grocy/rules")).toBeDefined());
    expect(sent(calls, "POST", "/grocy/rules")!.rule.outcome.decisions[0].copies).toBe(2);
  });
});

describe("the rule editor: saving", () => {
  it("creates a rule with the version and goes back to the list", async () => {
    const { calls, router } = await open("/settings/rules/grocy/new");
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "Stock");
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Stock entry" }));
    await userEvent.click(saveButton());
    await waitFor(() => expect(sent(calls, "POST", "/grocy/rules")).toBeDefined());
    expect(sent(calls, "POST", "/grocy/rules")).toEqual({
      version: 3,
      rule: {
        name: "Stock",
        enabled: true,
        conditions: [{ property: "label_type", op: "is", value: "stock_entry" }],
        outcome: { kind: "print", decisions: [{ target: "inbox", printer: null, sheet_type: null, layout: null, cut: "printer_default", copies: 1 }] },
      },
    });
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/rules"));
  });

  it("changes an existing rule and sends the fields of the rule with the version", async () => {
    const { calls } = await open(`/settings/rules/grocy/${RULE_IDS.skip}`);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Rule: Skip test labels");
    expect(screen.getByRole("radio", { name: "Do not print" })).toBeChecked();
    const name = screen.getByRole("textbox", { name: "Name (optional)" });
    await userEvent.clear(name);
    await userEvent.type(name, "Skip tests");
    await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
    await waitFor(() => expect(sent(calls, "PATCH", `/rules/${RULE_IDS.skip}`)).toBeDefined());
    const patch = sent(calls, "PATCH", `/rules/${RULE_IDS.skip}`)!;
    expect(patch.version).toBe(3);
    expect(patch.rule).toMatchObject({ name: "Skip tests", outcome: { kind: "skip" } });
  });

  it("a rule that is not there is not found", async () => {
    await open("/settings/rules/grocy/40000000-0000-4000-8000-000000000009");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
  });

  it("409 rules_changed offers a reload and keeps the draft", async () => {
    const { state, calls } = await open("/settings/rules/grocy/new");
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), "My rule");
    state.version = 8;
    await userEvent.click(saveButton());
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The rules changed. Reload.");
    expect(screen.getByRole("textbox", { name: "Name (optional)" })).toHaveValue("My rule");
    const before = calls.filter((c) => c.method === "GET" && c.path === "/api/v1/print-rules").length;
    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "GET" && c.path === "/api/v1/print-rules").length).toBeGreaterThan(before));
    // After the reload the next save carries the new version.
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    await userEvent.click(saveButton());
    await waitFor(() => expect(sent(calls, "POST", "/grocy/rules")!.version).toBe(8));
  });

  it("a field error of the server appears at its field", async () => {
    const { calls } = await open("/settings/rules/grocy/new", {}, {
      "POST /api/v1/print-rules/grocy/rules": () => respond(422, apiErrorBody("unknown_printer", "A decision names a printer that does not exist.", { field: "rule.outcome.decisions[0].printer" })),
    });
    await userEvent.click(within(decisionCard(1)).getByRole("radio", { name: "Print now" }));
    await userEvent.click(saveButton());
    expect(await within(decisionCard(1)).findByText("This printer does not exist any more. Choose another one.")).toBeVisible();
    expect(calls.some((c) => c.method === "POST")).toBe(true);
  });

  it("a refusal for a field with no control (the target, the cut, the decision) is said in the decision card", async () => {
    await open("/settings/rules/grocy/new", {}, {
      "POST /api/v1/print-rules/grocy/rules": () => respond(422, apiErrorBody("invalid_request", "Bad decision.", { field: "rule.outcome.decisions[0].cut" })),
    });
    await userEvent.click(saveButton());
    expect(await within(decisionCard(1)).findByRole("alert")).toHaveTextContent("The server did not accept this. Check the field and try again.");
  });

  it("every refusal for a field with no control is said, not only the first", async () => {
    await open("/settings/rules/grocy/new", {}, {
      "POST /api/v1/print-rules/grocy/rules": () =>
        respond(422, apiErrorBody("invalid_request", "Bad decision.", { errors: ["rule.outcome.decisions[0].cut", "rule.outcome.decisions[0].target"] })),
    });
    await userEvent.click(saveButton());
    await within(decisionCard(1)).findAllByRole("alert");
    expect(within(decisionCard(1)).getAllByRole("alert")).toHaveLength(2);
  });

  it("a condition the server refuses shows the server's reason", async () => {
    const reason = "This property is never blank, so is_not_set never matches.";
    await open("/settings/rules/grocy/new", {}, {
      "POST /api/v1/print-rules/grocy/rules": () => respond(422, apiErrorBody("invalid_request", reason, { field: "rule.conditions[0]" })),
    });
    await userEvent.click(screen.getByRole("button", { name: "Add condition" }));
    await userEvent.click(within(condition(1)).getByRole("radio", { name: "Stock entry" }));
    await userEvent.click(saveButton());
    expect(await within(condition(1)).findByText(`The server did not accept this condition: ${reason}`)).toBeVisible();
  });

  it("a rule deleted elsewhere cannot be saved after the reload says so", async () => {
    const { state, calls } = await open(`/settings/rules/grocy/${RULE_IDS.skip}`);
    const name = screen.getByRole("textbox", { name: "Name (optional)" });
    await userEvent.type(name, " edited");
    state.rules = state.rules.filter((r) => r.id !== RULE_IDS.skip);
    state.version = 9;
    await userEvent.click(saveButton());
    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    expect(await screen.findByText(/This rule was deleted elsewhere/)).toBeVisible();
    expect(saveButton()).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Delete rule" })).toBeNull();
    // Nothing more is sent to a rule that is not there.
    expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(1);
  });

  it("deleting a rule asks first and sends the version", async () => {
    const { calls, router } = await open(`/settings/rules/grocy/${RULE_IDS.hidden}`);
    await userEvent.click(screen.getByRole("button", { name: "Delete rule" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete rule" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    expect(calls.find((c) => c.method === "DELETE")!.path).toBe(`/api/v1/print-rules/grocy/rules/${RULE_IDS.hidden}`);
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/rules"));
  });

  it("the unsaved guard fires when leaving an edited rule for another rule", async () => {
    const { router } = await open(`/settings/rules/grocy/${RULE_IDS.skip}`);
    await userEvent.type(screen.getByRole("textbox", { name: "Name (optional)" }), " edited");
    void router.navigate({ to: "/settings/rules/$integration/$rule", params: { integration: "grocy", rule: RULE_IDS.stock } });
    const dialog = await screen.findByRole("alertdialog", { name: "Leave without saving?" });
    // Keep editing stays on the edited rule with the edit in place.
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep editing" }));
    expect(router.state.location.pathname).toBe(`/settings/rules/grocy/${RULE_IDS.skip}`);
    expect(screen.getByRole("textbox", { name: "Name (optional)" })).toHaveValue("Skip test labels edited");
  });

  it("an unknown integration is not found", async () => {
    await open("/settings/rules/nope/new");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
  });
});
