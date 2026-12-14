// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, mockApi, respond } from "../../test-api";
import { CALL_IDS, detail } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const NEW_ID = "c0000000-0000-4000-8000-0000000000aa";
const detailPath = (id: string) => `GET /api/v1/admin/webhook-calls/${id}`;
const replayPath = (id: string) => `POST /api/v1/admin/webhook-calls/${id}/replay`;

const refused = (over = {}) =>
  detail(CALL_IDS.unavailable, {
    http_status: 503,
    outcome: "rejected",
    reason: "grocy_label_printer_unavailable",
    produced: { items: [], jobs: [] },
    final_status: { items: [], jobs: [] },
    ...over,
  });

const open = async (routes: Record<string, unknown>, call = refused()) => {
  const api = mockApi({ [detailPath(call.id)]: call, ...routes });
  const app = await renderApp({ path: `/settings/webhook-log/${call.id}` });
  await screen.findByRole("heading", { level: 2, name: /^Call / });
  return { ...api, ...app };
};

describe("replay of a recorded call", () => {
  it("replay asks for confirmation and shows the new record", async () => {
    const created = detail(NEW_ID, { replay_of: CALL_IDS.unavailable, http_status: 202, outcome: "printed", reason: null });
    const { calls } = await open({ [replayPath(CALL_IDS.unavailable)]: () => respond(201, created), [detailPath(NEW_ID)]: created });
    await userEvent.click(screen.getByRole("button", { name: "Replay this call" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Replay this call?" });
    // Nothing ran yet: the dialog only asks.
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Replay call" }));
    expect(await screen.findByText("A replay of an earlier call.")).toBeVisible();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("cancel closes the dialog without a request", async () => {
    const { calls } = await open({});
    await userEvent.click(screen.getByRole("button", { name: "Replay this call" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("a refusal of the server is shown in the dialog", async () => {
    await open({ [replayPath(CALL_IDS.unavailable)]: () => respond(409, apiErrorBody("replay_already_done", "done")) });
    await userEvent.click(screen.getByRole("button", { name: "Replay this call" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Replay call" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("This call was replayed already.");
  });

  it("is not offered for an authentication failure", async () => {
    await open({}, refused({ http_status: 401, reason: "invalid_token", authenticated: false }));
    expect(screen.queryByRole("button", { name: "Replay this call" })).toBeNull();
  });

  it("is not offered for an accepted call", async () => {
    await open({}, refused({ http_status: 202, outcome: "printed", reason: null }));
    expect(screen.queryByRole("button", { name: "Replay this call" })).toBeNull();
  });

  it("is not offered once a replay went through, and links to it", async () => {
    await open({}, refused({ replayed_by: NEW_ID }));
    expect(screen.queryByRole("button", { name: "Replay this call" })).toBeNull();
    expect(screen.getByRole("link", { name: "Open the replay" })).toBeVisible();
  });

  it("the confirmation warns that Grocy may have sent the label again", async () => {
    await open({});
    await userEvent.click(screen.getByRole("button", { name: "Replay this call" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Grocy may have sent this label again/)).toBeVisible();
  });
});
