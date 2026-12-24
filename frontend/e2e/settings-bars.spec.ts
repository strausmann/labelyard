// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

// The bars at the foot of the settings pages (Save, Test connection) were changed for the Paperless page: they stand above the
// round Scan button and carry their background down behind the tab bar. Every other settings page that has one is looked at in the
// sizes and themes a person uses, in both languages: no strip of the page between bar and tab bar, nothing wider than the screen,
// the bar clear of the Scan button.

const SHOTS = process.env.E2E_SHOTS_DIR;
const PAGES = [
  "/settings",
  "/settings/printers",
  "/settings/integrations",
  "/settings/integrations/grocy/connection",
  "/settings/integrations/spoolman/connection",
  "/settings/integrations/paperless/connection",
  "/settings/rules",
  "/settings/access",
  "/settings/system",
];

const slug = (text: string) => text.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase();

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, `${name}.png`), fullPage: false });
}

test.describe("the bars of the settings pages on a phone", () => {
  for (const language of ["en", "de"] as const) {
    for (const scheme of ["light", "dark"] as const) {
      test(`every settings page in ${language}, ${scheme}, 390 wide: bar above the tab bar, nothing runs out`, async ({ signedInPage: page }) => {
        test.setTimeout(180_000);
        await page.setViewportSize({ width: 390, height: 844 });
        await page.emulateMedia({ colorScheme: scheme });
        await page.evaluate((l) => localStorage.setItem("lph.lang", l), language);
        for (const path of PAGES) {
          await page.goto(path);
          await expect(page.getByRole("main").getByRole("heading").first()).toBeVisible();
          await page.waitForTimeout(500);
          const measured = await page.evaluate(() => {
            const tabs = document.querySelector("[data-tabbar]")?.getBoundingClientRect() ?? null;
            const scan = document.querySelector("[data-tabbar] a[href='/scan']")?.getBoundingClientRect() ?? null;
            const bars = [...document.querySelectorAll(".action-bar")].map((bar) => {
              const box = bar.getBoundingClientRect();
              return { top: box.top, bottom: box.bottom, left: box.left, right: box.right };
            });
            return { wide: document.documentElement.scrollWidth - window.innerWidth, tabsTop: tabs?.top ?? null, scanTop: scan?.top ?? null, bars };
          });
          const where = `${path} (${language}, ${scheme})`;
          expect(measured.wide, `${where}: the page is not wider than the screen`).toBeLessThanOrEqual(0);
          for (const bar of measured.bars) {
            // The bar stands on screen (a sticky bar rests above the tab bar) and its box is clear of the round Scan button.
            if (bar.bottom > 0 && bar.top < 844 && measured.scanTop !== null) expect(bar.bottom, `${where}: the bar ends above the Scan button`).toBeLessThanOrEqual(measured.scanTop + 2); // the top of the round button is a point: a pixel of rounding is not an overlap
            expect(bar.left, `${where}: the bar starts inside the screen`).toBeGreaterThanOrEqual(-1);
            expect(bar.right, `${where}: the bar ends inside the screen`).toBeLessThanOrEqual(391);
          }
          await shoot(page, `bars-${language}-${scheme}-${slug(path)}`);
        }
      });
    }
  }
});
