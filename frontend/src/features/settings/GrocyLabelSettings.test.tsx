// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { apiErrorBody, mockApi, respond, SHEET_TYPE, settingsList } from "../test-api";
import { CALL_IDS, fakeRules, type DecisionFixture, type FakeRulesState, webhookCall } from "./rules/testkit";

afterEach(() => vi.unstubAllGlobals());
// Several React Aria selects are opened per test; the 5 s default left no margin under coverage.
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const ARCHIVED_TYPE = { ...SHEET_TYPE, key: "OLD-TYPE", vendor: "Old", product_codes: ["OLD-1"], archived_at: "2026-11-02T08:00:00Z" };
const lastBody = (calls: { method: string; path: string; body: string | undefined }[], method: string, path: string) => {
  const call = [...calls].reverse().find((c) => c.method === method && c.path === path);
  return call?.body ? (JSON.parse(call.body) as Record<string, unknown>) : undefined;
};

const open = async (seed: Partial<FakeRulesState> = {}, over: Record<string, unknown> = {}) => {
  const fake = fakeRules(seed);
  const api = mockApi({
    ...fake.routes,
    "GET /api/v1/settings": settingsList(),
    "GET /api/v1/admin/api-keys": [],
    "GET /api/v1/sheet-types": [SHEET_TYPE, ARCHIVED_TYPE],
    "GET /api/v1/admin/webhook-calls": [
      webhookCall(CALL_IDS.parked),
      webhookCall(CALL_IDS.printed, { outcome: "printed", received_at: "2026-12-12T17:38:00Z" }),
      webhookCall(CALL_IDS.rejected, { outcome: "rejected", http_status: 401, reason: "Key not valid", received_at: "2026-12-12T17:30:00Z" }),
    ],
    ...over,
  });
  const app = await renderApp({ path: "/settings/integrations/grocy/labels" });
  await screen.findByRole("group", { name: "Grocy labels" });
  const defaults = await screen.findByRole("region", { name: "Default" });
  return { ...fake, ...api, ...app, defaults };
};
const saveButton = () => screen.getByRole("button", { name: "Save" });
const printNow = async () => userEvent.click(await screen.findByRole("radio", { name: "Print now" }));
const pickPrinter = async (name: string) => {
  await userEvent.click(screen.getByRole("button", { name: /Printer$/ }));
  await userEvent.click(await screen.findByRole("option", { name }));
};

