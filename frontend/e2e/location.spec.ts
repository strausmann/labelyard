// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { APIRequestContext, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

// 1.9.0 P4 (#236): a scanned Snipe-IT location label opens the location page. The fake Snipe-IT holds two locations
// (`DE-HAM-01` with three assets, its child `DE-HAM-01-A` with one); `POST /__e2e/location-state` makes the route answer
// like Snipe-IT would in each of the five drawn states.

const SHOTS = process.env.E2E_SHOTS_DIR;
/** Light and dark, one file each; the page ends up light again. */
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  const { width } = page.viewportSize()!;
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.screenshot({ path: resolve(SHOTS, `${name}-${width}-${scheme}.png`), fullPage: true });
  }
  await page.emulateMedia({ colorScheme: "light" });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

type State = "ok" | "several" | "notfound" | "down" | "too-broad";
const locationState = async (request: APIRequestContext, state: State, truncated = false) => {
  const answer = await request.post(`${MAIN.url}/__e2e/location-state`, { data: { state, truncated } });
  expect(answer.ok(), await answer.text()).toBe(true);
};

const bar = (page: Page) => page.getByRole("region", { name: "Selection" });
const count = (page: Page) => bar(page).getByRole("status");
const row = (page: Page, name: string) => page.getByRole("checkbox", { name: new RegExp(`^Select ${name} `) });

