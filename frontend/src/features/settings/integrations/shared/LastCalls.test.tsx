// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mockApi } from "../../../test-api";
import { CALL_IDS, webhookCall } from "../../rules/testkit";
import { renderShared } from "./harness";
import { LastCalls } from "./LastCalls";

const ID = (n: number) => `30000000-0000-4000-8000-00000000000${n}`;

describe("LastCalls", () => {
  it("lists the last five calls of an integration", async () => {
    const six = Array.from({ length: 6 }, (_, i) => webhookCall(ID(i), { outcome: "printed", received_at: `2026-12-12T17:3${i}:00Z` }));
    const { calls } = mockApi({ "GET /api/v1/admin/webhook-calls": six });
    await renderShared(<LastCalls rich integration="kept" empty="No calls yet." />);
    const list = await screen.findByRole("list", { name: "Last calls" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(5);
    expect(calls[0]!.search).toBe("?integration=kept&limit=5");
    expect(screen.getByRole("link", { name: "Open the call log" })).toHaveAttribute("href", "/settings/webhook-log");
    expect(screen.getByRole("region", { name: "Last calls" })).toHaveAttribute("aria-labelledby", "kept-calls-heading");
  });

  it("words a test call, a refusal of the signature and a call that parked", async () => {
    mockApi({
      "GET /api/v1/admin/webhook-calls": [
        webhookCall(ID(1), { outcome: "test", http_status: 200, reason: null }),
        webhookCall(ID(2), { outcome: "refused", http_status: 401, reason: "timestamp_stale" }),
        webhookCall(CALL_IDS.parked),
      ],
    });
    await renderShared(<LastCalls rich integration="kept" empty="No calls yet." />);
    const items = within(await screen.findByRole("list", { name: "Last calls" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Test");
    expect(items[0]).toHaveTextContent("answered 200, nothing printed");
    expect(items[1]).toHaveTextContent("Refused");
    expect(items[1]).toHaveTextContent("The signature is too old or too new. Check that both clocks are right.");
    expect(items[2]).toHaveTextContent("Waiting in the inbox");
  });

  it("a Kept call with an unknown code gets the generic sentence, never the code", async () => {
    mockApi({ "GET /api/v1/admin/webhook-calls": [webhookCall(ID(1), { outcome: "rejected", http_status: 500, reason: "some_new_code" })] });
    await renderShared(<LastCalls rich integration="kept" empty="No calls yet." />);
    const item = within(await screen.findByRole("list", { name: "Last calls" })).getAllByRole("listitem")[0]!;
    expect(item).toHaveTextContent("This label was not handled. Open the call log for details.");
    expect(item).not.toHaveTextContent("some_new_code");
  });

  it("Grocy shows a code-shaped reason as the hub wrote it, without Kept words", async () => {
    mockApi({ "GET /api/v1/admin/webhook-calls": [webhookCall(ID(1), { outcome: "rejected", http_status: 415, reason: "json_required" })] });
    await renderShared(<LastCalls integration="grocy" empty="No calls yet." />);
    const item = within(await screen.findByRole("list", { name: "Last calls" })).getAllByRole("listitem")[0]!;
    expect(item).toHaveTextContent("json_required");
    expect(item).not.toHaveTextContent("Kept");
  });

  it("Grocy keeps the words it always had: a refusal is idle and its reason is the hub's own text", async () => {
    mockApi({
      "GET /api/v1/admin/webhook-calls": [
        webhookCall(ID(1), { outcome: "refused", http_status: 401, reason: "timestamp_stale" }),
        webhookCall(ID(2), { outcome: "mixed" }),
        webhookCall(ID(3), { outcome: "rejected", http_status: 401, reason: "Key not valid" }),
      ],
    });
    await renderShared(<LastCalls integration="grocy" empty="No calls yet." />);
    const items = within(await screen.findByRole("list", { name: "Last calls" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("refused");
    expect(items[0]).toHaveTextContent("timestamp_stale");
    expect(items[0]).not.toHaveTextContent("too old");
    expect(items[1]).toHaveTextContent("mixed");
    expect(items[2]).toHaveTextContent("Rejected");
    expect(items[2]).toHaveTextContent("Key not valid");
    expect(items[0]!.querySelector("svg")).toHaveAttribute("class", expect.stringContaining("text-ink-3"));
    expect(items[2]!.querySelector("svg")).toHaveAttribute("class", expect.stringContaining("text-bad"));
  });

  it("shows the caller's sentence when there is no call", async () => {
    mockApi({ "GET /api/v1/admin/webhook-calls": [] });
    await renderShared(<LastCalls integration="kept" empty="No calls yet. Deliveries from Kept are listed here." />);
    expect(await screen.findByText("No calls yet. Deliveries from Kept are listed here.")).toBeVisible();
  });
});
