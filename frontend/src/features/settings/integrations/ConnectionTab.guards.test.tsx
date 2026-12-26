// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../../test-api";

widenAppWaits();
vi.setConfig({ testTimeout: 30_000 });
afterEach(() => vi.unstubAllGlobals());

/** An invented secret, built when the test runs: nothing in the repository looks like a credential. */
const SECRET = ["tok", crypto.randomUUID()].join("-");
const SHOWN = "https://app.example.invalid";
const MOVED = "https://app-moved.example.invalid";

interface Case {
  id: string;
  app: string;
  secretKey: string;
  field: string;
  extra: Record<string, { value: string; is_set?: boolean }>;
}

const CASES: Case[] = [
  { id: "Kept token", app: "kept", secretKey: "integrations.kept.token", field: "Token", extra: {} },
  { id: "Snipe-IT API key", app: "snipeit", secretKey: "integrations.snipeit.api_key", field: "API key", extra: {} },
  { id: "Grocy API key", app: "grocy", secretKey: "integrations.grocy.api_key", field: "API key", extra: {} },
  { id: "Spoolman password", app: "spoolman", secretKey: "integrations.spoolman.password", field: "Password", extra: { "integrations.spoolman.auth_mode": { value: "basic" } } },
  { id: "Spoolman header value", app: "spoolman", secretKey: "integrations.spoolman.header_value", field: "Header value", extra: { "integrations.spoolman.auth_mode": { value: "header" } } },
];

const settings = (c: Case, url: string, locked = false, over: Parameters<typeof settingsList>[0] = {}) =>
  settingsList({ ...c.extra, [`integrations.${c.app}.url`]: { value: url, is_set: true, locked }, [c.secretKey]: { is_set: true }, ...over });

async function open(c: Case, read: () => unknown, extra: Record<string, unknown> = {}) {
  const testPath = `/api/v1/settings/integrations/${c.app}/test`;
  const mocked = mockApi({
    "GET /api/v1/settings": read,
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "PUT /api/v1/settings": () => read(),
    [`POST ${testPath}`]: { ok: true, status: 200, detail: "ok", outcome: "connected" },
    ...extra,
  });
  const app = await renderApp({ path: `/settings/integrations/${c.app}/connection` });
  await screen.findByRole("textbox", { name: "Address the hub uses" });
  return { ...mocked, ...app, testPath };
}

const click = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const typeSecret = (c: Case) => userEvent.type(screen.getByLabelText(c.field), SECRET);
type Calls = { method: string; path: string; body?: string | undefined }[];
const sent = (calls: Calls, method: string, path: string) => calls.filter((c) => c.method === method && c.path === path);
const values = (call: { body?: string | undefined } | undefined) => (JSON.parse(call!.body!) as { values: Record<string, unknown> }).values;
const puts = (calls: Calls) => sent(calls, "PUT", "/api/v1/settings");
const CHANGED = /Someone else changed this connection since you opened the form/;

