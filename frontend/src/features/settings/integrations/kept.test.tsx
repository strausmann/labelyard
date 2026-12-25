// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../../test-api";
import { INTEGRATION_APPS, INTEGRATION_NAMES, SECRET_SUFFIX } from "./apps";
import { INTEGRATION_TABS } from "./tabs";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const SAVED = { "integrations.kept.url": { value: "https://kept.example.invalid", is_set: true }, "integrations.kept.token": { is_set: true } };

const lastPut = (calls: { method: string; path: string; body: string | undefined }[]) => {
  const put = calls.filter((c) => c.method === "PUT" && c.path === "/api/v1/settings").at(-1);
  return put?.body ? (JSON.parse(put.body) as unknown) : undefined;
};

const open = async (path: string, over: Parameters<typeof settingsList>[0] = SAVED) => {
  const api = mockApi({ "GET /api/v1/settings": settingsList(over), "GET /api/v1/admin/api-keys": [KEY_ADMIN], "PUT /api/v1/settings": () => settingsList(over) });
  const app = await renderApp({ path });
  return { ...api, ...app };
};

describe("Kept in the integration settings (1.9.0 P4, #173)", () => {
  it("kept appears in the integration overview with its connection tab", async () => {
    expect(INTEGRATION_APPS).toContain("kept");
    expect(INTEGRATION_NAMES.kept).toBe("Kept");
    expect(SECRET_SUFFIX.kept).toBe("token");
    expect(INTEGRATION_TABS.kept.map((tab) => tab.id)).toEqual(["connection", "labels", "webhook"]);
    await open("/settings/integrations");
    const tiles = within(await screen.findByRole("region", { name: "Integrations" })).getByRole("list", { name: "Integrations" });
    const tile = within(tiles).getByRole("heading", { name: "Kept" }).closest("li")!;
    expect(within(tile).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings/integrations/kept/connection");
  });

  it("the page of Kept opens on its connection tab, next to the label webhook tab", async () => {
    await open("/settings/integrations/kept");
    const group = await screen.findByRole("group", { name: "Kept" });
    expect(within(group).getByRole("textbox", { name: "Address the hub uses" })).toHaveValue("https://kept.example.invalid");
    expect(within(screen.getByRole("navigation", { name: "Integration tabs" })).getAllByRole("link").map((l) => l.textContent)).toEqual(["Connection", "Label format", "Label webhook"]);
  });

  it("the token field is sealed: the saved token is never shown", async () => {
    await open("/settings/integrations/kept/connection");
    const group = await screen.findByRole("group", { name: "Kept" });
    const token = within(group).getByLabelText(/Token/);
    expect(token).toHaveValue("");
    expect(token).not.toBeRequired();
    expect(within(group).getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("the token field is sealed and re-entry is demanded after an address change", async () => {
    const { calls } = await open("/settings/integrations/kept/connection");
    const group = await screen.findByRole("group", { name: "Kept" });
    const url = within(group).getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(url);
    await userEvent.type(url, "https://other.example.invalid");
    const token = within(group).getByLabelText(/Token/);
    expect(token).toBeRequired();
    expect(within(group).getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.type(token, "fake-token-for-tests");
    await userEvent.click(within(group).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(lastPut(calls)).toEqual({ values: { "integrations.kept.url": "https://other.example.invalid", "integrations.kept.token": "fake-token-for-tests" } }));
  });

  it("the public web address says the QR code of a label is that address plus /l/ and the code", async () => {
    await open("/settings/integrations/kept/connection");
    const group = await screen.findByRole("group", { name: "Kept" });
    const web = within(group).getByRole("textbox", { name: "Public web address" });
    expect(web).toHaveAccessibleDescription(/QR code of every Kept label is this address followed by \/l\/ and the item's code/);
    expect(web).toHaveAccessibleDescription(/no Kept label is printed/);
  });
});
