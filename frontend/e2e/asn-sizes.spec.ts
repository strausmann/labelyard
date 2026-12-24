// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, test } from "./fixtures";

// The ASN pages and the settings of Paperless in the sizes a person really meets: a phone on its side, the narrowest phone, a
// laptop at 200 % zoom (1280 x 800 shrinks to 640 x 400 CSS pixels), and the colours of the dark theme. Real browser, real layout:
// what a jsdom test cannot see (what covers what, what scrolls, what a colour comes out as).

const SHOTS = process.env.E2E_SHOTS_DIR;
const SIZES = [
  { name: "a phone on its side (844x390)", width: 844, height: 390 },
  { name: "the narrowest phone (320 wide)", width: 320, height: 640 },
  { name: "a laptop at 200 percent zoom (640x400)", width: 640, height: 400 },
] as const;
const PAGES = [
  { path: "/asn/print", ready: "Print ASN labels" },
  { path: "/asn", ready: "Numbers" },
  { path: "/asn/label", ready: "ASN label" },
  { path: "/settings/integrations/paperless/connection", ready: "Paperless" },
] as const;

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, `${name}.png`), fullPage: true });
}

const slug = (text: string) => text.replace(/[^a-z0-9]+/gi, "-").toLowerCase();

const control = (page: Page, path: string, data: unknown) => page.request.post(`${MAIN.url}/__e2e/${path}`, { data });

test.describe("ASN pages in the sizes people meet", () => {
  test.beforeEach(async ({ signedInPage: page }) => {
    await control(page, "paperless-state", { connection: "default", down: false });
    await control(page, "paperless-state", { connection: "second", down: false });
    // A hub that has just started may still hold the answer of a probe made before the fakes were up: ask both again.
    for (const id of ["default", "second"]) await page.request.post(`${MAIN.url}/api/v1/asn/connections/${id}/probe`, { data: {} });
  });

  for (const size of SIZES) {
    for (const target of PAGES) {
      test(`${target.path} on ${size.name}: nothing runs out of the page`, async ({ signedInPage: page }) => {
        await page.setViewportSize({ width: size.width, height: size.height });
        await page.goto(target.path);
        await expect(page.getByRole("main").getByRole("heading").first()).toBeVisible();
        await page.waitForTimeout(400);
        const wide = await page.evaluate(() => {
          const limit = window.innerWidth;
          const out: string[] = [];
          if (document.documentElement.scrollWidth > limit) out.push(`the page is ${document.documentElement.scrollWidth} px wide in ${limit}`);
          for (const el of document.querySelectorAll("main :is(button, a, input, select, h1, h2, h3)")) {
            const box = el.getBoundingClientRect();
            if (box.width === 0 || box.height === 0) continue;
            // The native select that React Aria keeps for forms is hidden from people and clipped to one pixel by its wrapper.
            if (el.closest("[aria-hidden=true]")) continue;
            // Inside a scroll box (the sheet map, a table) the part that scrolls may be wider.
            let scrolls = false;
            for (let up: Element | null = el.parentElement; up && up !== document.body; up = up.parentElement) {
              const overflow = getComputedStyle(up).overflowX;
              if (overflow === "auto" || overflow === "scroll") scrolls = true;
            }
            if (!scrolls && (box.right > limit + 1 || box.left < -1)) out.push(`${el.tagName.toLowerCase()} "${(el.textContent ?? "").trim().slice(0, 30)}" at ${Math.round(box.left)}..${Math.round(box.right)}`);
          }
          return out;
        });
        expect(wide, `nothing is wider than the ${size.width} px screen`).toEqual([]);
        await shoot(page, `size-${slug(target.path)}-${size.width}x${size.height}`);
      });
    }

    test(`the job page on ${size.name}: Start can be reached and the page keeps room above it`, async ({ signedInPage: page }) => {
      await page.setViewportSize({ width: size.width, height: size.height });
      await page.goto("/asn/print");
      const start = page.getByRole("main").getByRole("button", { name: /^Print \d+ labels? onto/ });
      await expect(page.getByRole("main").getByRole("group", { name: "Numbers that will be printed" })).toBeVisible({ timeout: 30_000 });
      await expect(start).toBeEnabled({ timeout: 30_000 });
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      const reach = await start.evaluate((button) => {
        const box = button.getBoundingClientRect();
        const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
        const header = document.querySelector("header")?.getBoundingClientRect().bottom ?? 0;
        const tabs = document.querySelector("[data-tabbar]")?.getBoundingClientRect();
        const bar = button.parentElement!.getBoundingClientRect();
        return {
          top: box.top,
          bottom: box.bottom,
          topmost: hit === button || button.contains(hit),
          inside: box.top >= 0 && box.bottom <= window.innerHeight,
          // What is left of the screen for the page between the header above and the Start bar (or tab bar) below.
          room: Math.round((tabs && getComputedStyle(button.parentElement!).position === "fixed" ? bar.top : window.innerHeight - (tabs?.height ?? 0)) - header),
        };
      });
      expect(reach.inside, "Start is on the screen").toBe(true);
      expect(reach.topmost, "nothing covers Start").toBe(true);
      // A person must be able to read something of the page between the header and the bars, also on a screen as low as 390.
      expect(reach.room, `${reach.room} px of the page are left above the Start bar`).toBeGreaterThanOrEqual(150);
      await shoot(page, `size-start-${size.width}x${size.height}`);
    });
  }
});

