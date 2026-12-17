// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Locator, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, test } from "./fixtures";

// 1.9.0 P5b (#551): the Kept Label format tab on the real hub. A style and a direction are chosen for the containers, the
// hub draws the preview, the choice is saved and read back; Classic shows its two selects; and on a 390 x 500 screen (the
// on-screen keyboard has taken the rest) the focused field and the Save button stay in view.

const TAB = "/settings/integrations/kept/labels";
const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const STYLE = "integrations.kept.label.container.style";
const DIRECTION = "integrations.kept.label.container.orientation";
const HEIGHT = 500;

type SettingRow = { key: string; value: unknown };
const stored = async (page: Page) => {
  const rows = (await (await page.request.get(`${MAIN.url}/api/v1/settings`, { headers: KEY() })).json()) as SettingRow[];
  return Object.fromEntries(rows.filter((r) => r.key === STYLE || r.key === DIRECTION).map((r) => [r.key, r.value]));
};

async function expectInView(locator: Locator, what: string) {
  const box = await locator.boundingBox();
  expect(box, `${what} has a box`).not.toBeNull();
  expect(box!.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${what} ends inside the view`).toBeLessThanOrEqual(HEIGHT + 1);
}

/** Screens named by `KEPT_STYLE_SHOTS` (a directory), light and dark, the colour transitions given time to settle. */
async function shoot(page: Page, name: string, sizes: ReadonlyArray<readonly [number, number, boolean]>): Promise<void> {
  const dir = process.env.KEPT_STYLE_SHOTS;
  if (!dir) return;
  const original = page.viewportSize()!;
  for (const [width, height, fullPage] of sizes) {
    for (const scheme of ["light", "dark"] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: scheme });
      if (name.endsWith("bottom")) await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${dir}/${name}-${width}x${height}-${scheme}.png`, fullPage });
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize(original);
}

test.describe("Kept label format (#551)", () => {
  test("a style and a direction are chosen, drawn by the hub, saved and read back", async ({ signedInPage: page }) => {
    const before = await stored(page);
    try {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.goto(TAB);
      const card = page.getByRole("group", { name: "Label format" });
      await expect(card).toBeVisible();
      await expect(card.getByRole("radio", { name: "Container" })).toBeChecked();
      await expect(card.getByRole("radiogroup", { name: "Style" }).getByRole("radio")).toHaveCount(6);
      // The hub's own drawing, not a placeholder.
      const picture = card.getByRole("img", { name: "Label preview" });
      await expect(picture).toBeVisible();
      await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
      await shoot(page, "t15-kept", [[1280, 900, true], [390, 800, true]]);

      await card.locator("label", { has: page.getByRole("radio", { name: "Tower", exact: true }) }).click();
      // The test printer holds 12 mm P-touch tape: the hub says Tower is drawn as the Kept style there, and across is off.
      await expect(card.getByText("Tower is not drawn on this tape: the hub draws it as Kept style.")).toBeVisible();
      await expect(card.getByText("Drawn like Kept style for this printer.")).toBeVisible();
      const direction = card.getByRole("radiogroup", { name: "Direction" });
      await expect(direction.getByRole("radio", { name: "Across", exact: true })).toBeDisabled();
      await expect(direction.getByText("This tape is too narrow for an across label.")).toBeVisible();
      await expect(direction.getByRole("radio", { name: "Along", exact: true })).toBeEnabled();
      await card.locator("label", { has: page.getByRole("radio", { name: "Along", exact: true }) }).click();
      await expect(card.getByText(/Kept style, along · [\d.]+ × [\d.]+ mm/)).toBeVisible();
      await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
      await shoot(page, "t15-tower", [[1280, 900, true], [390, 800, true]]);
      await card.getByRole("button", { name: "Save" }).click();
      await expect(page.getByRole("status").filter({ hasText: "Saved" }).first()).toBeVisible();
      expect(await stored(page)).toMatchObject({ [STYLE]: "tower", [DIRECTION]: "along" });

      await card.locator("label", { has: page.getByRole("radio", { name: "Classic", exact: true }) }).click();
      const classic = card.getByRole("group", { name: "Classic settings" });
      await expect(classic.getByRole("button", { name: /Content type$/ })).toBeVisible();
      await expect(classic.getByRole("button", { name: /Layout preset$/ })).toBeVisible();
      await shoot(page, "t15-classic", [[1280, 900, true], [390, 800, true]]);
      await card.locator("label", { has: page.getByRole("radio", { name: "Headline", exact: true }) }).click();
      await expect(classic).toHaveCount(0);
      // The sticky bar is checked in a viewport shot at the end of the page, not assumed from the full-page ones.
      await shoot(page, "t15-bottom", [[1280, 900, false], [390, 800, false]]);
    } finally {
      await page.request.put(`${MAIN.url}/api/v1/settings`, { headers: KEY(), data: { values: before } });
    }
  });

  test("stays usable with the keyboard open on a short phone", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 390, height: HEIGHT });
    await page.goto(TAB);
    const card = page.getByRole("group", { name: "Label format" });
    await card.locator("label", { has: page.getByRole("radio", { name: "Classic", exact: true }) }).click();
    const select = card.getByRole("button", { name: /Content type$/ });
    await select.scrollIntoViewIfNeeded();
    await select.focus();
    await expectInView(select, "the focused Content type field");
    await expectInView(card.getByRole("button", { name: "Save" }), "the Save button");
    await select.click();
    const options = page.getByRole("option");
    await expect(options.first()).toBeVisible();
    await expectInView(options.first(), "the first option of the list");
    await shoot(page, "t15-keyboard", [[390, HEIGHT, false]]);
    await page.keyboard.press("Escape");
  });
});
