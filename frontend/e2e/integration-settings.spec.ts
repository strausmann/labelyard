// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

test.describe("integration settings pages (#388)", () => {
  test("a reload on a tab address stays on that tab", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/spoolman/labels");
    await expect(page.getByRole("group", { name: "Label fields" })).toBeVisible();
    await page.reload();
    await expect(page).toHaveURL(/\/settings\/integrations\/spoolman\/labels$/);
    await expect(page.getByRole("group", { name: "Label fields" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Breadcrumb" }).getByText("Labels")).toHaveAttribute("aria-current", "page");
    // The bare integration address opens the first tab.
    await page.goto("/settings/integrations/spoolman");
    await expect(page).toHaveURL(/\/settings\/integrations\/spoolman\/connection$/);
  });

  test("a single-tab integration shows no tab bar and still ends in Connection", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/snipeit");
    await expect(page).toHaveURL(/\/settings\/integrations\/snipeit\/connection$/);
    await expect(page.getByRole("navigation", { name: "Integration tabs" })).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Breadcrumb" }).getByText("Connection")).toHaveAttribute("aria-current", "page");
  });

  test("the Item details panel (person names, ADR 0080) is there for Snipe-IT and Grocy, not for Spoolman and Kept", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    for (const [app, name, shown] of [["snipeit", "Snipe-IT", true], ["grocy", "Grocy", true], ["spoolman", "Spoolman", false], ["kept", "Kept", false]] as const) {
      await page.goto(`/settings/integrations/${app}/connection`);
      await expect(page.getByRole("group", { name })).toBeVisible();
      await expect(page.getByRole("region", { name: "Item details" })).toHaveCount(shown ? 1 : 0);
    }
  });

  test("the person switch is off, saves with Save, survives a reload and asks before leaving", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/snipeit/connection");
    const toggle = page.getByRole("region", { name: "Item details" }).getByRole("switch", { name: "Show person names" });
    await expect(toggle).not.toBeChecked();
    const save = page.getByRole("group", { name: "Snipe-IT" }).getByRole("button", { name: "Save" });
    // A reload right after the click cuts the write off under load: the hub has answered before the page is loaded again.
    const saveAndWait = () => Promise.all([page.waitForResponse((r) => r.request().method() === "PUT" && new URL(r.url()).pathname.endsWith("/settings")), save.click()]);
    try {
      await toggle.check({ force: true });
      await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Integrations" }).click();
      const ask = page.getByRole("alertdialog", { name: "Leave without saving?" });
      await expect(ask).toBeVisible();
      await ask.getByRole("button", { name: "Keep editing" }).click();
      await saveAndWait();
      await page.reload();
      await expect(toggle).toBeChecked();
    } finally {
      // A failure above must not leave the hub with names on: the later specs run against the same hub.
      // Best effort: if the restore itself fails (the page never loads), the first error is the one the test reports.
      try {
        page.on("dialog", (dialog) => void dialog.accept());
        await page.goto("/settings/integrations/snipeit/connection");
        await expect(toggle).toBeVisible();
        if (await toggle.isChecked()) {
          await toggle.uncheck({ force: true });
          await saveAndWait();
          await page.reload();
          await expect(toggle).not.toBeChecked();
        }
      } catch (restoreError) {
        console.warn("the person switch could not be restored:", restoreError);
      }
    }
  });

  test("leaving a tab with an edit asks first, inside the page", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/spoolman/labels");
    const field = page.getByRole("textbox", { name: "Pressure advance field" });
    await field.fill("pa_unsaved");
    await page.getByRole("navigation", { name: "Integration tabs" }).getByRole("link", { name: "Connection" }).click();
    const ask = page.getByRole("alertdialog", { name: "Leave without saving?" });
    await expect(ask).toBeVisible();
    await ask.getByRole("button", { name: "Keep editing" }).click();
    await expect(field).toHaveValue("pa_unsaved");
    await page.getByRole("navigation", { name: "Integration tabs" }).getByRole("link", { name: "Connection" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Discard changes" }).click();
    await expect(page).toHaveURL(/\/spoolman\/connection$/);
    // Nothing was saved: the stored key is still the shipped one.
    await page.getByRole("navigation", { name: "Integration tabs" }).getByRole("link", { name: "Labels" }).click();
    await expect(page.getByRole("textbox", { name: "Pressure advance field" })).toHaveValue("flowdynamics");
  });

  test("the browser's back button asks first too", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/spoolman/connection");
    await page.getByRole("navigation", { name: "Integration tabs" }).getByRole("link", { name: "Labels" }).click();
    await expect(page).toHaveURL(/\/spoolman\/labels$/);
    const field = page.getByRole("textbox", { name: "Pressure advance field" });
    await field.fill("pa_unsaved");
    await page.goBack();
    const ask = page.getByRole("alertdialog", { name: "Leave without saving?" });
    await expect(ask).toBeVisible();
    await ask.getByRole("button", { name: "Keep editing" }).click();
    await expect(page).toHaveURL(/\/spoolman\/labels$/);
    await expect(field).toHaveValue("pa_unsaved");
    await page.goBack();
    await page.getByRole("alertdialog").getByRole("button", { name: "Discard changes" }).click();
    await expect(page).toHaveURL(/\/spoolman\/connection$/);
  });

  test("on a phone the tab bar scrolls sideways and the page does not", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/settings/integrations/grocy/connection");
    const tabs = page.getByRole("navigation", { name: "Integration tabs" });
    await expect(tabs).toBeVisible();
    expect(await tabs.evaluate((el) => getComputedStyle(el).overflowX)).toBe("auto");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("with the keyboard up (390 x 500) the focused field and Save stay in view", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 500 });
    await page.goto("/settings/integrations/spoolman/connection");
    const field = page.getByRole("textbox", { name: "Public web address" });
    await field.click();
    await page.keyboard.type("https://spools.example.invalid");
    const save = page.getByRole("button", { name: "Save" });
    for (const [what, locator] of [["the focused field", field], ["the Save button", save]] as const) {
      const box = (await locator.boundingBox())!;
      expect(box.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
      expect(box.y + box.height, `${what} ends inside the view`).toBeLessThanOrEqual(500);
    }
    // The edit is not saved: the next test loads the stored values.
  });

  test("the Grocy Labels tab keeps its field and Save in view with the keyboard up (390 x 500)", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 500 });
    await page.goto("/settings/integrations/grocy/labels");
    const field = page.getByRole("switch", { name: "Print Grocy's labels" });
    await field.focus();
    await page.keyboard.press("Space");
    const save = page.getByRole("button", { name: "Save" });
    for (const [what, locator] of [["the focused field", field], ["the Save button", save]] as const) {
      await locator.scrollIntoViewIfNeeded();
      const box = (await locator.boundingBox())!;
      expect(box.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
      expect(box.y + box.height, `${what} ends inside the view`).toBeLessThanOrEqual(500);
    }
    // The Save button is not scrolled to: it sticks to the bottom of the view wherever the page is.
    await page.evaluate(() => window.scrollTo(0, 0));
    const box = (await save.boundingBox())!;
    expect(box.y + box.height, "Save is in view at the top of the page").toBeLessThanOrEqual(500);
  });
});