describe.each(CASES)("$id goes with the address the form shows", (c) => {
  const urlKey = `integrations.${c.app}.url`;

  it("the address was moved meanwhile: both addresses are named, nothing is sent; a second Save sends the shown one", async () => {
    let url = SHOWN;
    const { calls } = await open(c, () => settings(c, url));
    await typeSecret(c);
    url = MOVED;
    await click("Save");
    const note = await screen.findByText(CHANGED);
    expect(note).toHaveTextContent(MOVED);
    expect(note).toHaveTextContent(SHOWN);
    expect(puts(calls)).toHaveLength(0);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [urlKey]: SHOWN, [c.secretKey]: SECRET });
  });

  it("the fresh read fails: the request still carries the address shown, and the person is told", async () => {
    let failing = false;
    const { calls } = await open(c, () => (failing ? Promise.reject(new TypeError("network down")) : settings(c, SHOWN)), {
      "PUT /api/v1/settings": () => settings(c, SHOWN),
    });
    await typeSecret(c);
    failing = true;
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [urlKey]: SHOWN, [c.secretKey]: SECRET });
    expect(await screen.findByText(`Saved. The connection could not be read first, so its address is now “${SHOWN}”, the one shown in the form.`)).toBeVisible();
  });

  it("a background read that brings a moved address does not move the field: Test and Save keep the address shown", async () => {
    let url = SHOWN;
    const { calls, queryClient, testPath } = await open(c, () => settings(c, url));
    await typeSecret(c);
    url = MOVED;
    await queryClient.invalidateQueries({ queryKey: ["settings"] });
    await waitFor(() => expect(queryClient.getQueryData<{ key: string; value: unknown }[]>(["settings"])?.find((v) => v.key === urlKey)?.value).toBe(MOVED));
    expect(screen.getByRole("textbox", { name: "Address the hub uses" })).toHaveValue(SHOWN);
    await click("Test connection");
    await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
    expect(values(sent(calls, "POST", testPath)[0])).toEqual({ [urlKey]: SHOWN, [c.secretKey]: SECRET });
    await click("Save");
    expect(await screen.findByText(CHANGED)).toHaveTextContent(MOVED);
    expect(puts(calls)).toHaveLength(0);
  });

  it("the address and the secret changed together: one request with both, no note", async () => {
    const { calls } = await open(c, () => settings(c, SHOWN));
    const field = screen.getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(field);
    await userEvent.type(field, MOVED);
    await typeSecret(c);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [urlKey]: MOVED, [c.secretKey]: SECRET });
    expect(screen.queryByText(CHANGED)).toBeNull();
  });

  it("an address the container sets is not sent; a change of it is said before anything goes", async () => {
    let url = SHOWN;
    const { calls, testPath } = await open(c, () => settings(c, url, true));
    await typeSecret(c);
    url = MOVED;
    await click("Test connection");
    const note = await screen.findByText(CHANGED);
    expect(note).toHaveTextContent("Test connection again to send your token there anyway, or Cancel.");
    expect(sent(calls, "POST", testPath)).toHaveLength(0);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [c.secretKey]: SECRET });
  });

  it("an address the container sets and that moved: Save says it first", async () => {
    let url = SHOWN;
    const { calls } = await open(c, () => settings(c, url, true));
    await typeSecret(c);
    url = MOVED;
    await click("Save");
    expect(await screen.findByText(CHANGED)).toHaveTextContent(MOVED);
    expect(puts(calls)).toHaveLength(0);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [c.secretKey]: SECRET });
  });

  it("the test of a typed secret goes to the address shown", async () => {
    const { calls, testPath } = await open(c, () => settings(c, SHOWN));
    await typeSecret(c);
    await click("Test connection");
    await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
    expect(values(sent(calls, "POST", testPath)[0])).toEqual({ [urlKey]: SHOWN, [c.secretKey]: SECRET });
  });

  it("a cleared secret goes alone, without an address", async () => {
    const { calls } = await open(c, () => settings(c, SHOWN));
    await click("Remove saved value");
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [c.secretKey]: "" });
  });

  it("a save without a secret sends no address and is no conflict when the address moved", async () => {
    let url = SHOWN;
    const { calls } = await open(c, () => settings(c, url));
    const timeout = screen.getByRole("textbox", { name: "Timeout (seconds)" });
    await userEvent.clear(timeout);
    await userEvent.type(timeout, "7");
    url = MOVED;
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ [`integrations.${c.app}.timeout`]: 7 });
    expect(screen.queryByText(CHANGED)).toBeNull();
  });
});

describe("what another admin changed is said for the other fields too", () => {
  const c = CASES[2]!; // Grocy
  it("a timeout changed by both: named, nothing sent until Save is pressed again", async () => {
    let timeout = 5;
    const { calls } = await open(c, () => settings(c, SHOWN, false, { "integrations.grocy.timeout": { value: timeout } }));
    const field = screen.getByRole("textbox", { name: "Timeout (seconds)" });
    await userEvent.clear(field);
    await userEvent.type(field, "7");
    timeout = 9;
    await click("Save");
    expect(await screen.findByText(CHANGED)).toHaveTextContent("Timeout (seconds): “9” (your form was opened with “5”)");
    expect(puts(calls)).toHaveLength(0);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
  });

  it("after a save the form shows what the hub holds now, not what it was opened with", async () => {
    let url = SHOWN;
    await open(c, () => settings(c, url));
    await typeSecret(c);
    url = SHOWN;
    await click("Save");
    await screen.findByText("Saved");
    const field = screen.getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(field);
    await userEvent.type(field, MOVED);
    expect(field).toHaveValue(MOVED);
    await userEvent.clear(field);
    await userEvent.type(field, SHOWN);
    expect(screen.queryByText("Unsaved")).toBeNull();
  });
});

describe("a secret the hub refuses for want of its address", () => {
  it("has its own words, not the server's", async () => {
    const c = CASES[0]!;
    await open(c, () => settings(c, SHOWN), {
      "PUT /api/v1/settings": new Response(JSON.stringify({ detail: { error_code: "secret_address_required", error_message: "send the address", keys: [c.secretKey] } }), { status: 422, headers: { "Content-Type": "application/json" } }),
    });
    await typeSecret(c);
    await click("Save");
    expect(await screen.findByRole("alert")).toHaveTextContent("The secret was sent without the address it belongs to. Reload the page and enter it again.");
  });
});

describe("the two secrets of Spoolman", () => {
  it("a password typed in basic mode and a header value typed in header mode: only the chosen one goes, with the address", async () => {
    const c = CASES[3]!;
    const { calls } = await open(c, () => settings(c, SHOWN));
    await userEvent.type(screen.getByLabelText("Password"), "first-" + SECRET);
    await userEvent.click(screen.getByRole("radio", { name: "Key header" }));
    await userEvent.type(screen.getByLabelText("Header value"), SECRET);
    await click("Save");
    await waitFor(() => expect(puts(calls)).toHaveLength(1));
    expect(values(puts(calls)[0])).toEqual({ "integrations.spoolman.auth_mode": "header", "integrations.spoolman.url": SHOWN, "integrations.spoolman.header_value": SECRET });
  });
});