describe("the Grocy Labels tab", () => {
  it("shows the switch, the default, the read-only rules, the config lines and the last calls", async () => {
    await open();
    expect(screen.getByRole("switch", { name: "Print Grocy's labels" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "Print in the inbox" })).toBeChecked();
    expect(screen.getByRole("button", { name: /Layout$/ })).toHaveTextContent("QR code, code and title");
    const rules = await screen.findByRole("list", { name: "Rules for Grocy" });
    const items = within(rules).getAllByRole("listitem");
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent("label type is stock entry");
    expect(items[0]).toHaveTextContent("Migrated from Grocy label settings");
    expect(items[2]).toHaveTextContent("Skip test labels");
    expect(items[3]).toHaveTextContent("Never reached");
    // Read only: no control inside the summary.
    expect(within(rules).queryByRole("button")).toBeNull();
    expect(screen.getByRole("note")).toHaveTextContent("Your earlier settings were moved.");
    expect(screen.getByRole("region", { name: "Lines for Grocy's config.php" })).toBeVisible();
    const calls = within(await screen.findByRole("list", { name: "Last calls" })).getAllByRole("listitem");
    expect(calls).toHaveLength(3);
    expect(calls[0]).toHaveTextContent("Waiting in the inbox");
    expect(screen.getByRole("link", { name: "Open the call log" })).toHaveAttribute("href", "/settings/webhook-log");
  });

  it("the rule summary links to the rules page", async () => {
    await open();
    expect(await screen.findByRole("link", { name: "Edit rules" })).toHaveAttribute("href", "/settings/rules?integration=grocy");
  });

  it("Grocy tab saves the default with its version", async () => {
    const { calls } = await open();
    expect(saveButton()).toBeDisabled();
    await printNow();
    await pickPrinter("Workshop PT-P750W");
    await userEvent.click(screen.getByRole("button", { name: "More copies" }));
    await userEvent.click(saveButton());
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/print-rules/grocy/default")).toBeDefined());
    expect(lastBody(calls, "PUT", "/api/v1/print-rules/grocy/default")).toEqual({
      version: 3,
      decision: { target: "print_now", printer: "workshop-pt", sheet_type: null, layout: { kind: "content_type", content_type: "qr_two_lines" }, cut: "printer_default", copies: 2 },
    });
    expect(await screen.findByText("Saved")).toBeVisible();
    // A default alone touches no setting.
    expect(calls.some((c) => c.method === "PUT" && c.path === "/api/v1/settings")).toBe(false);
  });

  it("keeps Save outside the Default panel, so its sticky bar spans the switch above and the default below", async () => {
    const { defaults } = await open();
    // A sticky bar holds to the bottom of the view only while its parent is in view: inside the Default panel it was out of reach
    // at the top of a short page (390 x 500, keyboard up) after the switch was toggled. e2e/integration-settings.spec.ts shows it.
    expect(within(defaults).queryByRole("button", { name: "Save" })).toBeNull();
    expect(saveButton()).toBeVisible();
  });

  it("the page printer shows the sheet type field and a tape printer hides it", async () => {
    await open();
    await printNow();
    expect(screen.queryByRole("button", { name: /Sheet type$/ })).toBeNull();
    await pickPrinter("Office laser");
    const field = await screen.findByRole("button", { name: /Sheet type$/ });
    // Save waits for a type: a page printer without one is refused by the hub.
    expect(saveButton()).toBeDisabled();
    expect(screen.getByText("Choose a sheet type for this page printer.")).toBeVisible();
    await userEvent.click(field);
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(1); // the archived type is not offered
    await userEvent.click(options[0]!);
    expect(saveButton()).toBeEnabled();
    await pickPrinter("Workshop PT-P750W");
    expect(screen.queryByRole("button", { name: /Sheet type$/ })).toBeNull();
  });

  it("an archived stored sheet type shows the warning", async () => {
    const stored: DecisionFixture = { target: "print_now", printer: "office-laser", sheet_type: ARCHIVED_TYPE.key, layout: { kind: "content_type", content_type: "qr_two_lines" }, cut: "printer_default", copies: 1 };
    await open({ default: stored });
    const field = await screen.findByRole("button", { name: /Sheet type$/ });
    expect(field).toHaveTextContent(ARCHIVED_TYPE.key);
    expect(field).toHaveAccessibleDescription(/archived or no longer exists/);
  });

  it("saves the switch and the default together and never sends the old per-type keys", async () => {
    const { calls } = await open({}, { "PUT /api/v1/settings": settingsList({ "integrations.grocy.label.enabled": { value: true } }) });
    await userEvent.click(screen.getByRole("switch", { name: "Print Grocy's labels" }));
    await printNow();
    await userEvent.click(saveButton());
    await waitFor(() => expect(lastBody(calls, "PUT", "/api/v1/print-rules/grocy/default")).toBeDefined());
    expect(lastBody(calls, "PUT", "/api/v1/settings")).toEqual({ values: { "integrations.grocy.label.enabled": true } });
    const sent = calls.filter((c) => c.method === "PUT" && c.path === "/api/v1/settings").map((c) => c.body ?? "").join("");
    expect(sent).not.toMatch(/label\.(printer|sheet_type|content_type|product|stock_entry|chore|battery|recipe)/);
    expect(await screen.findByText("Saved")).toBeVisible();
  });

  it("the old per-type table is gone", async () => {
    await open();
    for (const name of ["Product", "Stock entry", "Chore", "Battery", "Recipe"]) expect(screen.queryByRole("group", { name })).toBeNull();
    expect(screen.queryByRole("button", { name: /Default printer$/ })).toBeNull();
  });

  it("a default saved against old rules asks for a reload", async () => {
    const { state } = await open();
    state.version = 9;
    await printNow();
    await userEvent.click(saveButton());
    expect(await screen.findByText("The rules changed. Reload.")).toBeVisible();
  });

  it("a failed save of the switch shows the server error and keeps the edit", async () => {
    await open({}, { "PUT /api/v1/settings": respond(422, apiErrorBody("validation_error", "integrations.grocy.label.enabled: not allowed")) });
    await userEvent.click(screen.getByRole("switch", { name: "Print Grocy's labels" }));
    await userEvent.click(saveButton());
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByText("Saved")).toBeNull();
    expect(screen.getByRole("switch", { name: "Print Grocy's labels" })).toBeChecked();
    expect(saveButton()).toBeEnabled();
  });

  it("keeps the switch and the config lines when the rules cannot be loaded", async () => {
    await open({}, { "GET /api/v1/print-rules": respond(500, { detail: "boom" }) }).catch(() => undefined);
    expect(await screen.findByRole("switch", { name: "Print Grocy's labels" }, { timeout: 10_000 })).toBeVisible();
    expect(await screen.findByText("The rules could not be loaded.", undefined, { timeout: 10_000 })).toBeVisible();
    expect(screen.getByRole("region", { name: "Lines for Grocy's config.php" })).toBeVisible();
  });
});

