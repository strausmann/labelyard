// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { APIRequestContext, Locator, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, test } from "./fixtures";

const SHOTS = process.env.E2E_SHOTS_DIR;
/** Light and dark, one file each (`name-light.png`, `name-dark.png`); the page ends up light again. */
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.screenshot({ path: resolve(SHOTS, name.replace(/\.png$/, `-${scheme}.png`)) });
  }
  await page.emulateMedia({ colorScheme: "light" });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

/** Switches which fake integrations fail their search (`backend/tests/e2e_app.py`, `/__e2e/search-state`). */
const searchDown = async (request: APIRequestContext, down: string[]) => {
  const answer = await request.post(`${MAIN.url}/__e2e/search-state`, { data: { down } });
  expect(answer.ok(), await answer.text()).toBe(true);
};

const TOP_FIELD = { name: "Search", exact: true } as const;
/** Types into the top-bar field and takes its first suggestion, "Search all integrations for …": the dialog opens with the text. */
const openSearch = async (page: Page, text: string) => {
  await page.getByRole("combobox", TOP_FIELD).fill(text);
  await page.getByRole("option", { name: `Search all integrations for ${text}` }).click();
  await expect(page.getByRole("dialog", { name: "Search" }).getByRole("combobox", TOP_FIELD)).toHaveValue(text);
};
/** The box the results are in: the dialog of a desktop (opened by typing in the top bar), the sheet of a phone. */
const region = (scope: Page | Locator, name: string) => scope.getByRole("region", { name, exact: true });

