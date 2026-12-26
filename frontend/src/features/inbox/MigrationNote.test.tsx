// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { mockApi, respond, seedCart } from "../test-api";
import { resetMigrationForTests } from "./migrate";

vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const lines = [
  { app: "snipeit", id: "42", name: "Cordless drill", content_type: "qr_two_lines", copies: 1 },
  { app: "grocy", id: "7", name: "Flour", content_type: "qr_two_lines", copies: 3 },
];
const ok = (index: number) => ({ index, item_id: `i${index}`, outcome: "parked", duplicate: false, snapshot_complete: true });
const no = (index: number, reason: string) => ({ index, item_id: null, outcome: "refused", duplicate: false, snapshot_complete: null, reason });
const importCalls = (calls: { method: string; path: string }[]) => calls.filter((c) => c.method === "POST" && c.path === "/api/v1/inbox/import");

beforeEach(() => {
  seedCart();
  resetMigrationForTests();
  localStorage.setItem("lph.cart", JSON.stringify(lines));
});
afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  resetMigrationForTests();
});

describe("moving the local cart", () => {
  it("a read-only session may import (M15): the cart moves on the first load", async () => {
    const { calls } = mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [ok(0), ok(1)] } });
    await renderApp({ path: "/inbox", session: { ...SIGNED_IN, scope: "read" } });
    await waitFor(() => expect(localStorage.getItem("lph.cart")).toBeNull());
    expect(importCalls(calls)).toHaveLength(1);
    expect(screen.queryByText(/could not be moved yet/)).toBeNull();
  });

  it("names the refused line and why, keeps it, and waits for the user before it tries again", async () => {
    const { calls } = mockApi({
      "POST /api/v1/inbox/import": () => respond(409, { detail: { error_code: "inbox_full", error_message: "full", error_detail: { revision: 3, results: [ok(0), no(1, "inbox_full")] } } }),
    });
    const { router } = await renderApp({ path: "/inbox" });
    expect(await screen.findByText("1 item from this browser could not be moved yet")).toBeVisible();
    expect(screen.getByText("Flour")).toBeVisible();
    expect(screen.getByText("The print inbox is full.")).toBeVisible();
    expect(JSON.parse(localStorage.getItem("lph.cart") ?? "[]")).toEqual([lines[1]]);
    // Another route change and a render later: still one request.
    await act(async () => {
      await router.navigate({ to: "/jobs" });
    });
    await act(async () => {
      await router.navigate({ to: "/inbox" });
    });
    expect(importCalls(calls)).toHaveLength(1);
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(importCalls(calls)).toHaveLength(2));
  });

  it("a refusal with no reason, or a reason from a newer hub, is never blank", async () => {
    mockApi({
      "POST /api/v1/inbox/import": () => ({ revision: 3, results: [no(0, "something_new"), { index: 1, item_id: null, outcome: "refused", duplicate: false, snapshot_complete: null }] }),
    });
    await renderApp({ path: "/inbox" });
    await screen.findByText("2 items from this browser could not be moved yet");
    expect(screen.getAllByText("The hub did not take this item.")).toHaveLength(2);
  });

  it("an ambiguous code is named as such, not as a missing item", async () => {
    mockApi({ "POST /api/v1/inbox/import": () => ({ revision: 3, results: [ok(0), no(1, "app-lookup-ambiguous")] }) });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText(/Several entries in the app have this code/)).toBeVisible();
    expect(screen.queryByText("The app has no such item any more.")).toBeNull();
  });

  it("a line over the key's share of the inbox is named as such", async () => {
    mockApi({
      "POST /api/v1/inbox/import": () => respond(409, { detail: { error_code: "inbox_key_limit_reached", error_message: "share", error_detail: { revision: 3, results: [ok(0), no(1, "inbox_key_limit_reached")] } } }),
    });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("This API key has used its share of the print inbox.")).toBeVisible();
  });

  it("a failed request says so and keeps every line", async () => {
    mockApi({ "POST /api/v1/inbox/import": () => respond(403, { detail: { error_code: "forbidden", error_message: "no" } }) });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText("2 items from this browser could not be moved yet")).toBeVisible();
    expect(screen.getByText("This key may not change the print inbox.")).toBeVisible();
    expect(JSON.parse(localStorage.getItem("lph.cart") ?? "[]")).toEqual(lines);
  });

  it("Discard these items gives the lines up on purpose and hides the note", async () => {
    mockApi({ "POST /api/v1/inbox/import": () => respond(422, { detail: { error_code: "invalid_request", error_message: "bad" } }) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Discard these items" }));
    expect(screen.queryByText(/could not be moved yet/)).toBeNull();
    expect(localStorage.getItem("lph.cart")).toBeNull();
    expect(localStorage.getItem("lph.cart.migrated")).not.toBeNull();
  });
});
