// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { mockApi } from "../../test-api";
import { defaultRules, fakeRules, rule, RULE_IDS, type FakeRulesState } from "./testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const open = async (seed: Partial<FakeRulesState> = {}) => {
  const fake = fakeRules(seed);
  const api = mockApi(fake.routes);
  const app = await renderApp({ path: "/settings/rules" });
  const list = await screen.findByRole("list", { name: "Grocy rules" });
  return { ...fake, ...api, ...app, list };
};
const rowsOf = (list: HTMLElement) => within(list).getAllByRole("listitem");
const body = (calls: { method: string; path: string; body: string | undefined }[], method: string, suffix: string) => {
  const call = calls.filter((c) => c.method === method && c.path.endsWith(suffix)).at(-1);
  return call?.body ? (JSON.parse(call.body) as Record<string, unknown>) : undefined;
};

describe("the rules page, filtered", () => {
  const twoIntegrations = (path: string) => {
    const fake = fakeRules();
    const grocy = (fake.routes["GET /api/v1/print-rules"] as () => { integrations: Record<string, unknown>[]; layout_kinds: string[] })().integrations[0]!;
    mockApi({
      ...fake.routes,
      "GET /api/v1/print-rules": () => ({ integrations: [grocy, { ...grocy, integration: "spoolman", display_name: "Spoolman", rules: [] }], layout_kinds: ["content_type"] }),
    });
    return renderApp({ path });
  };

  it("shows every integration without a filter", async () => {
    await twoIntegrations("/settings/rules");
    expect(await screen.findByRole("group", { name: "Spoolman" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Grocy" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Show all integrations" })).toBeNull();
  });

  it("shows only the integration of the link, with a way back", async () => {
    await twoIntegrations("/settings/rules?integration=grocy");
    expect(await screen.findByRole("group", { name: "Grocy" })).toBeVisible();
    expect(screen.queryByRole("group", { name: "Spoolman" })).toBeNull();
    expect(screen.getByRole("link", { name: "Show all integrations" })).toHaveAttribute("href", "/settings/rules");
  });

  it("shows them all for an integration that is not there", async () => {
    await twoIntegrations("/settings/rules?integration=nothing");
    expect(await screen.findByRole("group", { name: "Spoolman" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Grocy" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Show all integrations" })).toBeNull();
  });
});

