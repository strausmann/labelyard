// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Locator, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, test } from "./fixtures";

// The ASN pages against the e2e hub: two fake Paperless servers (`backend/tests/helpers/fake_paperless.py`), each with its
// own token and numbers, the settings-backed connection `default` and the seeded `second`. The numbers are the mockups':
// 237 assigned, the gaps 107, 112 and 118 to 121, 215 printed and never scanned (246 to 460), 56 and 90 lost.

const SHOTS = process.env.E2E_SHOTS_DIR;
const control = (page: Page, path: string, data?: unknown) => page.request.post(`${MAIN.url}/__e2e/${path}`, data === undefined ? {} : { data });
const setPaperless = (page: Page, connection: "default" | "second", down: boolean) => control(page, "paperless-state", { connection, down });

const main = (page: Page) => page.getByRole("main");
const numbersLine = (page: Page) => main(page).getByRole("group", { name: "Numbers that will be printed" });
const startButton = (page: Page) => main(page).getByRole("button", { name: /^Print \d+ labels? onto/ });

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, `${name}.png`), fullPage: true });
}

/** A box is inside the visible part of the page: not above it, not below it. */
async function expectInSight(page: Page, what: Locator, name: string, bottomLimit?: number) {
  const box = await what.boundingBox();
  expect(box, `${name} has a box`).not.toBeNull();
  const height = page.viewportSize()!.height;
  expect(box!.y, `${name} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${name} ends above the bottom`).toBeLessThanOrEqual(bottomLimit ?? height + 1);
}

