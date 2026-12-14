// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, mockApi, respond } from "../../test-api";
import { CALL_IDS, fakeRules, RULE_IDS, testerResult, webhookCall } from "./testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const STORED_PAYLOAD = { grocycode: "grcy:c:9:abcdef", product: "Clean the coffee machine" };

const open = async (over: Record<string, unknown> = {}) => {
  const fake = fakeRules();
  const api = mockApi({
    ...fake.routes,
    "POST /api/v1/print-rules/test": testerResult(),
    "GET /api/v1/admin/webhook-calls": [webhookCall(CALL_IDS.parked), webhookCall(CALL_IDS.rejected, { outcome: "rejected", http_status: 401, reason: "Key not valid" }), webhookCall(CALL_IDS.printed, { outcome: "printed", received_at: "2026-12-12T17:38:00Z" })],
    [`GET /api/v1/admin/webhook-calls/${CALL_IDS.parked}`]: { ...webhookCall(CALL_IDS.parked), payload: STORED_PAYLOAD },
    ...over,
  });
  const app = await renderApp({ path: "/settings/rules/test" });
  await screen.findByRole("heading", { level: 2, name: "Test rules" });
  return { ...fake, ...api, ...app };
};
const lastTest = (calls: { method: string; path: string; body: string | undefined }[]) => calls.filter((c) => c.method === "POST" && c.path === "/api/v1/print-rules/test").at(-1);
const run = async () => userEvent.click(await screen.findByRole("button", { name: "Run test" }));
const result = () => screen.findByRole("region", { name: "Result" });

