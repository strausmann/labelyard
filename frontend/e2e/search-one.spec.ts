// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

const SHOTS = process.env.E2E_SHOTS_DIR;
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, name) });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

const FIELD = { name: "Search or enter an ID", exact: true } as const;

/** Snipe-IT's invented Dell assets (`backend/tests/e2e_app.py`): four assets, the last one without a picture. */
test.describe("search in one integration", () => {
  test("typing Dell lists the hits with picture, Enter opens the first, an ID opens directly", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/integrations/snipeit");
    const field = page.getByRole("searchbox", FIELD);
    await expect(field).toBeFocused();
    await shot(page, "search-one-start-1280.png");

    await field.fill("Dell");
    const list = page.getByRole("list", { name: "Snipe-IT results" });
    await expect(list.getByRole("listitem")).toHaveCount(4);
    await expect(list.getByRole("listitem").first().getByRole("link")).toHaveAttribute("aria-current", "true");
    await expect(page.getByText("4 results for “Dell”")).toBeVisible();
    // The picture comes from the hub's image route and really loads; the hit without one shows the placeholder.
    const first = list.getByRole("listitem").first().locator("img");
    await expect(first).toHaveAttribute("src", /\/api\/v1\/lookup\/snipeit\/AT-0001\/image\?size=thumb$/);
    await expect.poll(() => first.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
    await expect(list.getByRole("listitem").nth(3).getByTestId("item-image-placeholder")).toBeVisible();
    // The decision line (tag in mono, model, serial) and the state badge and place come from the hit's facts, as with the real plugin.
    const row = list.getByRole("listitem").first();
    await expect(row.locator("code")).toHaveText("AT-0001");
    await expect(row).toContainText("Latitude 7440 · SN00001");
    await expect(row.getByText("Ready to deploy", { exact: true })).toBeVisible();
    await expect(row.getByText("DE-HAM-01", { exact: true })).toBeVisible();
    await expect(list.getByRole("listitem").nth(3)).toContainText("Pending");
    await shot(page, "search-one-results-1280.png");

    await page.keyboard.press("ArrowDown");
    await expect(list.getByRole("listitem").nth(1).getByRole("link")).toHaveAttribute("aria-current", "true");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/AT-0001$/);

    // An ID-looking text opens the item without a list.
    await page.goto("/integrations/snipeit");
    await page.getByRole("searchbox", FIELD).fill("AT-0003");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/AT-0003$/);
  });

  test("Enter right after a new text opens a hit of the new text, never one of the old", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/integrations/snipeit");
    const field = page.getByRole("searchbox", FIELD);
    await field.fill("Dell");
    await expect(page.getByRole("list", { name: "Snipe-IT results" }).getByRole("listitem")).toHaveCount(4);
    await field.fill("Precision");
    await page.keyboard.press("Enter");
    // Nothing of the old list opens; the first hit of "Precision" does.
    await expect(page).toHaveURL(/\/lookup\/snipeit\/AT-0002$/);
  });

  test("the list closes when the focus leaves and the clear button empties the field", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/integrations/snipeit");
    const field = page.getByRole("searchbox", FIELD);
    await field.fill("Dell");
    const list = page.getByRole("list", { name: "Snipe-IT results" });
    await expect(list).toBeVisible();
    await page.getByRole("heading", { level: 1, name: "Snipe-IT" }).click();
    await field.evaluate((el: HTMLElement) => el.blur());
    await expect(list).toBeHidden();
    await field.focus();
    await expect(list).toBeVisible();
    await page.getByRole("button", { name: "Clear the search" }).click();
    await expect(field).toHaveValue("");
    await expect(field).toBeFocused();
    await expect(list).toBeHidden();
  });

  test("a hit goes into the print inbox without opening it", async ({ signedInPage: page }) => {
    await clearInbox(page.request);
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/integrations/snipeit");
    await page.getByRole("searchbox", FIELD).fill("Dell");
    const add = page.getByRole("button", { name: "Add to print inbox: Dell Latitude 7440" });
    await add.click();
    await expect(page.getByText("Added Dell Latitude 7440 to the print inbox.")).toBeVisible();
    await expect(add).toBeFocused();
    await expect(page).toHaveURL(/\/integrations\/snipeit$/);
    await clearInbox(page.request);
  });

  test("no result and an unreachable integration are told apart", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/integrations/snipeit");
    await page.getByRole("searchbox", FIELD).fill("dlel");
    await expect(page.getByRole("heading", { name: "No results for “dlel”" })).toBeVisible();
    await shot(page, "search-one-none-1280.png");
    await page.route("**/api/v1/lookup/snipeit?*", (route) => route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ error_code: "app-lookup-failed" }) }));
    await page.getByRole("searchbox", FIELD).fill("dell laptop");
    await expect(page.getByRole("alert")).toContainText("Snipe-IT could not be reached.");
    await expect(page.getByRole("button", { name: "Search again" })).toBeVisible();
    await shot(page, "search-one-error-1280.png");
  });

  test("the field and the first hits stay visible on a 390x420 viewport", async ({ signedInPage: page }) => {
    // 420 px is what is left of a phone once the on-screen keyboard is open.
    await page.setViewportSize({ width: 390, height: 420 });
    await page.goto("/integrations/snipeit");
    const field = page.getByRole("searchbox", FIELD);
    await field.click();
    await field.pressSequentially("Dell");
    const list = page.getByRole("list", { name: "Snipe-IT results" });
    await expect(list.getByRole("listitem")).toHaveCount(4);
    await expect.poll(() => list.getByRole("listitem").first().locator("img").evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
    // The page's own bars cover what is under them: top bar above, tab bar below. The field and the first hit sit between.
    const top = (await page.locator("header").first().boundingBox())!;
    const tabs = (await page.getByRole("navigation", { name: "Tabs" }).boundingBox())!;
    const clear = async (box: { y: number; height: number } | null) => box !== null && box.y >= top.y + top.height - 1 && box.y + box.height <= tabs.y + 1;
    expect(await clear(await field.boundingBox())).toBe(true);
    // The label above the field is not hidden under the bar either.
    expect(await clear(await page.locator("label", { hasText: "Search or enter an ID" }).boundingBox())).toBe(true);
    const row = list.getByRole("listitem").first();
    expect(await clear(await row.boundingBox())).toBe(true);
    expect(await clear(await row.getByRole("button", { name: /^Add / }).boundingBox())).toBe(true);
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "search-one-keyboard-390x420.png");
    // The tap targets are at least 44 px.
    const target = await row.getByRole("button", { name: /^Add / }).boundingBox();
    expect(target!.height).toBeGreaterThanOrEqual(44);
    expect(target!.width).toBeGreaterThanOrEqual(44);
  });

  test("phone and dark screenshots", async ({ signedInPage: page }) => {
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      for (const [width, height] of [[1280, 800], [390, 844]] as const) {
        await page.setViewportSize({ width, height });
        await page.goto("/integrations/snipeit");
        await page.getByRole("searchbox", FIELD).fill("Dell");
        const rows = page.getByRole("list", { name: "Snipe-IT results" }).getByRole("listitem");
        await expect(rows).toHaveCount(4);
        await expect.poll(() => rows.first().locator("img").evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
        expect(await noSideScroll(page)).toBe(true);
        await shot(page, `search-one-${scheme}-${width}.png`);
      }
    }
  });
});