describe("the rules page", () => {
  it("groups per integration, default row last and not draggable", async () => {
    const { list } = await open();
    expect(screen.getByRole("heading", { level: 2, name: "Print rules" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Grocy" })).toBeVisible();
    expect(screen.getByText("4 rules")).toBeVisible();
    const rows = rowsOf(list);
    expect(rows).toHaveLength(5);
    // Only the grip drags: the text of a row stays selectable.
    rows.slice(0, 4).forEach((row) => {
      expect(row).not.toHaveAttribute("draggable", "true");
      expect(within(row).getByRole("img", { name: "Drag to reorder" })).toHaveAttribute("draggable", "true");
    });
    const last = rows[4]!;
    expect(last).toHaveTextContent(/^Otherwise/);
    expect(last).not.toHaveAttribute("draggable", "true");
    expect(within(last).queryByRole("img", { name: "Drag to reorder" })).toBeNull();
    expect(within(last).queryByRole("button", { name: /Move/ })).toBeNull();
    expect(within(last).getByRole("link", { name: "Edit the default" })).toHaveAttribute("href", "/settings/integrations/grocy/labels");
  });

  it("move buttons reorder and send the order with the version", async () => {
    const { list, calls } = await open();
    await userEvent.click(within(rowsOf(list)[0]!).getByRole("button", { name: "Move down" }));
    await waitFor(() => expect(body(calls, "PUT", "/grocy/order")).toBeDefined());
    expect(body(calls, "PUT", "/grocy/order")).toEqual({ version: 3, ids: [RULE_IDS.chore, RULE_IDS.stock, RULE_IDS.skip, RULE_IDS.hidden] });
    await waitFor(() => expect(rowsOf(list)[0]).toHaveTextContent("label type is one of"));
    // The first rule cannot move up, the last one cannot move down.
    expect(within(rowsOf(list)[0]!).getByRole("button", { name: "Move up" })).toBeDisabled();
    expect(within(rowsOf(list)[3]!).getByRole("button", { name: "Move down" })).toBeDisabled();
  });

  it("drag reorder sends the same order", async () => {
    const { list, calls } = await open();
    const rows = rowsOf(list);
    fireEvent.dragStart(within(rows[0]!).getByRole("img", { name: "Drag to reorder" }), { dataTransfer: { setData: vi.fn(), setDragImage: vi.fn(), effectAllowed: "" } });
    fireEvent.dragOver(rows[2]!, { dataTransfer: { dropEffect: "" } });
    fireEvent.drop(rows[2]!, { dataTransfer: {} });
    await waitFor(() => expect(body(calls, "PUT", "/grocy/order")).toBeDefined());
    expect(body(calls, "PUT", "/grocy/order")).toEqual({ version: 3, ids: [RULE_IDS.chore, RULE_IDS.skip, RULE_IDS.stock, RULE_IDS.hidden] });
  });

  it("the switch sends only the enabled flag with the version", async () => {
    const { list, calls } = await open();
    await userEvent.click(within(rowsOf(list)[1]!).getByRole("switch", { name: "Rule enabled" }));
    await waitFor(() => expect(body(calls, "PATCH", `/rules/${RULE_IDS.chore}`)).toBeDefined());
    expect(body(calls, "PATCH", `/rules/${RULE_IDS.chore}`)).toEqual({ version: 3, rule: { enabled: false } });
  });

  it("summary sentence for one and two decisions and for do not print", async () => {
    const two = rule("30000000-0000-4000-8000-000000000001", 4, {
      outcome: {
        kind: "print",
        decisions: [
          { target: "inbox", printer: null, sheet_type: null, layout: { kind: "content_type", content_type: "qr_only" }, cut: "printer_default", copies: 1 },
          { target: "print_now", printer: "workshop-pt", sheet_type: null, layout: null, cut: "printer_default", copies: 2 },
        ],
      },
    });
    const { list } = await open({ rules: [...defaultRules(), two] });
    const rows = rowsOf(list);
    expect(rows[0]).toHaveTextContent("Grocy · label type is stock entry → Print now on Office laser, sheet type Example Labels L4736REV-25, layout QR code, code, title and detail");
    expect(rows[2]).toHaveTextContent("Skip test labels");
    expect(rows[2]).toHaveTextContent("Grocy · name contains test and label type is product → Do not print");
    expect(rows[1]).toHaveTextContent("label type is one of chore, battery → Print in the inbox");
    // No conditions: any label; two decisions are joined with "and".
    expect(rows[4]).toHaveTextContent("Grocy · any label → Print in the inbox, layout QR code only and Print now on Workshop PT-P750W, 2 copies");
  });

  it("badges: migrated, never reached and do not print", async () => {
    const { list } = await open();
    const rows = rowsOf(list);
    expect(within(rows[0]!).getByText("Migrated from Grocy label settings")).toBeVisible();
    expect(within(rows[2]!).getByText("Do not print", { selector: "span" })).toBeVisible();
    expect(within(rows[3]!).getByText("Never reached")).toBeVisible();
  });

  it("upstream-like text in a rule name renders as text", async () => {
    const { list } = await open({ rules: [rule(RULE_IDS.stock, 0, { name: "<img src=x onerror=alert(1)> {{name}}" })] });
    expect(within(list).getByText("<img src=x onerror=alert(1)> {{name}}")).toBeVisible();
    expect(list.querySelector("img")).toBeNull();
  });

  it("a missing printer shows a warning, not a crash", async () => {
    const gone = rule(RULE_IDS.stock, 0, {
      outcome: { kind: "print", decisions: [{ target: "print_now", printer: "gone-printer", sheet_type: null, layout: null, cut: "printer_default", copies: 1 }] },
    });
    const { list } = await open({ rules: [gone] });
    const row = rowsOf(list)[0]!;
    expect(row).toHaveTextContent("Print now on gone-printer");
    expect(within(row).getByText("Printer not available")).toBeVisible();
  });

  it("a changed rule set offers a reload instead of overwriting", async () => {
    const { list, state, calls } = await open();
    state.version = 9;
    await userEvent.click(within(rowsOf(list)[0]!).getByRole("button", { name: "Move down" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The rules changed. Reload.");
    const before = calls.filter((c) => c.method === "GET" && c.path === "/api/v1/print-rules").length;
    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "GET" && c.path === "/api/v1/print-rules").length).toBeGreaterThan(before));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("a group with no rules says so and offers Add rule", async () => {
    const { list } = await open({ rules: [] });
    expect(screen.getByText("No rules")).toBeVisible();
    expect(rowsOf(list)).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Add rule" })).toHaveAttribute("href", "/settings/rules/grocy/new");
  });

  it("a non-admin does not get the rules", async () => {
    mockApi({});
    await renderApp({ path: "/settings/rules", session: { signed_in: true, scope: "print", source: "api-key", user: null, bootstrap: false, csrf_token: "c" } });
    expect(await screen.findByRole("heading", { name: "You need an admin key" })).toBeVisible();
  });
});