describe("the config.php lines (moved from the P2 tab, not weakened)", () => {
  it("warns that Grocy cannot reach a localhost public URL", async () => {
    await open({}, { "GET /api/v1/settings": settingsList({ "general.public_url": { value: "http://localhost:8000", is_set: true, locked: true } }) });
    expect(
      screen.getByText(
        "This address points to the hub's own machine (localhost), which Grocy's server cannot reach. Replace the part before /api/v1/ with an address Grocy reaches: the hub's address in your network, or its container name when both run in the same Docker network.",
      ),
    ).toBeVisible();
  });

  it("has no localhost warning for a public URL Grocy can reach", async () => {
    await open();
    expect(screen.queryByText(/points to the hub's own machine/)).toBeNull();
  });

  it("the copy button copies the block", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await open();
    expect(screen.getByLabelText("Lines for Grocy's config.php")).toHaveTextContent("Setting('LABEL_PRINTER_WEBHOOK', 'https://hub.example.invalid/api/v1/webhook/grocy/label?token=<print-key>');");
    await userEvent.click(screen.getByRole("button", { name: "Copy lines" }));
    expect(writeText).toHaveBeenCalledWith(
      [
        "Setting('FEATURE_FLAG_LABEL_PRINTER', true);",
        "Setting('LABEL_PRINTER_WEBHOOK', 'https://hub.example.invalid/api/v1/webhook/grocy/label?token=<print-key>');",
        "Setting('LABEL_PRINTER_RUN_SERVER', true);",
        "Setting('LABEL_PRINTER_HOOK_JSON', true);",
      ].join("\n"),
    );
    expect(await screen.findByText("Copied")).toBeVisible();
  });

  it("says so when the block cannot be copied", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) }, configurable: true });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Copy lines" }));
    expect(await screen.findByText(/Copy failed/)).toBeVisible();
  });

  it("the key advice names the Grocy user exposure and links to the keys", async () => {
    await open();
    expect(
      screen.getByText(
        "Use a key with the print scope, restricted to the label printer. Grocy writes the address with the key to its own log, and shows it to the Grocy user when the hub refuses a label or does not answer within 2 seconds.",
      ),
    ).toBeVisible();
    expect(within(screen.getByRole("group", { name: "In Grocy's config.php" })).getByRole("link", { name: "Access and keys" })).toHaveAttribute("href", "/settings/access");
  });
});
