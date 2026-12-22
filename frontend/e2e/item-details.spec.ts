// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { APIRequestContext, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, test } from "./fixtures";

// 1.9.0 P4 (#244, #28): the item page shows the integration's facts and picture. The fake Snipe-IT knows AT-0001 (with a
// picture, an assignee and the fixed facts) and AT-0004 (no picture, no assignee); the assignee's name is behind the
// per-integration switch (`POST /__e2e/person-names`).

const SHOTS = process.env.E2E_SHOTS_DIR;
/** Light and dark, one file each; the page ends up light again. */
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.screenshot({ path: resolve(SHOTS, `${name}-${scheme}.png`), fullPage: true });
  }
  await page.emulateMedia({ colorScheme: "light" });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

const personNames = async (request: APIRequestContext, show: boolean) => {
  const answer = await request.post(`${MAIN.url}/__e2e/person-names`, { data: { app: "snipeit", show } });
  expect(answer.ok(), await answer.text()).toBe(true);
};

/** The `<dd>` of the details list that belongs to a label. */
const valueOf = (page: Page, label: string) => page.locator("dt", { hasText: new RegExp(`^${label}$`) }).locator("xpath=following-sibling::dd[1]");

test.describe("item page with details and picture", () => {
  test.afterEach(async ({ signedInPage: page }) => {
    await personNames(page.request, false);
  });

  test("the facts and the picture, the person masked until the switch is on", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asset/AT-0001");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "Details from Snipe-IT" })).toBeVisible();
    await expect(valueOf(page, "Model")).toHaveText("Latitude 7440");
    await expect(valueOf(page, "Serial")).toHaveText("SN00001");
    // Two typed facts, one line: the place with the default place muted beside it.
    await expect(valueOf(page, "Location")).toHaveText("DE-HAM-01 (default: DE-HAM-01-A)");
    // Typed values, formatted in the viewer's language (English: day month year, the code before the amount).
    await expect(valueOf(page, "Purchased")).toHaveText(/^14 Mar 2025 · EUR\s1,249\.00$/);
    await expect(page.getByText(/^Fresh from Snipe-IT, /)).toBeVisible();

    // The picture is a real one from the hub's image route, in the header beside the title.
    const picture = page.getByRole("img", { name: "Image from Snipe-IT" });
    await expect(picture).toBeVisible();
    await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);

    // Switch off (the default): a masked row, one sentence, and no name anywhere.
    const assigned = valueOf(page, "Assigned to");
    await expect(assigned.getByText("Hidden", { exact: true })).toBeVisible();
    await expect(assigned).toContainText("Person names are hidden for Snipe-IT. An admin can show them under Settings › Integrations › Snipe-IT.");
    await expect(page.getByText("Alex Example")).toHaveCount(0);
    // The day the person got the asset belongs to the person: not on the page while the name is hidden.
    await expect(page.getByText(/checked out/i)).toHaveCount(0);
    await shot(page, "item-hidden-1280");

    await personNames(page.request, true);
    await page.reload();
    await expect(valueOf(page, "Assigned to")).toHaveText("Alex Example (checked out 3 Nov 2026)");
    await expect(page.getByText("Hidden", { exact: true })).toHaveCount(0);
    await shot(page, "item-shown-1280");
  });

  test("on a phone the print controls stay above the details, also with the keyboard taking the screen", async ({ signedInPage: page }) => {
    for (const height of [844, 420]) {
      await page.setViewportSize({ width: 390, height });
      await page.goto("/asset/AT-0001");
      await expect(page.getByRole("heading", { level: 2, name: "Details from Snipe-IT" })).toBeVisible();
      await expect(valueOf(page, "Model")).toHaveText("Latitude 7440");
      const top = async (name: string) => (await page.getByRole("heading", { level: 2, name, exact: true }).boundingBox())!.y;
      const printButton = (await page.getByRole("button", { name: "Print now" }).boundingBox())!;
      // Title and picture, Preview, Print, then the details.
      expect(await top("Preview")).toBeLessThan(await top("Print"));
      expect(await top("Print")).toBeLessThan(await top("Details from Snipe-IT"));
      expect(printButton.y + printButton.height).toBeLessThan(await top("Details from Snipe-IT"));
      expect(await noSideScroll(page)).toBe(true);
      if (height === 844) await shot(page, "item-hidden-390");
    }
  });

  test("on a wide screen Preview and the details stand left, Print right", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asset/AT-0001");
    await expect(page.getByRole("heading", { level: 2, name: "Details from Snipe-IT" })).toBeVisible();
    const box = async (name: string) => (await page.getByRole("heading", { level: 2, name, exact: true }).boundingBox())!;
    const [preview, print, details] = [await box("Preview"), await box("Print"), await box("Details from Snipe-IT")];
    expect(details.x).toBeCloseTo(preview.x, 0);
    expect(details.y).toBeGreaterThan(preview.y);
    expect(print.x).toBeGreaterThan(preview.x + 300);
  });

  test("an item without a picture shows the quiet placeholder and says nothing about an error", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    const asked: string[] = [];
    page.on("request", (r) => r.url().includes("/image") && asked.push(r.url()));
    await page.goto("/asset/AT-0004");
    await expect(page.getByRole("heading", { level: 2, name: "Details from Snipe-IT" })).toBeVisible();
    await expect(valueOf(page, "Model")).toHaveText("WD22TB4");
    await expect(page.getByRole("img", { name: "No image" })).toBeVisible();
    await expect(page.getByText(/could not be loaded from Snipe-IT/)).toHaveCount(0);
    // Fields Snipe-IT has no value for are left out, never shown as "None".
    await expect(page.locator("dt", { hasText: "Assigned to" })).toHaveCount(0);
    expect(asked).toEqual([]);
    await shot(page, "item-noimage-1280");
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "item-noimage-390");
  });

  test("a picture that does not load leaves the placeholder, one quiet line, and the rest of the page", async ({ signedInPage: page }) => {
    await page.route("**/api/v1/lookup/snipeit/AT-0001/image*", (route) => route.fulfill({ status: 502, contentType: "application/json", body: "{}" }));
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asset/AT-0001");
    await expect(page.getByRole("img", { name: "Image could not be loaded" })).toBeVisible();
    await expect(page.getByText("The image could not be loaded from Snipe-IT. Everything else is shown.")).toBeVisible();
    await expect(valueOf(page, "Model")).toHaveText("Latitude 7440");
    await expect(page.getByRole("button", { name: "Print now" })).toBeVisible();
    await shot(page, "item-imgerror-1280");
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "item-imgerror-390");
  });

  test("a hub that cannot read the details still prints", async ({ signedInPage: page }) => {
    await page.route("**/api/v1/lookup/snipeit/AT-0001/details", (route) => route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ detail: { error_code: "integration_lookup_failed", error_message: "x" } }) }));
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/asset/AT-0001");
    await expect(page.getByText("The details could not be loaded from Snipe-IT. Printing is not affected.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Print now" })).toBeEnabled();
  });
});