describe("the rule tester", () => {
  it("sample values form comes from the property definitions", async () => {
    const { calls } = await open();
    const form = await screen.findByRole("group", { name: "Sample values" });
    // One field per property of the integration, named as the rules page names them.
    expect(await within(form).findByRole("button", { name: /Label type/ })).toBeVisible();
    expect(within(form).getByRole("textbox", { name: "Name" })).toBeVisible();
    expect(within(form).getByRole("textbox", { name: "Grocy ID" })).toBeVisible();
    expect(within(form).getByRole("button", { name: /Gift/ })).toBeVisible();
    await userEvent.click(within(form).getByRole("button", { name: /Label type/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Stock entry" }));
    await userEvent.type(within(form).getByRole("textbox", { name: "Name" }), "Wheat flour 1 kg");
    await userEvent.type(within(form).getByRole("textbox", { name: "Grocy ID" }), "5");
    await run();
    await result();
    expect(JSON.parse(lastTest(calls)!.body!)).toEqual({ integration: "grocy", properties: { label_type: "stock_entry", name: "Wheat flour 1 kg", entity_id: 5 } });
  });

  it("paste payload runs the server extraction (no client extraction)", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Paste payload" }));
    await userEvent.click(screen.getByRole("textbox", { name: "Payload" }));
    await userEvent.paste('{"grocycode":"grcy:s:5:5f1c9e","product":"Wheat flour 1 kg"}');
    await run();
    await result();
    // The parsed body goes to the server as structured JSON; reading its values is the server's job.
    expect(JSON.parse(lastTest(calls)!.body!)).toEqual({ integration: "grocy", payload: { grocycode: "grcy:s:5:5f1c9e", product: "Wheat flour 1 kg" } });
    expect(Object.keys(JSON.parse(lastTest(calls)!.body!))).toEqual(["integration", "payload"]);
    expect(screen.getByText("What the hub read from the call")).toBeVisible();
  });

  it("broken JSON shows the error at the field and sends no request", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Paste payload" }));
    await userEvent.click(screen.getByRole("textbox", { name: "Payload" }));
    await userEvent.paste("{ not json");
    await run();
    const field = screen.getByRole("textbox", { name: "Payload" });
    await waitFor(() => expect(field).toHaveAccessibleDescription(/This is not valid JSON/));
    expect(field).toBeInvalid();
    expect(lastTest(calls)).toBeUndefined();
    expect(screen.queryByRole("region", { name: "Result" })).toBeNull();
  });

  it("pasted text cannot change the request: an injected integration is a parse error", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "Paste payload" }));
    await userEvent.click(screen.getByRole("textbox", { name: "Payload" }));
    await userEvent.paste('1,"integration":"other"');
    await run();
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Payload" })).toBeInvalid());
    expect(lastTest(calls)).toBeUndefined();
  });

  it("shows the API's refusal of a valid pasted payload at the field", async () => {
    await open({ "POST /api/v1/print-rules/test": respond(413, apiErrorBody("body_too_large", "The body is larger than 64 KiB.")) });
    await userEvent.click(await screen.findByRole("radio", { name: "Paste payload" }));
    await userEvent.click(screen.getByRole("textbox", { name: "Payload" }));
    await userEvent.paste('{"a":1}');
    await run();
    const field = screen.getByRole("textbox", { name: "Payload" });
    await waitFor(() => expect(field).toHaveAccessibleDescription(/larger than 64 KiB/));
    expect(field).toBeInvalid();
  });

  it("shows the first failing condition per rule and the winner", async () => {
    await open();
    await run();
    const res = await result();
    const rows = within(within(res).getByRole("list", { name: "Rules, in order" })).getAllByRole("listitem");
    expect(rows).toHaveLength(5); // four rules and "Otherwise"
    expect(rows[0]).toHaveTextContent("Wins");
    expect(rows[0]).toHaveTextContent("Label type is stock entry: yes");
    expect(rows[1]).toHaveTextContent("Does not fit");
    expect(rows[1]).toHaveTextContent("Label type is one of chore, battery: it is stock entry");
    expect(rows[2]).toHaveTextContent("Name contains test: “Wheat flour 1 kg” does not");
    expect(rows[3]).toHaveTextContent("Never reached");
    expect(rows[4]).toHaveTextContent("Otherwise");
    expect(rows[4]).toHaveTextContent("Not used: a rule fits.");
    expect(within(res).getByText("Nothing was printed or stored")).toBeVisible();
    expect(within(res).getByText(/The label takes the next free cell/)).toBeVisible();
    expect(within(res).getByText("Rule 4 is never reached.")).toBeVisible();
  });

  it("warns about a rule whose stored condition cannot be evaluated", async () => {
    await open({ "POST /api/v1/print-rules/test": testerResult({ warnings: [{ code: "rule_unevaluable", rule_id: RULE_IDS.chore }] }) });
    await run();
    const res = await result();
    expect(within(res).getByText("Rule 2 has a condition its property no longer supports, so it is skipped.")).toBeVisible();
  });

  it("renders the skip result", async () => {
    await open({
      "POST /api/v1/print-rules/test": testerResult({
        outcome: "skip",
        decisions: [],
        winner: { kind: "rule", rule_id: RULE_IDS.skip },
        warnings: [],
        rules: testerResult().rules.map((r) => (r.id === RULE_IDS.skip ? { ...r, matched: true, first_failing: null } : r)),
      }),
    });
    await run();
    const res = await result();
    expect(within(res).getByText("Do not print.")).toBeVisible();
    expect(within(res).getByText(/The label is not stored and not printed/)).toBeVisible();
    expect(within(res).queryByText(/The label takes the next free cell/)).toBeNull();
  });

  it("an unmatched label falls to the default and says so", async () => {
    await open({
      "POST /api/v1/print-rules/test": testerResult({ winner: { kind: "default", rule_id: null }, rules: testerResult().rules.map((r) => ({ ...r, matched: false })), warnings: [] }),
    });
    await run();
    const res = await result();
    const last = within(within(res).getByRole("list", { name: "Rules, in order" })).getAllByRole("listitem").at(-1)!;
    expect(last).toHaveTextContent("Otherwise → the Grocy default");
    expect(last).toHaveTextContent("Wins");
  });

  it("payload text with markup renders as text", async () => {
    const markup = '<img src=x onerror="alert(1)">';
    await open({ "POST /api/v1/print-rules/test": testerResult({ properties: { label_type: "product", name: markup, entity_id: 1 } }) });
    await run();
    const res = await result();
    expect(within(res).getByText(markup)).toBeVisible();
    expect(res.querySelector("img")).toBeNull();
  });

  it("from call log lists recorded calls and fills the payload", async () => {
    const { calls } = await open();
    await userEvent.click(await screen.findByRole("radio", { name: "From call log" }));
    const list = await screen.findByRole("radiogroup", { name: "Recorded calls" });
    // A rejected call has no readable payload and is not listed.
    expect(within(list).getAllByRole("radio")).toHaveLength(2);
    expect(within(list).queryByText(/Rejected/)).toBeNull();
    await userEvent.click(within(list).getAllByRole("radio")[0]!);
    await run();
    await result();
    expect(JSON.parse(lastTest(calls)!.body!)).toEqual({ integration: "grocy", payload: STORED_PAYLOAD });
    expect(calls.some((c) => c.path === `/api/v1/admin/webhook-calls/${CALL_IDS.parked}`)).toBe(true);
  });

  it("never prints or stores: only the tester is called", async () => {
    const { calls } = await open();
    await run();
    await result();
    const writes = calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.path}`);
    expect(writes).toEqual(["POST /api/v1/print-rules/test"]);
  });
});