test.describe("search across integrations", () => {
  test.afterEach(async ({ signedInPage: page }) => {
    await searchDown(page.request, []);
  });

  test("a word lists the integrations that have it, with honest counts, and Show all opens the integration with the text", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    // "de" is in six Snipe-IT items (four assets, two locations) and the answer carries the first five.
    await openSearch(page, "de");
    const snipe = region(page, "Snipe-IT");
    await expect(snipe).toBeVisible();
    await expect(snipe.getByText("6 results")).toBeVisible();
    await expect(snipe.getByRole("listitem")).toHaveCount(5);
    // The locations come first and have no picture; the assets do.
    await expect(snipe.locator("img").first()).toHaveAttribute("src", /\/api\/v1\/lookup\/snipeit\/.+\/image\?size=thumb$/);
    await expect(page.getByTestId("all-results-summary")).toContainText(/\d+\+? results? in \d+ integrations?/);
    // The mockup's dialog: its own field with the text carried over, a Close button and the key hints.
    const dialog = page.getByRole("dialog", { name: "Search" });
    await expect(dialog.getByRole("combobox", TOP_FIELD)).toHaveValue("de");
    await expect(dialog.getByRole("button", { name: "Close" })).toBeVisible();
    await expect(dialog.getByText("move")).toBeVisible();
    const frame = (await dialog.boundingBox())!;
    expect(frame.width).toBeLessThanOrEqual(760);
    expect(frame.x).toBeGreaterThan(200);
    await shot(page, "search-all-results-1280.png");

    await snipe.getByRole("link", { name: "Show all 6" }).click();
    await expect(page).toHaveURL(/\/integrations\/snipeit\?q=de$/);
    // The text filters the page's list (which pages through every match); the search field above stays empty, and the
    // dialog closing does not take the focus back from the filter.
    const filter = page.getByRole("searchbox", { name: "Filter this list", exact: true });
    await expect(filter).toHaveValue("de");
    await expect(page.getByRole("searchbox", { name: "Search or enter an ID", exact: true })).toHaveValue("");
    await expect(page.getByRole("list", { name: "All items" }).getByRole("listitem")).toHaveCount(6);
    await expect(page.getByText("6 matches")).toBeVisible();
    await expect(filter).toBeFocused();
    await expect(page.getByRole("heading", { name: "All items" })).toBeInViewport();
    await shot(page, "show-all-page-1280.png");
  });

  /** The Snipe-IT listing with `count` invented assets, paged like the hub (the fakes have only a handful). */
  const manyAssets = (page: Page, count: number) =>
    page.route(/\/api\/v1\/lookup\/snipeit\?/, async (route) => {
      const url = new URL(route.request().url());
      const number = Number(url.searchParams.get("page") ?? 1);
      const size = Number(url.searchParams.get("page_size") ?? 50);
      const items = Array.from({ length: count }, (_, index) => ({ id: `AT-${1001 + index}`, name: `Dell Latitude ${index + 1}`, detail: null, location: null, url: null }));
      await route.fulfill({ json: { app: "snipeit", items: items.slice((number - 1) * size, number * size), page: number, page_size: size, total: count, truncated: false } });
    });

  test("on a phone, more than 50 matches are reachable to the last one, without a keyboard opening, and back leaves the page", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    // `pointer: fine` is what the page asks to know whether a keyboard would cover it.
    await page.addInitScript(() => {
      const real = window.matchMedia.bind(window);
      window.matchMedia = (query) => (query === "(pointer: fine)" ? ({ ...real(query), matches: false } as MediaQueryList) : real(query));
    });
    await manyAssets(page, 60);
    await page.goto("/");
    await page.goto("/integrations/snipeit?q=Dell");
    const heading = page.getByRole("heading", { name: "All items" });
    await expect(heading).toBeFocused();
    await expect(heading).toBeInViewport();
    const rows = page.getByRole("list", { name: "All items" }).getByRole("listitem");
    await expect(rows).toHaveCount(50);
    await expect(page.getByText("60 matches")).toBeVisible();
    await page.getByRole("button", { name: "Show more" }).click();
    await expect(rows).toHaveCount(60);
    await expect(page.getByRole("link", { name: "Dell Latitude 60", exact: true })).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);

    await page.getByRole("searchbox", { name: "Filter this list", exact: true }).fill("Latitude");
    await expect(page).toHaveURL(/\/integrations\/snipeit\?q=Latitude$/);
    await page.goBack();
    await expect(page).toHaveURL(/\/$/);
  });

  test("more than 50 typed matches say so and lead to the list below", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await manyAssets(page, 120);
    await page.goto("/integrations/snipeit");
    const field = page.getByRole("searchbox", { name: "Search or enter an ID", exact: true });
    await field.fill("Dell");
    await expect(page.getByText("Only the first 50 are shown here.")).toBeVisible();
    await page.getByRole("button", { name: "Show all 120 in the list below" }).click();
    await expect(field).toHaveValue("");
    const filter = page.getByRole("searchbox", { name: "Filter this list", exact: true });
    await expect(filter).toHaveValue("Dell");
    await expect(filter).toBeFocused();
    await expect(page.getByRole("heading", { name: "All items" })).toBeInViewport();
    await expect(page.getByText("120 matches")).toBeVisible();
    await expect(page).toHaveURL(/\?q=Dell$/);
  });

  test("the arrow keys move over the hits, Enter opens the focused one, and Enter on a plain name opens the first", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openSearch(page, "Dell");
    const dialog = page.getByRole("dialog", { name: "Search" });
    const rows = region(dialog, "Snipe-IT").getByRole("listitem");
    await expect(rows).toHaveCount(4);
    await expect(rows.nth(0).getByRole("link")).toHaveAttribute("aria-current", "true");
    await page.keyboard.press("ArrowDown");
    await expect(rows.nth(1).getByRole("link")).toHaveAttribute("aria-current", "true");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/AT-0002$/);
    await expect(dialog).toBeHidden();

    await page.goto("/");
    // Enter in the top bar takes its first suggestion (the dialog), Enter in the dialog opens the first hit.
    await page.getByRole("combobox", TOP_FIELD).fill("Dell");
    await expect(page.getByRole("option", { name: "Search all integrations for Dell" })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
    await expect(dialog.getByRole("combobox", TOP_FIELD)).toHaveValue("Dell");
    await expect(rows).toHaveCount(4);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/AT-0001$/);
  });

  test("an asset tag lists its item first and not again in its group", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openSearch(page, "AT-0001");
    const exact = region(page, "Exact match");
    await expect(exact).toBeVisible();
    await expect(exact.getByRole("listitem")).toHaveCount(1);
    await expect(exact.getByText("Dell Latitude 7440")).toBeVisible();
    await expect(exact.getByText(/Snipe-IT/)).toBeVisible();
    await expect(page.getByText("Dell Latitude 7440")).toHaveCount(1);
    await expect(region(page, "Snipe-IT")).toHaveCount(0);
    await shot(page, "search-all-exact-1280.png");
  });

  test("a number that two integrations know lists both items as exact matches", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openSearch(page, "12");
    const exact = region(page, "Exact match");
    await expect(exact).toBeVisible();
    await expect.poll(() => exact.getByRole("listitem").count()).toBeGreaterThanOrEqual(2);
    await expect(exact).toContainText("Grocy");
    await expect(exact).toContainText("Spoolman");
  });

  test("an integration that does not answer is a calm notice; Search again asks only that one", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await searchDown(page.request, ["grocy"]);
    // "il" is in Grocy's "Olive oil" and in three Spoolman spools ("Silk", "Filament").
    await openSearch(page, "il");
    const notice = page.getByRole("note").filter({ hasText: "Grocy did not answer in time." });
    await expect(notice).toBeVisible();
    await expect(notice).toContainText("The other integrations are shown.");
    await expect(region(page, "Spoolman").getByRole("listitem")).toHaveCount(3);
    await expect(region(page, "Grocy").getByText("Not searched this time. This is not “no results”.")).toBeVisible();
    await shot(page, "search-all-partial-1280.png");

    await searchDown(page.request, []);
    const asked: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (url.pathname === "/api/v1/lookup/search") asked.push(url.searchParams.get("apps") ?? "all");
    });
    await notice.getByRole("button", { name: "Search Grocy again" }).click();
    await expect(region(page, "Grocy").getByText("Olive oil")).toBeVisible();
    await expect(notice).toHaveCount(0);
    // Only Grocy was asked, and Spoolman's rows are still there.
    expect(asked).toEqual(["grocy"]);
    await expect(region(page, "Spoolman").getByRole("listitem")).toHaveCount(3);
  });

  test("every integration down says so and can be asked again; no match says which were asked", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    // Kept is the real plugin on its own fake; the control wraps it too, so nothing answers.
    await searchDown(page.request, ["snipeit", "grocy", "spoolman", "kept"]);
    await openSearch(page, "dell");
    const alert = page.getByRole("dialog", { name: "Search" }).getByRole("alert");
    await expect(alert).toContainText("No integration answered.");
    await expect(page.getByTestId("all-results-summary")).toHaveText("No integration answered");
    await shot(page, "search-all-down-1280.png");
    await searchDown(page.request, []);
    await alert.getByRole("button", { name: "Search again" }).click();
    await expect(region(page, "Snipe-IT")).toBeVisible();
    await expect(alert).toHaveCount(0);

    await page.getByRole("dialog", { name: "Search" }).getByRole("combobox", TOP_FIELD).fill("zqxw");
    await expect(page.getByRole("heading", { name: "No results for “zqxw”" })).toBeVisible();
    await shot(page, "search-all-none-1280.png");
  });

  test("on a phone the search is a sheet that fills the height, and the field and the first result stay visible with the keyboard open", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "Search", exact: true }).click();
    const sheet = page.getByRole("dialog", { name: "Search" });
    await expect(sheet).toBeVisible();
    const field = sheet.getByRole("combobox", TOP_FIELD);
    await expect(field).toBeFocused();
    await field.fill("de");
    await expect(region(sheet, "Snipe-IT")).toBeVisible();
    // Full height: the sheet reaches from the top of the screen nearly to its bottom.
    const box = (await sheet.boundingBox())!;
    expect(box.y).toBeLessThanOrEqual(16);
    expect(box.y + box.height).toBeGreaterThanOrEqual(844 - 16);
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "search-all-sheet-390.png");

    // 420 px is what is left of the phone once the on-screen keyboard is open. This simulates the keyboard by the
    // viewport height only (layout viewport and visual viewport shrink together); it proves the sheet stays inside the
    // visible area, not how Safari moves `visualViewport` (that is covered by short-viewport.spec.ts's stand-in).
    await page.setViewportSize({ width: 390, height: 420 });
    await expect(sheet).toBeVisible();
    const view = { top: 0, bottom: 420 };
    const inSight = async (what: Locator) => {
      const b = (await what.boundingBox())!;
      return b.y >= view.top - 1 && b.y + b.height <= view.bottom + 1;
    };
    expect(await inSight(field)).toBe(true);
    expect(await inSight(sheet.getByRole("button", { name: "Close" }))).toBe(true);
    const firstRow = region(sheet, "Snipe-IT").getByRole("listitem").first();
    expect(await inSight(firstRow)).toBe(true);
    await shot(page, "search-all-sheet-390x420.png");
    // The rest of the results scrolls inside the sheet, not the page.
    expect(await noSideScroll(page)).toBe(true);
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
  });

  test("the phone sheet in its other states", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const open = async (text: string) => {
      await page.getByRole("button", { name: "Search", exact: true }).click();
      const sheet = page.getByRole("dialog", { name: "Search" });
      await sheet.getByRole("combobox", TOP_FIELD).fill(text);
      return sheet;
    };
    let sheet = await open("AT-0001");
    await expect(region(sheet, "Exact match")).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "search-all-sheet-exact-390.png");
    await sheet.getByRole("button", { name: "Close" }).click();
    await expect(sheet).toBeHidden();

    await searchDown(page.request, ["grocy"]);
    sheet = await open("il");
    await expect(sheet.getByRole("note")).toContainText("Grocy did not answer in time.");
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "search-all-sheet-partial-390.png");
    await sheet.getByRole("button", { name: "Close" }).click();
    await expect(sheet).toBeHidden();

    await searchDown(page.request, ["snipeit", "grocy", "spoolman"]);
    sheet = await open("zzqq");
    await expect(sheet.getByRole("note").first()).toBeVisible();
    await shot(page, "search-all-sheet-down-390.png");
    await sheet.getByRole("button", { name: "Close" }).click();
    await expect(sheet).toBeHidden();

    await searchDown(page.request, []);
    sheet = await open("zqxw");
    await expect(sheet.getByRole("heading", { name: "No results for “zqxw”" })).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "search-all-sheet-none-390.png");
  });
});
