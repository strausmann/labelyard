// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

// The "All items" list of an integration: what stands in its columns fits them, a person never reads a Kept database id,
// and the preview is the label the print gives. Kept is the real plugin against the fake Kept of `backend/tests/e2e_app.py`.
const SHOTS = process.env.E2E_SHOTS_DIR;
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(resolve(SHOTS), { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, name), fullPage: true });
};
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const SIZES = [
  { width: 390, height: 844 },
  { width: 1280, height: 900 },
];

/** For each row: does the id column keep its text inside itself and left of the name? */
const overlaps = (page: Page, list: string) =>
  page.getByRole("list", { name: list }).evaluate((ul) =>
    [...ul.children].flatMap((li) => {
      const id = li.querySelector<HTMLElement>("[data-item-id]")!;
      const name = li.querySelector("a")!;
      const range = document.createRange();
      range.selectNodeContents(id);
      const own = id.getBoundingClientRect();
      const text = [...range.getClientRects()];
      const out = text.some((r) => r.right > own.right + 0.5 || r.right > name.getBoundingClientRect().left + 0.5);
      return out ? [id.textContent] : [];
    }),
  );

/** How many pixels of the word the empty copies field shows do not fit the field (0: it is whole). */
const placeholderCut = (page: Page) =>
  page.getByRole("spinbutton", { name: /^(Copies|Kopien)$/ }).evaluate((input: HTMLInputElement) => {
    const style = getComputedStyle(input);
    const canvas = document.createElement("canvas").getContext("2d")!;
    canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const room = input.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    return input.placeholder === "" ? "no word shown" : Math.max(0, Math.ceil(canvas.measureText(input.placeholder).width - room));
  });

test.describe("the All items list fits and names things as a person knows them", () => {
  test.use({ serviceWorkers: "block" });
  test.afterEach(async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
  });

  test("Kept: no database id, nothing over the name, the copies word whole, and the preview of the label a print gives", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "de"));
    for (const size of SIZES) {
      await page.setViewportSize(size);
      // "Shelf" finds a place too: its id in the hub is `place:<uuid>`. Without words a thing without a short code is listed.
      for (const query of ["", "Shelf"]) {
        await page.goto(`/integrations/kept${query ? `?q=${query}` : ""}`);
        const list = page.getByRole("list", { name: "Alle Einträge" });
        await expect(list.getByRole("listitem").first()).toBeVisible();
        expect(await list.innerText()).not.toMatch(UUID);
        for (const box of await list.getByRole("checkbox").all()) expect(await box.getAttribute("aria-label")).not.toMatch(UUID);
        expect(await overlaps(page, "Alle Einträge"), `${size.width} "${query}"`).toEqual([]);
      }
      await page.goto("/integrations/kept");
      const preview = page.getByRole("complementary", { name: "Vorschau" });
      await expect(preview.getByRole("img", { name: "Etikettenvorschau" })).toBeVisible();
      await expect(preview.getByText(/^Wie Kept es druckt, zum Beispiel /)).toBeVisible();
      expect(await placeholderCut(page), `${size.width}`).toBe(0);
      await shot(page, `kept-list-de-${size.width}.png`);
    }
  });

  test("a 40 character id without a break stays in its column", async ({ signedInPage: page }) => {
    const long = "AT-0188-LONGASSETTAGWITHOUTANYBREAK0001X";
    await page.route("**/api/v1/lookup/snipeit?**", (route) =>
      route.fulfill({
        json: { app: "snipeit", items: [{ id: long, name: "Label printer, workshop", detail: "Invented", location: null, remaining_g: null }], page: 1, page_size: 50, total: 1, truncated: false },
      }),
    );
    for (const size of SIZES) {
      await page.setViewportSize(size);
      await page.goto("/integrations/snipeit");
      await expect(page.getByRole("list", { name: "All items" }).getByText(`#${long}`)).toBeVisible();
      expect(await overlaps(page, "All items"), `${size.width}`).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await shot(page, `long-id-list-en-${size.width}.png`);
    }
  });
});
