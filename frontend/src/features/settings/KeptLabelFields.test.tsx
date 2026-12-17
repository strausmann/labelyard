// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { KEY_ADMIN, mockApi, settingView, settingsList } from "../test-api";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const KINDS = ["container", "place", "thing"];
const kept = () => [
  ...settingsList(),
  ...KINDS.flatMap((kind) => [
    settingView(`integrations.kept.label.${kind}.style`, "enum", { value: "kept", choices: ["kept", "name_first", "headline", "kind_bar", "tower", "classic"] }),
    settingView(`integrations.kept.label.${kind}.orientation`, "enum", { value: "auto", choices: ["auto", "across", "along"] }),
    settingView(`integrations.kept.label.${kind}.classic_content_type`, "enum", { value: "qr_three_lines", choices: ["qr_only", "qr_one_line", "qr_two_lines", "qr_three_lines"] }),
    settingView(`integrations.kept.label.${kind}.classic_layout_preset`, "enum", { value: "compact", choices: ["compact", "small_qr", "standard"] }),
  ]),
];
const CONFIGURED = [{ name: "kept" as const, configured: true, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: true }];

async function open(language: "en" | "de" = "en") {
  const api = mockApi({
    "GET /api/v1/settings": kept(),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "PUT /api/v1/settings": () => kept(),
  });
  await renderApp({ path: "/settings/integrations/kept/labels", info: { integrations: CONFIGURED }, language });
  const card = await screen.findByRole("group", { name: language === "de" ? "Etikettenstil" : "Label style" });
  return { ...api, card };
}

describe("the Kept Labels tab (interim control)", () => {
  it("shows the style, the direction and Classic's two values per kind with human labels", async () => {
    const { card } = await open();
    expect(within(card).getByRole("button", { name: /Thing: Style$/ })).toHaveTextContent("Kept style");
    expect(within(card).getByRole("button", { name: /Box: Direction$/ })).toHaveTextContent("Automatic");
    expect(within(card).getByRole("button", { name: /Place: Classic: content$/ })).toHaveTextContent("QR code, code, title and detail");
    expect(within(card).getByRole("button", { name: /Place: Classic: layout$/ })).toHaveTextContent("Compact");
  });

  it("saves a chosen style and direction", async () => {
    const { card, calls } = await open();
    await userEvent.click(within(card).getByRole("button", { name: /Thing: Style$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Tower" }));
    await userEvent.click(within(card).getByRole("button", { name: /Thing: Direction$/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Across (stacked)" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    const put = calls.find((c) => c.method === "PUT" && c.path === "/api/v1/settings")!;
    expect(JSON.parse(put.body!)).toEqual({ values: { "integrations.kept.label.thing.style": "tower", "integrations.kept.label.thing.orientation": "across" } });
  });

  it("names Classic as the rc.2 label, in German too", async () => {
    const { card } = await open("de");
    await userEvent.click(within(card).getByRole("button", { name: /Ding: Stil$/ }));
    expect(await screen.findByRole("option", { name: "Klassisch (rc.2)" })).toBeInTheDocument();
  });
});
