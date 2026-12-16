// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../test-api";

afterEach(() => vi.unstubAllGlobals());

const CONFIGURED = [
  { name: "snipeit" as const, configured: false, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "grocy" as const, configured: false, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "spoolman" as const, configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
];

async function openSpoolman(extra: Record<string, unknown> = {}, language: "en" | "de" = "en", tab: "labels" | "connection" = "labels") {
  const api = mockApi({
    "GET /api/v1/settings": settingsList({ "integrations.spoolman.url": { value: "https://spoolman.example.invalid", is_set: true } }),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "PUT /api/v1/settings": () => settingsList({ "integrations.spoolman.url": { value: "https://spoolman.example.invalid", is_set: true } }),
    "POST /api/v1/settings/integrations/spoolman/test": { ok: true, status: 200, detail: "ok" },
    ...extra,
  });
  await renderApp({ path: `/settings/integrations/spoolman/${tab}`, info: { integrations: CONFIGURED }, language });
  // The label fields have a tab of their own: their group is named after them, the connection's after the integration.
  const card = await screen.findByRole("group", { name: tab === "connection" ? "Spoolman" : language === "de" ? "Etikettenfelder" : "Label fields" });
  return { ...api, card };
}

// Each test boots the whole app (the first one also loads its modules); on a loaded runner the first one passed the
// default 5 s limit. The per-test limit and the findBy window are widened for this file only, like the other
// whole-app test files.
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

describe("the Spoolman label fields (#346)", () => {
  it("the label fields are open on their own tab: there is nothing to fold away", async () => {
    const { card } = await openSpoolman();
    expect(within(card).queryByRole("button", { name: "Label fields" })).toBeNull();
    expect(within(card).getByRole("textbox", { name: "Pressure advance field" })).toBeVisible();
  });

  it("the five key fields and the title source show the defaults", async () => {
    const { card } = await openSpoolman();
    const value = (name: string) => within(card).getByRole("textbox", { name });
    expect(value("Nozzle temperature field")).toHaveValue("nozzle_temperature");
    expect(value("Pressure advance field")).toHaveValue("flowdynamics");
    expect(value("Flow ratio field")).toHaveValue("flowrate");
    expect(value("Drying temperature field")).toHaveValue("drying_condiftions_temp");
    expect(value("Drying time field")).toHaveValue("drying_condiftions_time");
    expect(within(card).getByRole("button", { name: /Bar shows$/ })).toHaveTextContent("Material");
    expect(within(card).getByText("Keys of the extra fields in your Spoolman.")).toBeVisible();
  });

  it("the German labels", async () => {
    const { card } = await openSpoolman({}, "de");
    expect(within(card).getByRole("textbox", { name: "Feld Pressure Advance" })).toBeVisible();
    await userEvent.click(within(card).getByRole("button", { name: /Balken zeigt$/ }));
    expect(await screen.findByRole("option", { name: "Filamentname" })).toBeInTheDocument();
  });

  it("an edited key is saved with the section", async () => {
    const { card, calls } = await openSpoolman();
    const field = within(card).getByRole("textbox", { name: "Pressure advance field" });
    await userEvent.clear(field);
    await userEvent.type(field, "pa");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.spoolman.label.pressure_advance_field": "pa" } });
  });

  it("an empty key is allowed", async () => {
    const { card, calls } = await openSpoolman();
    await userEvent.clear(within(card).getByRole("textbox", { name: "Drying time field" }));
    const save = within(card).getByRole("button", { name: "Save" });
    expect(save).toBeEnabled();
    await userEvent.click(save);
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.spoolman.label.drying_time_field": "" } });
  });

  it("the title source switches to the filament name", async () => {
    const { card, calls } = await openSpoolman();
    await userEvent.click(within(card).getByRole("button", { name: /Bar shows$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Filament name" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.spoolman.label.title_source": "name" } });
  });

  it("the label fields are not part of the connection: its tab shows none and saves none", async () => {
    const { card, calls } = await openSpoolman({}, "en", "connection");
    expect(within(card).queryByRole("textbox", { name: "Flow ratio field" })).toBeNull();
    await userEvent.type(within(card).getByRole("textbox", { name: "Address the hub uses" }), "x");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.spoolman.url": "https://spoolman.example.invalidx" } });
  });
});
