// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { KEY_ADMIN, mockApi, settingsList } from "../test-api";

// Each test boots the whole app, like settings.test.tsx.
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

describe("Access keys: scope inbox", () => {
  async function openForm() {
    const { calls } = mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN],
      "POST /api/v1/admin/api-keys": () => ({ key_id: KEY_ADMIN.id, name: "Intake", plaintext: "lph_fake-plaintext-for-tests", prefix: "lph_inta", scopes: ["inbox"] }),
    });
    await renderApp({ path: "/settings/access" });
    const form = (await screen.findByRole("form", { name: "Create an API key" })) as HTMLElement;
    return { calls, form };
  }

  it("offers an inbox scope with its help text, named apart from the checkbox", async () => {
    const { form } = await openForm();
    const box = within(form).getByRole("checkbox", { name: "inbox" });
    expect(box).toHaveAccessibleDescription("Can add items to the print inbox");
    // The help text belongs to inbox only; the other scopes keep their plain names.
    expect(within(form).getByRole("checkbox", { name: "read" })).not.toHaveAccessibleDescription();
  });

  it("creates a key with the inbox scope alone", async () => {
    const { calls, form } = await openForm();
    await userEvent.type(within(form).getByRole("textbox", { name: "Key name" }), "Intake");
    await userEvent.click(within(form).getByRole("checkbox", { name: "inbox" }));
    await userEvent.click(within(form).getByRole("checkbox", { name: "read" }));
    await userEvent.click(within(form).getByRole("button", { name: "Create key" }));
    await screen.findByRole("dialog", { name: "Your new key" });
    const post = [...calls].reverse().find((c) => c.method === "POST" && c.path === "/api/v1/admin/api-keys");
    expect(JSON.parse(post?.body ?? "{}")).toMatchObject({ name: "Intake", scopes: ["inbox"] });
  });

  it("offers the printer choice only for a key that can print", async () => {
    const { form } = await openForm();
    // The default scope is read, which cannot print.
    expect(within(form).queryByRole("radio", { name: "Only these printers" })).toBeNull();
    await userEvent.click(within(form).getByRole("checkbox", { name: "print" }));
    expect(within(form).getByRole("radio", { name: "Only these printers" })).toBeVisible();
    await userEvent.click(within(form).getByRole("checkbox", { name: "print" }));
    await userEvent.click(within(form).getByRole("checkbox", { name: "read" }));
    await userEvent.click(within(form).getByRole("checkbox", { name: "inbox" }));
    expect(within(form).queryByRole("radio", { name: "Only these printers" })).toBeNull();
  });

  it("says inbox is already included once it is ticked with a higher scope", async () => {
    const { form } = await openForm();
    const box = within(form).getByRole("checkbox", { name: "inbox" });
    expect(box).toHaveAccessibleDescription("Can add items to the print inbox");
    await userEvent.click(box);
    expect(box).toHaveAccessibleDescription("Can add items to the print inbox. The other scopes you ticked include it already.");
    await userEvent.click(within(form).getByRole("checkbox", { name: "read" }));
    expect(box).toHaveAccessibleDescription("Can add items to the print inbox");
  });
});