/** Contrast of every piece of text on the page against what really stands behind it, in the page itself (the browser resolves every colour). */
async function lowContrast(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d", { willReadFrequently: true })!;
    const rgba = (css: string): [number, number, number, number] => {
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = "#000";
      context.fillStyle = css;
      context.fillRect(0, 0, 1, 1);
      const d = context.getImageData(0, 0, 1, 1).data;
      return [d[0]!, d[1]!, d[2]!, d[3]! / 255];
    };
    const over = (top: [number, number, number, number], under: [number, number, number]): [number, number, number] => [
      top[0] * top[3] + under[0] * (1 - top[3]),
      top[1] * top[3] + under[1] * (1 - top[3]),
      top[2] * top[3] + under[2] * (1 - top[3]),
    ];
    const luminance = ([r, g, b]: [number, number, number]) => {
      const lin = (v: number) => {
        const s = v / 255;
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      };
      return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    };
    const backdrop = (el: Element): [number, number, number] => {
      const layers: [number, number, number, number][] = [];
      for (let node: Element | null = el; node; node = node.parentElement) {
        const color = rgba(getComputedStyle(node).backgroundColor);
        if (color[3] > 0) layers.push(color);
        if (color[3] === 1) break;
      }
      let base: [number, number, number] = [255, 255, 255];
      for (const layer of layers.reverse()) base = over(layer, base);
      return base;
    };
    const found: string[] = [];
    const seen = new Set<string>();
    for (const el of document.querySelectorAll("main *, [role=navigation] *")) {
      const own = [...el.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE && (n.textContent ?? "").trim() !== "");
      if (own.length === 0) continue;
      const style = getComputedStyle(el);
      const box = el.getBoundingClientRect();
      if (box.width === 0 || box.height === 0 || style.visibility === "hidden" || style.display === "none") continue;
      if ((el as HTMLButtonElement).disabled || el.closest("[aria-disabled=true], [data-disabled]")) continue;
      const fg = rgba(style.color);
      const back = backdrop(el);
      const front = over(fg, back);
      const l1 = luminance(front);
      const l2 = luminance(back);
      const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      const need = large ? 3 : 4.5;
      if (ratio < need) {
        const label = `${ratio.toFixed(2)}:1 (needs ${need}) "${(el.textContent ?? "").trim().slice(0, 40)}" <${el.tagName.toLowerCase()} class="${(el.getAttribute("class") ?? "").slice(0, 60)}">`;
        if (!seen.has(label)) found.push(label);
        seen.add(label);
      }
    }
    return found;
  });
}

test.describe("ASN pages: contrast of the text", () => {
  for (const scheme of ["dark", "light"] as const) {
    for (const target of PAGES) {
      test(`${target.path} in the ${scheme} theme: every text reaches 4.5:1 (3:1 for large)`, async ({ signedInPage: page }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.goto(target.path);
        await expect(page.getByRole("main").getByRole("heading").first()).toBeVisible();
        await page.waitForTimeout(500);
        expect(await lowContrast(page)).toEqual([]);
        await shoot(page, `contrast-${scheme}-${slug(target.path)}`);
      });
    }
  }

  test("the job page in the dark theme on a phone", async ({ signedInPage: page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/asn/print");
    await expect(page.getByRole("main").getByRole("heading").first()).toBeVisible();
    await page.waitForTimeout(500);
    expect(await lowContrast(page)).toEqual([]);
    await shoot(page, "contrast-dark-asn-print-390");
  });
});