test.describe("Snipe-IT location page", () => {
  test.beforeEach(async ({ signedInPage: page }) => {
    await locationState(page.request, "ok");
    await clearInbox(page.request);
  });
  test.afterEach(async ({ signedInPage: page }) => {
    await locationState(page.request, "ok");
    await clearInbox(page.request);
  });

  for (const size of [
    { width: 1280, height: 900 },
    { width: 390, height: 844 },
  ]) {
    test(`default state at ${size.width}: the assets, the count and no side scroll`, async ({ signedInPage: page }) => {
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM-01");
      const title = page.getByRole("heading", { level: 1 });
      await expect(title).toContainText("DE-HAM-01 — Server room");
      await expect(page.getByText("Hamburg site · 3 assets here")).toBeVisible();
      await expect(page.getByRole("link", { name: "Open in Snipe-IT" })).toHaveAttribute("href", "https://assets.example.invalid/locations/1");
      await expect(page.getByRole("heading", { level: 2, name: "Assets here" })).toBeVisible();
      await expect(row(page, "Dell Latitude 7440")).toBeVisible();
      await expect(page.getByText("3 of 3 shown")).toBeVisible();
      await expect(count(page)).toHaveText("0 of 3 selected");
      // The sub-location is a link to its own page.
      await expect(page.getByRole("link", { name: /Rack A/ })).toHaveAttribute("href", "/loc/2");
      await row(page, "Dell Latitude 7440").check();
      await row(page, "Dell Precision 5680").check();
      await expect(count(page)).toHaveText("2 of 3 selected");
      // Some rows ticked: the box is mixed, as a browser says it (aria "mixed").
      expect(await page.getByRole("checkbox", { name: "Select all" }).evaluate((box: HTMLInputElement) => box.indeterminate)).toBe(true);
      await shot(page, "location-default");
      expect(await noSideScroll(page)).toBe(true);
    });

    test(`sub-locations state at ${size.width}: the child assets show their place`, async ({ signedInPage: page }) => {
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM-01");
      await expect(page.getByText("3 of 3 shown")).toBeVisible();
      await page.getByRole("switch", { name: "Include sub-locations" }).check({ force: true });
      await expect(page.getByText("Includes the assets of 1 sub-location. Their location is shown after each asset.")).toBeVisible();
      await expect(page.getByText("4 of 4 shown")).toBeVisible();
      await expect(row(page, "Dell Dock WD22TB4").locator("xpath=ancestor::li")).toContainText("AT-0004 · WD22TB4 · DE-HAM-01-A");
      await expect(row(page, "Dell Latitude 7440").locator("xpath=ancestor::li")).not.toContainText("· DE-HAM-01");
      await expect(count(page)).toHaveText("0 of 4 selected");
      await shot(page, "location-sublocations");
      expect(await noSideScroll(page)).toBe(true);
    });

    test(`several state at ${size.width}: it asks which location`, async ({ signedInPage: page }) => {
      await locationState(page.request, "several");
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM");
      await expect(page.getByRole("heading", { level: 1, name: "Which location?" })).toBeVisible();
      await expect(page.getByText(/Two locations in Snipe-IT carry the code/)).toBeVisible();
      await expect(page.getByRole("link", { name: /^Open DE-HAM-01 Server room/ })).toHaveAttribute("href", "/loc/1");
      await expect(page.getByRole("link", { name: /^Open DE-HAM-01 Annex/ })).toHaveAttribute("href", "/loc/3");
      await shot(page, "location-several");
      expect(await noSideScroll(page)).toBe(true);
    });

    test(`notfound state at ${size.width}: a real search found nothing, and it says so`, async ({ signedInPage: page }) => {
      await locationState(page.request, "notfound");
      await page.setViewportSize(size);
      await page.goto("/loc/SH-Z99");
      await expect(page.getByRole("heading", { level: 1, name: "No location with this code" })).toBeVisible();
      await expect(page.getByRole("note")).toContainText("No location in Snipe-IT has the code “SH-Z99”.");
      await expect(page.getByRole("link", { name: "Search Snipe-IT" })).toHaveAttribute("href", "/integrations/snipeit?q=SH-Z99");
      await shot(page, "location-notfound");
      expect(await noSideScroll(page)).toBe(true);
    });

    test(`down state at ${size.width}: Snipe-IT could not be reached, which is not not found`, async ({ signedInPage: page }) => {
      await locationState(page.request, "down");
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM-01");
      await expect(page.getByRole("heading", { level: 1, name: "Snipe-IT could not be reached" })).toBeVisible();
      await expect(page.getByRole("note")).toContainText("This is not “not found”.");
      await expect(page.getByText("No location in Snipe-IT")).toHaveCount(0);
      await shot(page, "location-down");
      expect(await noSideScroll(page)).toBe(true);
      // Try again asks again; once Snipe-IT answers the page shows the location.
      await locationState(page.request, "ok");
      await page.getByRole("button", { name: "Try again" }).click();
      await expect(page.getByRole("heading", { level: 1 })).toContainText("DE-HAM-01 — Server room");
    });
  }

  test("a code that is too short gets the calm notice, not the down state", async ({ signedInPage: page }) => {
    await locationState(page.request, "too-broad");
    await page.goto("/loc/DE");
    await expect(page.getByRole("heading", { level: 1, name: "The code is too short for Snipe-IT" })).toBeVisible();
    await expect(page.getByText(/could not be reached/)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
  });

  test("text that cannot be a code is not sent to Snipe-IT, and the page does not say it searched", async ({ signedInPage: page }) => {
    await page.goto("/loc/a%20b");
    await expect(page.getByRole("heading", { level: 1, name: "This is not a location code" })).toBeVisible();
    await expect(page.getByText("It was not sent to Snipe-IT.")).toBeVisible();
    await expect(page.getByText(/No location in Snipe-IT/)).toHaveCount(0);
  });

  test("a truncated answer says the list is not complete", async ({ signedInPage: page }) => {
    await locationState(page.request, "ok", true);
    await page.goto("/loc/DE-HAM-01");
    await expect(page.getByText(/The list is not complete: the hub reads at most 1000 assets and 200 sub-locations per request\./)).toBeVisible();
  });

  test("select all by keyboard, add to the print inbox, and the lines are there", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/loc/DE-HAM-01");
    await expect(count(page)).toHaveText("0 of 3 selected");
    await page.getByRole("checkbox", { name: "Select all" }).focus();
    await page.keyboard.press("Space");
    await expect(count(page)).toHaveText("3 of 3 selected");
    await row(page, "Dell Precision 5680").focus();
    await page.keyboard.press("Space");
    await expect(count(page)).toHaveText("2 of 3 selected");
    await page.getByRole("button", { name: "Add to print inbox" }).click();
    await expect(page.getByText(/Added 2 to the print inbox/)).toBeVisible();
    await expect(count(page)).toHaveText("0 of 3 selected");
    await page.getByRole("link", { name: "Open the print inbox" }).click();
    await expect(page).toHaveURL(/\/inbox$/);
    // The lines the hub holds are the two that stayed ticked, by their ids (the page shows each line's own title).
    const inbox = (await (await page.request.get("/api/v1/inbox")).json()) as { items: { source_app: string; item_ref: string }[] };
    expect(inbox.items.map((l) => `${l.source_app}:${l.item_ref}`).sort()).toEqual(["snipeit:AT-0001", "snipeit:AT-0003"]);
  });

  test("print the selected assets and the location's own label", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/loc/DE-HAM-01");
    await row(page, "Dell Latitude 7440").check();
    await row(page, "Dell UltraSharp U2723QE").check();
    await page.getByRole("button", { name: "Print 2 labels" }).click();
    await expect(page.getByText(/Sent to Workshop PT-P750W/)).toBeVisible();
    await page.getByRole("link", { name: "View the job" }).click();
    await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);

    await page.goto("/loc/DE-HAM-01");
    await page.getByRole("button", { name: "Print a label for this location" }).click();
    await expect(page.getByText(/Sent to Workshop PT-P750W/)).toBeVisible();
  });

  test("switching the sub-locations drops the ticks and says so", async ({ signedInPage: page }) => {
    await page.goto("/loc/DE-HAM-01");
    await row(page, "Dell Latitude 7440").check();
    await page.getByRole("switch", { name: "Include sub-locations" }).check({ force: true });
    await expect(page.getByText("4 of 4 shown")).toBeVisible();
    await expect(page.getByText("The selection was cleared because the list changed.")).toBeVisible();
    await expect(count(page)).toHaveText("0 of 4 selected");
    await expect(page.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();
  });

  test("a sub-location opens its own page, with its parent named", async ({ signedInPage: page }) => {
    await page.goto("/loc/DE-HAM-01");
    await page.getByRole("link", { name: /Rack A/ }).click();
    await expect(page).toHaveURL(/\/loc\/2$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("DE-HAM-01-A — Rack A");
    await expect(page.getByText("DE-HAM-01 Server room · 1 asset here")).toBeVisible();
  });
});
