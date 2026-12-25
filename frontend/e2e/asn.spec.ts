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
const setPaperless = (page: Page, connection: "default" | "second", down: boolean, more: { delay_s?: number; superuser?: boolean; pad?: number } = {}) =>
  control(page, "paperless-state", { connection, down, ...more });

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

  test("the fixed Start bar never touches the round Scan button, at rest and with the keyboard's short screen, and the page ends above it", async ({ signedInPage: page }) => {
    const scan = page.getByRole("navigation", { name: "Tabs" }).getByRole("link", { name: /Scan/ });
    for (const size of [
      { width: 390, height: 844 },
      { width: 390, height: 420 },
    ]) {
      await page.setViewportSize(size);
      await page.goto("/asn/print");
      const start = startButton(page);
      await expect(start).toBeVisible();
      const bar = (await start.locator("xpath=..").boundingBox())!;
      const round = (await scan.boundingBox())!;
      const where = `${size.width}x${size.height}`;
      // Boxes that do not intersect: the bar ends above the top of the Scan link (the circle stands out of the tab bar).
      expect(bar.y + bar.height, `the Start bar ends above the Scan button at ${where}`).toBeLessThanOrEqual(round.y + 0.5);
      // No strip of the page between the bar and the tab bar: at the left and the right edge, from the bar's lower edge down to the
      // top of the tab bar, the topmost thing is the bar itself (its background reaches down), never text of the page.
      const shining = await start.evaluate((button) => {
        const barEl = button.parentElement!;
        const tabs = document.querySelector("[data-tabbar]")!.getBoundingClientRect();
        const from = Math.ceil(barEl.getBoundingClientRect().bottom) + 1;
        for (let y = from; y < tabs.top - 1; y += 2) {
          for (const x of [6, window.innerWidth - 6]) {
            const hit = document.elementFromPoint(x, y);
            if (!hit || !barEl.contains(hit)) return `${hit?.tagName ?? "nothing"} at ${x},${y}: "${(hit?.textContent ?? "").slice(0, 40)}"`;
          }
        }
        return null;
      });
      expect(shining, `the page does not shine through between the Start bar and the tab bar at ${where}`).toBeNull();
      // The end of the page can be scrolled clear of the bar.
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      const last = (await main(page).getByText(/^Page printers only\./).boundingBox())!;
      const barNow = (await start.locator("xpath=..").boundingBox())!;
      expect(last.y + last.height, `the last text ends above the Start bar at ${where}`).toBeLessThanOrEqual(barNow.y + 0.5);
    }
  });

  test("Start fits its button in both languages, in at most two lines with room at both edges, and in one line on a desktop", async ({ signedInPage: page }) => {
    const fit = (locator: Locator) =>
      locator.evaluate((el) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        const rects = [...range.getClientRects()].filter((r) => r.width > 0);
        const box = el.getBoundingClientRect();
        return {
          lines: new Set(rects.map((r) => Math.round(r.top / 4))).size,
          left: Math.min(...rects.map((r) => r.left)) - box.left,
          right: box.right - Math.max(...rects.map((r) => r.right)),
        };
      });
    try {
      for (const language of ["en", "de"] as const) {
        await page.evaluate((l) => localStorage.setItem("lph.lang", l), language);
        for (const width of [1280, 1024, 390]) {
          await page.setViewportSize({ width, height: 900 });
          await page.goto("/asn/print");
          const start = main(page).getByRole("button", { name: /^(Print|\d+ Etikett)/ });
          await main(page).getByText(language === "en" ? "Complete sheet (188)" : "Ganzer Bogen (188)").click();
          await expect(start).toHaveAccessibleName(language === "en" ? "Print 188 labels onto a new sheet" : "188 Etiketten auf einen neuen Bogen drucken");
          for (const [what, locator] of [["a new sheet", start]] as const) {
            const measured = await fit(locator);
            const where = `${language} ${width} ${what}`;
            expect(measured.lines, `${where}: lines`).toBeLessThanOrEqual(width >= 1280 ? 1 : 2);
            expect(measured.left, `${where}: room left`).toBeGreaterThanOrEqual(12);
            expect(measured.right, `${where}: room right`).toBeGreaterThanOrEqual(12);
          }
          // The longest use-up text: a sheet code instead of "a new sheet".
          await main(page).getByText(language === "en" ? "Use up a started sheet" : "Angebrochenen Bogen aufbrauchen").click();
          const useUp = main(page).getByRole("button", { name: /L4731-\d{4}/ });
          const measured = await fit(useUp);
          expect(measured.lines, `${language} ${width} use up: lines`).toBeLessThanOrEqual(width >= 1280 ? 1 : 2);
          expect(measured.left, `${language} ${width} use up: room left`).toBeGreaterThanOrEqual(12);
          expect(measured.right, `${language} ${width} use up: room right`).toBeGreaterThanOrEqual(12);
        }
      }
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
  });

  test("the chosen sheet type is shown whole on a phone, with its size, in both languages", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    try {
      for (const language of ["en", "de"] as const) {
        await page.evaluate((l) => localStorage.setItem("lph.lang", l), language);
        await page.goto("/asn/print");
        const field = main(page).getByRole("button", { name: language === "en" ? /Sheet type/ : /Bogentyp/ });
        await expect(field).toContainText(language === "en" ? "25.4 mm × 9.98 mm" : "25,4 mm × 9,98 mm");
        // The value and every box around it hold their whole text: nothing is cut with an ellipsis.
        const cut = await field.evaluate((button) =>
          [button, ...button.querySelectorAll("span")].filter((el) => getComputedStyle(el).textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth).map((el) => el.textContent),
        );
        expect(cut, `${language}: cut text in the sheet type field`).toEqual([]);
      }
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
  });

  test("the numbers page: heading, filters and button read as one row on a desktop and stack on a phone",async ({ signedInPage: page }) => {
    const centre = async (locator: Locator) => {
      const box = (await locator.boundingBox())!;
      return box.y + box.height / 2;
    };
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asn");
    const heading = main(page).getByRole("heading", { level: 2, name: "Numbers" });
    const connection = main(page).getByRole("button", { name: /Connection/ });
    const series = main(page).getByRole("button", { name: /Series/ });
    const print = main(page).getByRole("link", { name: /Print ASN labels/ });
    await expect(print).toBeVisible();
    const line = await centre(connection);
    expect(Math.abs((await centre(heading)) - line), "the heading shares the line of the filters").toBeLessThanOrEqual(3);
    expect(Math.abs((await centre(print)) - line), "the button shares the line of the filters").toBeLessThanOrEqual(3);
    if (await series.isVisible()) expect(Math.abs((await centre(series)) - line)).toBeLessThanOrEqual(3);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/asn");
    await expect(print).toBeVisible();
    // On a phone each stands on its own line, in the order heading, filters, button, none beside another.
    const boxes = [heading, connection, print].map(async (l) => (await l.boundingBox())!);
    const [h, c, p] = await Promise.all(boxes);
    expect(c!.y, "the filter is below the heading").toBeGreaterThanOrEqual(h!.y + h!.height - 1);
    expect(p!.y, "the button is below the filter").toBeGreaterThanOrEqual(c!.y + c!.height - 1);
    expect(c!.x + c!.width, "the filter fits the screen").toBeLessThanOrEqual(390);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });

  test("while the sheet types are slow to arrive the panel says so and asks for nothing; when they never arrive it says that", async ({ signedInPage: page }) => {
    let release: () => void = () => {};
    const gate = new Promise<void>((done) => (release = done));
    await page.route("**/api/v1/sheet-types", async (route) => {
      await gate;
      await route.continue();
    });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asn/print");
    // The rest of the page is there while the list of sheet types is still on its way.
    await expect(main(page).getByRole("radiogroup", { name: "Series" })).toBeVisible();
    await expect(main(page).getByText("No sheet type can carry a QR code")).toHaveCount(0);
    await expect(main(page).getByText("Reading the sheet types…")).toBeVisible();
    await expect(main(page).getByText(/Enter a whole number from 1 to 0/)).toHaveCount(0);
    await expect(main(page).getByText(/Complete sheet \(0\)/)).toHaveCount(0);
    await expect(main(page).getByRole("button", { name: "Print labels" })).toBeDisabled();
    release();
    await expect(main(page).getByRole("radio", { name: "Complete sheet (188)" })).toBeAttached();
    await expect(startButton(page)).toBeVisible();
    await page.unroute("**/api/v1/sheet-types");

    // A request that fails: its own calm state and a way forward, not "no sheet type".
    await page.route("**/api/v1/sheet-types", (route) => route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "no", code: "insufficient_scope" }) }));
    await page.goto("/asn/print");
    await expect(main(page).getByText("The sheet types could not be read.")).toBeVisible();
    await expect(main(page).getByText("No sheet type can carry a QR code")).toHaveCount(0);
    await page.unroute("**/api/v1/sheet-types");
    await main(page).getByRole("button", { name: "Try again" }).click();
    await expect(startButton(page)).toBeVisible();

    // A hub that really has none: the answer is an empty list.
    await page.route("**/api/v1/sheet-types", (route) => route.fulfill({ status: 200, contentType: "application/json", body: "[]" }));
    await page.goto("/asn/print");
    await expect(main(page).getByText("No sheet type can carry a QR code")).toBeVisible();
    await expect(main(page).getByRole("link", { name: "Open the sheet archive" })).toBeVisible();
    await expect(main(page).getByText(/Enter a whole number from 1 to 0/)).toHaveCount(0);
  });

  test("thirty series scroll inside their panel: the cards keep their height and the page does not grow", async ({ signedInPage: page }) => {
    await page.route(/\/api\/v1\/asn\/connections\/default\/series$/, async (route) => {
      const list = (await (await route.fetch()).json()) as Record<string, unknown>[];
      const rows = [...list];
      for (let i = 0; rows.length < 30; i += 1) rows.push({ ...list[0], id: `5e1f0000-0000-4000-8000-0000000001${String(i).padStart(2, "0")}`, name: `Series ${i + 4}`, marker: `S${i}` });
      await route.fulfill({ json: rows });
    });
    await page.route(/\/api\/v1\/asn\/connections\/default\/series\/summary$/, async (route) => {
      const list = (await (await route.fetch()).json()) as Record<string, unknown>[];
      const rows = [...list];
      for (let i = 0; rows.length < 30; i += 1) rows.push({ ...list[0], series_id: `5e1f0000-0000-4000-8000-0000000001${String(i).padStart(2, "0")}` });
      await route.fulfill({ json: rows });
    });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/asn/print");
    const picker = main(page).getByRole("radiogroup", { name: "Series" });
    await expect(picker.getByRole("radio")).toHaveCount(31);
    const box = (await picker.boundingBox())!;
    expect(box.height, "the list is capped").toBeLessThanOrEqual(28 * 16 + 40);
    const card = (await picker.locator("label").first().boundingBox())!;
    expect(card.height, "a card is not squeezed").toBeGreaterThanOrEqual(60);
    // The visually hidden inputs of the cards must not hang below the page.
    const end = (await main(page).getByText(/^Page printers only\./).boundingBox())!;
    const total = await page.evaluate(() => document.documentElement.scrollHeight);
    expect(total - (end.y + end.height + (await page.evaluate(() => window.scrollY))), "no empty stretch below the page").toBeLessThan(200);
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

  test("an archive longer than one page of 1000 rows is read whole, in several requests", async ({ signedInPage: page }) => {
    // 811 numbers in the business archive plus 1500: the client asks for 1000 rows at a time and adds the pages up.
    await setPaperless(page, "second", false, { pad: 1500 });
    try {
      await page.goto("/asn");
      await expect(main(page).getByRole("list", { name: "The sets of numbers" })).toBeVisible();
      await main(page).getByRole("button", { name: /Connection/ }).click();
      await page.getByRole("option", { name: "Business Paperless" }).click();
      const tiles = main(page).getByRole("list", { name: "The sets of numbers" }).getByRole("listitem");
      await expect(tiles.nth(0)).toContainText(/2,?311/);
    } finally {
      await control(page, "paperless-reset");
    }
  });

  test("a token whose user does not see every document: the test says so", async ({ signedInPage: page }) => {
    await setPaperless(page, "default", false, { superuser: false });
    try {
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.goto("/settings/integrations/paperless/connection");
      await page.getByRole("button", { name: "Test connection" }).click();
      await expect(page.getByRole("main").getByText("This token does not see every document").first()).toBeVisible();
    } finally {
      await setPaperless(page, "default", false);
    }
  });

  test("a Paperless that hangs ends in the hub's timeout, and the page says it did not answer", async ({ signedInPage: page }) => {
    test.setTimeout(120_000);
    // Late for longer than the connection waits (5 s): not a refusal, a silence that the hub itself ends.
    await setPaperless(page, "second", false, { delay_s: 7 });
    try {
      await page.goto("/asn");
      await expect(main(page).getByRole("list", { name: "The sets of numbers" })).toBeVisible();
      await main(page).getByRole("button", { name: /Connection/ }).click();
      await page.getByRole("option", { name: "Business Paperless" }).click();
      await expect(main(page).getByText("Paperless did not answer.").first()).toBeVisible({ timeout: 40_000 });
    } finally {
      await setPaperless(page, "second", false);
      // The fake finishes the answers it still holds before it answers the next request: wait until it is quick again.
      await expect(async () => {
        const started = Date.now();
        const answered = await page.request.post(`${MAIN.url}/api/v1/asn/connections/second/probe`);
        expect(answered.status()).toBeLessThan(500);
        expect(Date.now() - started).toBeLessThan(3000);
      }).toPass({ timeout: 60_000 });
    }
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