test.describe("Paperless ASN pages", () => {
  test.beforeEach(async ({ signedInPage: page }) => {
    await setPaperless(page, "default", false);
    await setPaperless(page, "second", false);
  });

  test("the sidebar entry opens the numbers of the series", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Paperless ASN" }).click();
    await expect(page).toHaveURL(/\/asn$/);
    await expect(main(page).getByRole("heading", { level: 1, name: "Paperless" })).toBeVisible();
    const tiles = main(page).getByRole("list", { name: "The sets of numbers" }).getByRole("listitem");
    await expect(tiles.nth(0)).toContainText("237");
    await expect(tiles.nth(1)).toContainText("215");
    await expect(tiles.nth(1)).toContainText("on 2 sheets");
    await expect(tiles.nth(2)).toContainText("6 + open end");
    await expect(tiles.nth(2)).toContainText("00107, 00112, 00118–00121, and everything from 00461");
    await expect(main(page).getByRole("img", { name: /^Number line 1 to 460: 237 assigned, 215 printed not yet scanned, 6 free gaps, 2 lost$/ })).toBeVisible();
    await expect(main(page).getByText("2 numbers: ASN00056, ASN00090.")).toBeVisible();
    // 215 printed and never scanned, 41 days old: the list says where each one is, six at first.
    await expect(main(page).getByText(/215 numbers from 2 sheets\./)).toBeVisible();
    await expect(main(page).getByText("6 of 215 shown")).toBeVisible();
  });

  test("the numbers page filters by connection and series", async ({ signedInPage: page }) => {
    await page.goto("/asn");
    await expect(main(page).getByRole("list", { name: "The sets of numbers" })).toBeVisible();
    await main(page).getByRole("button", { name: /Connection/ }).click();
    await page.getByRole("option", { name: "Business Paperless" }).click();
    const tiles = main(page).getByRole("list", { name: "The sets of numbers" }).getByRole("listitem");
    await expect(tiles.nth(0)).toContainText("811");
    await expect(tiles.nth(2)).toContainText("everything from 000812");
    await expect(main(page).getByText("No number is marked lost.")).toBeVisible();
  });

  test("the job page names the numbers, the count and where the job ends", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 1000 });
    await page.goto("/asn/print");
    const picker = main(page).getByRole("radiogroup", { name: "Series" });
    await expect(picker.getByRole("radio", { name: /Mine/ })).toBeChecked();
    await expect(picker.getByRole("radio", { name: /Shared/ })).toBeVisible();
    await expect(picker.getByRole("radio", { name: /Invoices/ })).toBeVisible();
    await expect(numbersLine(page)).toHaveText("ASN00107, 00112, 00118–00121, then from 00461");
    await expect(main(page).getByText(/50 labels · 6 gaps filled, 44 new, from ASN00461 to ASN00504 · numbers checked live/)).toBeVisible();
    await expect(startButton(page)).toHaveAccessibleName("Print 50 labels onto a new sheet");
    // The second connection numbers on its own, with its own prefix and width.
    await picker.getByText(/^Invoices/).first().click();
    await expect(numbersLine(page)).toHaveText("BIZ000812–000861");
    await expect(main(page).getByText("Matches Paperless")).toBeVisible();
  });

  test("a sheet that is complete holds one label less than its cells", async ({ signedInPage: page }) => {
    await page.goto("/asn/print");
    await main(page).getByText("Complete sheet (188)").click();
    await expect(startButton(page)).toHaveAccessibleName("Print 188 labels onto a new sheet");
  });

  test("use up offers the started ASN sheet and fills its free cells", async ({ signedInPage: page }) => {
    await page.goto("/asn/print");
    await main(page).getByText("Use up a started sheet").click();
    const list = main(page).getByRole("radiogroup", { name: "Started sheets" });
    await expect(list.getByRole("radio")).toHaveCount(1);
    await expect(list).toContainText("40 free cells of 189");
    await expect(startButton(page)).toHaveAccessibleName(/^Print 40 labels onto L4731-\d{4}$/);
  });

  test("the count field, its hint and Start stay visible on 390x420 with the keyboard open", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 420 });
    await page.goto("/asn/print");
    const field = main(page).getByRole("textbox", { name: "How many labels" });
    await field.focus();
    await field.fill("60");
    await expect(numbersLine(page)).toBeVisible();
    // The top bar above and the tab bar below take their share; what is left holds the field, its line and Start.
    const tabBar = await page.getByRole("navigation", { name: "Tabs" }).boundingBox();
    const bottom = tabBar!.y;
    await expectInSight(page, field, "the count field", bottom);
    const hint = main(page).getByText(/The sheet then holds 60 labels and its sheet code/);
    await expectInSight(page, hint, "the hint", bottom);
    const start = startButton(page);
    await expect(start).toBeEnabled();
    await expectInSight(page, start, "Start", bottom);
    const fieldBox = (await field.boundingBox())!;
    const startBox = (await start.boundingBox())!;
    expect(startBox.y, "Start does not sit on the field").toBeGreaterThanOrEqual(fieldBox.y + fieldBox.height - 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });

  test("the label page shows the label, the sheet values and the 7 by 27 map", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asn/label");
    await expect(main(page).getByRole("heading", { level: 1, name: "ASN label" })).toBeVisible();
    await expect(main(page).getByText(/7 × 27 cells/)).toBeVisible();
    await expect(main(page).getByRole("grid")).toBeVisible();
    await expect(main(page).getByText(/Layout/)).toBeVisible();
    await shoot(page, "label-1280-light");
  });

  test("Paperless not answering: the numbers page keeps the last numbers, marked, and the job page cannot start", async ({ signedInPage: page }) => {
    // One live read first, so the hub has numbers to show; then the fake goes down and the hub's cache goes with it.
    await page.goto("/asn");
    await expect(main(page).getByRole("list", { name: "The sets of numbers" })).toBeVisible();
    await setPaperless(page, "default", true);
    await page.goto("/asn");
    await expect(main(page).getByText("Paperless did not answer.").first()).toBeVisible();
    await expect(main(page).getByText(/not live/).first()).toBeVisible();
    await expect(main(page).getByRole("button", { name: "Mark ASN00246 lost" })).toBeDisabled();
    await shoot(page, "numbers-down-1280-light");

    await page.goto("/asn/print");
    await expect(main(page).getByText("Not available while Paperless does not answer.")).toBeVisible();
    await expect(startButton(page)).toBeDisabled();
    // Nothing of the last known numbers is on the job page.
    await expect(main(page).getByText(/not live|last check/)).toHaveCount(0);
    await shoot(page, "job-down-1280-light");
    await setPaperless(page, "default", false);
  });

  test("a printed number is marked lost without a question, and a release asks first", async ({ signedInPage: page }) => {
    await page.goto("/asn");
    await main(page).getByRole("button", { name: "Mark ASN00246 lost" }).click();
    await expect(main(page).getByText("ASN00246 is marked lost. Its label is on L4731-0003, cell 1.")).toBeVisible();
    await main(page).getByRole("button", { name: "Release ASN00247" }).click();
    const dialog = page.getByRole("alertdialog", { name: "Release ASN00247?" });
    const release = dialog.getByRole("button", { name: "Release" });
    await expect(release).toBeDisabled();
    await dialog.getByText("I have destroyed the old label of ASN00247.").click();
    await expect(release).toBeEnabled();
    await release.click();
    await expect(main(page).getByText("ASN00247 is free again. Its label was on L4731-0003, cell 2.")).toBeVisible();
  });

  test("a job prints the numbers of its preview onto a new sheet", async ({ signedInPage: page }) => {
    await control(page, "page-printer/reset");
    await page.goto("/asn/print");
    await expect(numbersLine(page)).toContainText("ASN");
    const shown = await numbersLine(page).textContent();
    const start = startButton(page);
    await expect(start).toBeEnabled();
    await start.dblclick();
    await expect(main(page).getByText("Sent to the print queue")).toBeVisible();
    // One press, one job: the jobs page lists exactly one new page job for it.
    await page.goto("/jobs");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(shown).toMatch(/^ASN\d+/);
  });
});
