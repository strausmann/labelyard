// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, lookupIntegrations, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

const SHOTS = process.env.E2E_SHOTS_DIR;
const shot = async (page: Page, name: string, fullPage = false) => {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, name), fullPage });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

test.describe("integrations", () => {
  test("sidebar Snipe-IT, enter 42, the item view opens", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Snipe-IT" }).click();
    await expect(page).toHaveURL(/\/integrations\/snipeit$/);
    await expect(page.getByRole("heading", { level: 1, name: "Snipe-IT" })).toBeVisible();
    await expect(page.getByRole("main").getByText("Configured", { exact: true })).toBeVisible();
    await expect(page.getByRole("searchbox", { name: "Search or enter an ID", exact: true })).toBeFocused();
    await shot(page, "eint-snipeit-desktop-empty.png");

    await page.getByRole("searchbox", { name: "Search or enter an ID", exact: true }).fill("42");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/snipeit\/42$/);
    await expect(page.getByRole("heading", { level: 1, name: "Snipe-IT item" })).toBeVisible();

    // The item is now in the recent list of the start page, and survives a reload.
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Snipe-IT" }).click();
    const recent = page.getByRole("list", { name: "Recently opened" });
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await page.reload();
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await expect(recent.getByText("42")).toBeVisible();
    await shot(page, "eint-snipeit-desktop.png");

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(recent.getByRole("listitem")).toHaveCount(1);
    await shot(page, "eint-snipeit-phone.png");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("the global search offers a lookup per integration and Enter opens the first", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const apps = await lookupIntegrations(page);
    await page.getByRole("combobox", { name: "Search" }).fill("HH-AK0042");
    const options = page.getByRole("option");
    // One lookup per integration come first; an identifier is also offered the search across integrations after them.
    await expect(options.filter({ hasText: /^Look up / })).toHaveCount(apps.length);
    await expect(options).toHaveCount(apps.length + 1);
    await expect(options.first()).toHaveText(`Look up HH-AK0042 in ${apps[0]!.label}`);
    await expect(options.last()).toHaveText("Search all integrations for HH-AK0042");
    await shot(page, "eint-search-desktop.png");

    // On a phone the search is a magnifier that opens a dialog (#320).
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("header").getByRole("button", { name: "Search", exact: true }).click();
    await page.getByRole("dialog", { name: "Search" }).getByRole("combobox", { name: "Search" }).fill("HH-AK0042");
    await expect(options).toHaveCount(apps.length);
    await shot(page, "eint-search-phone.png");
    expect(await noSideScroll(page)).toBe(true);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/lookup/${apps[0]!.name}/HH-AK0042$`));
  });

  test("phone: the Overview has an Integrations tile per app and the start page fits", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    // One tile per configured integration, the sidebar rule (`useConfiguredIntegrations`); the ones with item pages are those with `lookup`.
    const tiles = page.getByRole("region", { name: "Integrations" });
    await expect(tiles).toBeVisible();
    await expect(tiles.getByRole("link")).toHaveCount((await lookupIntegrations(page)).length);
    await tiles.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await shot(page, "eint-overview-phone.png");
    expect(await noSideScroll(page)).toBe(true);

    await tiles.getByRole("link", { name: /Grocy/ }).click();
    await expect(page).toHaveURL(/\/integrations\/grocy$/);
    await expect(page.getByRole("searchbox", { name: "Search or enter an ID", exact: true })).toBeVisible();
    await shot(page, "eint-grocy-phone.png");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("a pasted label link is routed to its item", async ({ signedInPage: page }) => {
    await page.goto("/integrations/grocy");
    const field = page.getByRole("searchbox", { name: "Search or enter an ID", exact: true });
    await field.fill("https://hub.example.invalid/spool/7");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/lookup\/spoolman\/7$/);
    await expect(page.getByRole("heading", { level: 1, name: "Spoolman item" })).toBeVisible();
  });
});


test.describe("Spoolman spool list (#383)", () => {
  // A spool offers Classic, Tower and Swatch only (#503). The P-touch fixture (12 mm) carries Classic alone, so the test
  // runs on the QL fixture, whose status is served with 62 mm loaded (the hub does not poll the mock), as lookup.spec.ts does.
  test.use({ serviceWorkers: "block" });
  test("filters, ticks the spools shown and puts them into the print inbox with the chosen layout", async ({ signedInPage: page }) => {
    const printers = (await (await page.request.get("/api/v1/printers")).json()) as { id: string; name: string }[];
    const ql = printers.find((p) => p.name === "Office QL-820NWB")!;
    await page.route(new RegExp(`/api/v1/printers/${ql.id}/status$`), async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as Record<string, unknown>;
      Object.assign(body, { online: true, polled: true, stale: false, tape_loaded: "62mm", tape_width_mm: 62, last_probe_age_s: 3, note: null });
      await route.fulfill({ response, json: body });
    });
    await page.evaluate((id) => localStorage.setItem("lph.printer", id), ql.id);
    await clearInbox(page.request);
    await page.goto("/integrations/spoolman");
    const list = page.getByRole("list", { name: "All spools" });
    await expect(list.getByRole("listitem")).toHaveCount(7);
    await page.getByRole("searchbox", { name: "Filter this list" }).fill("tecbears");
    await expect(list.getByRole("listitem")).toHaveCount(3);
    await page.getByRole("checkbox", { name: "Select all shown (3)" }).check();
    // The list has its own printer picker, and what it picks is the printer the print inbox opens on (#491).
    const printer = page.getByRole("combobox", { name: "Printer", exact: true });
    await expect(printer).toBeVisible();
    const picked = await printer.inputValue();
    await page.getByRole("combobox", { name: "Layout", exact: true }).selectOption("spool_swatch");
    const preview = page.getByRole("complementary", { name: "Preview" });
    await expect(preview.getByText("Spool label, swatch, for example TecBears PETG Orange.")).toBeVisible();
    await page.getByRole("button", { name: "Add 3 to the print inbox" }).click();
    await page.getByRole("link", { name: "Open the print inbox" }).click();
    const cart = page.getByRole("list", { name: "Print inbox" });
    await expect(cart.getByRole("listitem")).toHaveCount(3);
    // In ID order, each with the layout chosen in the list, and each still changeable.
    await expect(cart.getByRole("link")).toHaveText(["TecBears PETG Orange", "TecBears PLA Matte Black", "TecBears PLA Dual Silk Red/Blue"]);
    await expect(cart.getByRole("combobox", { name: "Layout of TecBears PETG Orange" })).toHaveValue("spool_swatch");
    await expect(page.getByRole("combobox", { name: "Printer", exact: true })).toHaveValue(picked);
    await clearInbox(page.request);
    await page.evaluate(() => localStorage.removeItem("lph.printer"));
  });
});

test.describe("Spoolman list links (#243)", () => {
  test.use({ serviceWorkers: "block" });
  test("a row with a web address opens the spool in Spoolman in a new tab", async ({ signedInPage: page }) => {
    // The mock hub has no public web address; the listing is answered as the hub does once one is set.
    await page.route(/\/api\/v1\/lookup\/spoolman\?/, async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as { items: { id: string; url?: string | null }[] };
      for (const item of body.items) item.url = `https://spools.example.com/spool/show/${item.id}`;
      await route.fulfill({ response, json: body });
    });
    await page.goto("/integrations/spoolman");
    const first = page.getByRole("list", { name: "All spools" }).getByRole("listitem").first();
    const link = first.getByRole("link", { name: /^Open .* in Spoolman \(opens in a new tab\)$/ });
    await expect(link).toBeVisible();
    await expect(link).toHaveAttribute("href", /^https:\/\/spools\.example\.com\/spool\/show\/\d+$/);
    await expect(link).toHaveAttribute("target", "_blank");
    await expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect((await link.boundingBox())!.width).toBeGreaterThanOrEqual(44);
  });

  test("phone: the link stays on screen, 44 px wide, and the list does not scroll sideways", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route(/\/api\/v1\/lookup\/spoolman\?/, async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as { items: { id: string; name: string; url?: string | null }[] };
      // A long name is the case that pushes the link off a narrow row.
      for (const item of body.items) {
        item.name = `${item.name} ${"very long filament name ".repeat(4)}`;
        item.url = `https://spools.example.com/spool/show/${item.id}`;
      }
      await route.fulfill({ response, json: body });
    });
    await page.goto("/integrations/spoolman");
    const first = page.getByRole("list", { name: "All spools" }).getByRole("listitem").first();
    const link = first.getByRole("link", { name: /^Open .* in Spoolman \(opens in a new tab\)$/ });
    await expect(link).toBeVisible();
    const box = (await link.boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(44);
    expect(box.height).toBeGreaterThanOrEqual(44);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
});

test.describe("Spoolman label fields", () => {
  test("the Spoolman label fields keep a changed key", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/spoolman/labels");
    const card = page.getByRole("group", { name: "Label fields" });
    const field = card.getByRole("textbox", { name: "Pressure advance field" });
    await expect(field).toHaveValue("flowdynamics");
    await field.fill("pa_k");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByText("Saved")).toBeVisible();
    await shot(page, "t15h-spoolman-fields-1280.png", true);

    await page.reload();
    await expect(card.getByRole("textbox", { name: "Pressure advance field" })).toHaveValue("pa_k");

    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "t15h-spoolman-fields-390.png", true);
    expect(await noSideScroll(page)).toBe(true);

    // Back to the default, so other specs see the shipped key.
    await card.getByRole("textbox", { name: "Pressure advance field" }).fill("flowdynamics");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card.getByText("Saved")).toBeVisible();
  });
});
