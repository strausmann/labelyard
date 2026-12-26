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
const locationState = async (request: APIRequestContext, state: State, truncated = false, extraAssets = 0) => {
  const answer = await request.post(`${MAIN.url}/__e2e/location-state`, { data: { state, truncated, extra_assets: extraAssets } });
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
      await expect(page.getByRole("heading", { level: 1, name: "No location with this code or ID" })).toBeVisible();
      await expect(page.getByRole("note")).toContainText("No location in Snipe-IT has the code or ID “SH-Z99”.");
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
    await expect(page.getByText(/The list is not complete: the hub reads at most 1000 assets and 200 sub-locations, and makes at most 24 reads of Snipe-IT, per request\./)).toBeVisible();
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

  for (const size of [
    { width: 1280, height: 900 },
    { width: 390, height: 844 },
  ]) {
    test(`where it prints at ${size.width}: one line, the controls behind Change, and a page printer says why`, async ({ signedInPage: page }) => {
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM-01");
      await row(page, "Dell Latitude 7440").check();
      const line = page.getByTestId("print-line");
      await expect(line).toContainText("Prints on Workshop PT-P750W");
      const tapeAndLayout = line.getByText("12 mm tape · QR code, code and title");
      await expect(tapeAndLayout).toBeVisible();
      if (size.width >= 640) {
        // One line of text on a wide screen, so the bar does not grow over the rows.
        expect((await line.boundingBox())!.height).toBeLessThan(28);
      } else {
        // Two lines on a phone, and neither is cut: what is shown is the whole of it, not only what the title would say.
        const cut = await line.evaluate((el) => Array.from(el.querySelectorAll("span")).some((s) => s.scrollWidth > s.clientWidth + 1 && getComputedStyle(s).display !== "none" && getComputedStyle(s).textOverflow === "ellipsis"));
        expect(cut).toBe(false);
        await expect(tapeAndLayout).toBeInViewport({ ratio: 1 });
        expect((await line.boundingBox())!.height).toBeLessThan(52);
      }
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, "location-print-line");

      await page.getByRole("button", { name: "Change printer and layout" }).click();
      const dialog = page.getByRole("dialog", { name: "Printer and layout" });
      await expect(dialog.getByRole("combobox", { name: "Printer" })).toBeVisible();
      await expect(dialog.getByRole("combobox", { name: "Layout" })).toBeVisible();
      await expect(dialog).toBeInViewport({ ratio: 1 });
      expect(await noSideScroll(page)).toBe(true);
      await shot(page, "location-print-controls");
      await dialog.getByRole("combobox", { name: "Layout" }).selectOption("qr_only");
      await expect(line).toContainText("QR code only");
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
      await page.getByRole("button", { name: "Print 1 label" }).click();
      await expect(page.getByText(/Sent to Workshop PT-P750W/)).toBeVisible();

      // A page printer prints onto sheets from the print inbox: the buttons are off, the line says why and what to use.
      const printers = (await (await page.request.get("/api/v1/printers")).json()) as { id: string; name: string }[];
      const pagePrinter = printers.find((p) => p.name === "Office page printer")!.id;
      await page.evaluate((id) => localStorage.setItem("lph.printer", id), pagePrinter);
      try {
        await page.reload();
        await row(page, "Dell Latitude 7440").check();
        await expect(line).toContainText("Office page printer is a page printer: it prints onto sheets from the print inbox. Use “Add to print inbox”.");
        await expect(page.getByRole("button", { name: "Print 1 label" })).toBeDisabled();
        await expect(page.getByRole("button", { name: "Print a label for this location" })).toBeDisabled();
        await expect(page.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
        expect(await noSideScroll(page)).toBe(true);
        await shot(page, "location-print-page-printer");
      } finally {
        await page.evaluate(() => localStorage.removeItem("lph.printer"));
      }
    });

    test(`a long list at ${size.width}: the result of a press is in sight at the end of the list`, async ({ signedInPage: page }) => {
      await locationState(page.request, "ok", false, 47);
      await page.setViewportSize(size);
      await page.goto("/loc/DE-HAM-01");
      await expect(page.getByText("50 of 50 shown")).toBeVisible();
      await page.getByRole("checkbox", { name: "Select all" }).check();
      await expect(count(page)).toHaveText("50 of 50 selected");
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      const pressed = Date.now();
      await page.getByRole("button", { name: "Add to print inbox" }).click();
      const added = page.getByText(/Added 50 to the print inbox/);
      await expect(added).toBeVisible();
      // One request for the fifty lines (the hub stores them or none): well inside the five seconds an expectation waits.
      const took = Date.now() - pressed;
      process.stdout.write(`add of 50 lines at ${size.width}: ${took} ms\n`);
      expect(took).toBeLessThan(4000);
      await expect(added).toBeInViewport({ ratio: 1 });
      // The same for a print and for a refusal-free label print, with the page still scrolled to the end.
      await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      await page.getByRole("button", { name: "Print a label for this location" }).click();
      const sent = page.getByText(/Sent to Workshop PT-P750W/);
      await expect(sent).toBeVisible();
      await expect(sent).toBeInViewport({ ratio: 1 });
    });
  }

  test("Select all 100 works against the hub's own page-size limit, and a list of 101 offers none", async ({ signedInPage: page }) => {
    await locationState(page.request, "ok", false, 97);
    await page.goto("/loc/DE-HAM-01");
    await expect(page.getByText("1–50 of 100 shown")).toBeVisible();
    await page.getByRole("checkbox", { name: "Select all" }).check();
    await page.getByRole("button", { name: "Select all 100 assets" }).click();
    await expect(count(page)).toHaveText("100 of 100 selected, 50 of them on the other page");
    // Unticking the box clears the whole selection, the part on the other page included.
    await page.getByRole("checkbox", { name: "Select all" }).uncheck();
    await expect(count(page)).toHaveText("0 of 100 selected");
    await expect(page.getByRole("button", { name: "Add to print inbox" })).toBeDisabled();

    await locationState(page.request, "ok", false, 98);
    await page.goto("/loc/DE-HAM-01");
    await expect(page.getByText("1–50 of 101 shown")).toBeVisible();
    await page.getByRole("checkbox", { name: "Select all" }).check();
    await expect(page.getByRole("button", { name: /^Select all 101/ })).toHaveCount(0);
    await expect(page.getByText("A selection covers the assets of this page, up to 50.")).toBeVisible();
  });

  test("a sub-location opens its own page, with its parent named", async ({ signedInPage: page }) => {
    await page.goto("/loc/DE-HAM-01");
    await page.getByRole("link", { name: /Rack A/ }).click();
    await expect(page).toHaveURL(/\/loc\/2$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("DE-HAM-01-A — Rack A");
    await expect(page.getByText("DE-HAM-01 Server room · 1 asset here")).toBeVisible();
  });
});
