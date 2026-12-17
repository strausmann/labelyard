// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

// Kept on the e2e hub is the real plugin against the fake Kept of `backend/tests/e2e_app.py`: a container (7KQ4MZ),
// a place (Shelf 2) and a thing (3FHT9Z). Its web address is https://kept.example.invalid; every name here is invented.
//
// The hub's mock QL is not polled, so `useQl` serves its status (62 mm loaded) through a route, as ql-layout.spec does:
// the layout choice (direction, arrangement) exists only for a QL with a known tape. Everything else is the real hub.
const SHOTS = process.env.E2E_SHOTS_DIR;
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  mkdirSync(resolve(SHOTS), { recursive: true });
  await page.screenshot({ path: resolve(SHOTS, name), fullPage: true });
};
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

const BOX = "7KQ4MZ";
const BOX_NAME = "Box Cables (14 × 18 × 10 cm)";
const PLACE = "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";
const DRILL = "3FHT9Z";
const DRILL_ID = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a20";

/** A write the way the page does it: session cookie plus the CSRF token of the session. */
async function putDefaults(page: Page, slug: string, layout_defaults: Record<string, unknown>): Promise<void> {
  const session = (await (await page.request.get("/api/v1/auth/session")).json()) as { csrf_token: string };
  const response = await page.request.put(`/api/v1/admin/printers/${slug}`, { headers: { "X-CSRF-Token": session.csrf_token }, data: { layout_defaults } });
  expect(response.ok(), await response.text()).toBe(true);
}

/**
 * Prints from the Office QL on a 62 mm roll: the roll the Kept label was agreed on. The hub's mock QL is unpolled, so
 * the test serves its status (62 mm loaded); the printer's own stored layout is Small QR, which a Kept label must not take.
 */
async function useQl(page: Page): Promise<void> {
  const printers = (await (await page.request.get("/api/v1/printers")).json()) as { id: string; name: string; slug: string }[];
  const ql = printers.find((p) => p.name === "Office QL-820NWB")!;
  const id = ql.id;
  await putDefaults(page, ql.slug, { "62": { orientation: "across", preset: "small_qr" } });
  await page.route(new RegExp(`/api/v1/printers/${id}/status$`), async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Record<string, unknown>;
    Object.assign(body, { online: true, polled: true, stale: false, tape_loaded: "62mm", tape_width_mm: 62, last_probe_age_s: 3, note: null });
    await route.fulfill({ response, json: body });
  });
  await page.evaluate((printer) => localStorage.setItem("lph.printer", printer), id);
}

const copies = (page: Page) => page.getByRole("spinbutton", { name: "Copies" });

test.describe("Kept (1.9.0 P4, #173)", () => {
  test.use({ serviceWorkers: "block" });
  test.afterEach(async ({ signedInPage: page }) => {
    const printers = (await (await page.request.get("/api/v1/printers")).json()) as { name: string; slug: string }[];
    await putDefaults(page, printers.find((p) => p.name === "Office QL-820NWB")!.slug, {});
  });

  test("kept is an integration with a connection page, listed once in the sidebar", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/integrations/kept");
    await expect(page).toHaveURL(/\/settings\/integrations\/kept\/connection$/);
    const group = page.getByRole("group", { name: "Kept" });
    await expect(group).toBeVisible();
    // The e2e hub gets its Kept address, token and web address from the environment: the fields are locked.
    await expect(group.getByRole("textbox", { name: "Public web address" })).toHaveValue("https://kept.example.invalid");
    // Kept has three tabs since 1.9.0 P5b: the connection, the label format (style and direction per kind) and the label webhook.
    const tabs = page.getByRole("navigation", { name: "Integration tabs" });
    await expect(tabs.getByRole("link")).toHaveCount(3);
    await expect(tabs.getByRole("link", { name: "Connection" })).toBeVisible();
    await expect(tabs.getByRole("link", { name: "Label format" })).toBeVisible();
    await expect(tabs.getByRole("link", { name: "Label webhook" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Kept", exact: true })).toHaveCount(1);
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: /Kept \//, includeHidden: true })).toHaveCount(0);
    await shot(page, "t20-kept-settings-desktop-light.png");
    await page.emulateMedia({ colorScheme: "dark" });
    await shot(page, "t20-kept-settings-desktop-dark.png");
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "t20-kept-settings-phone-dark.png");
    await page.emulateMedia({ colorScheme: "light" });
    await shot(page, "t20-kept-settings-phone-light.png");
    expect(await noSideScroll(page)).toBe(true);
  });

  test("a container preselects two copies and the Kept style in automatic direction, and the preview shows the three line sources", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await useQl(page);
    await page.goto(`/lookup/kept/${BOX}`);
    await expect(page.getByRole("heading", { level: 1, name: BOX_NAME })).toBeVisible();
    await expect(page.getByRole("link", { name: "Open in Kept" })).toHaveAttribute("href", `https://kept.example.invalid/l/${BOX}`);
    // Since 1.9.0 P5b a Kept label offers a style and a direction, not the generic layout choices.
    await expect(page.getByRole("button", { name: "Style" })).toHaveText("Kept style");
    await expect(page.getByRole("radio", { name: "Automatic" })).toBeChecked();
    await expect(page.getByRole("combobox", { name: "Layout" })).toHaveCount(0);
    await expect(copies(page)).toHaveValue("2");
    await expect(page.getByText("Two labels: one for each side of the box.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Print 2 labels" })).toBeVisible();
    await expect(page.getByText("Container", { exact: true })).toBeVisible();
    const preview = page.getByRole("img", { name: "Label preview" });
    await expect(preview).toBeVisible();
    expect(await preview.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
    const sources = page.getByRole("region", { name: "Where each line comes from" });
    await expect(sources.getByText(`https://kept.example.invalid/l/${BOX}`)).toBeVisible();
    await expect(sources.getByText("Kept 7KQ-4MZ")).toBeVisible();
    // Line 2 is the hub's own value: brand and model of the invented box.
    await expect(sources.getByText("Acme Stackbox 14")).toBeVisible();
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await shot(page, `t20-kept-print-container-desktop-${scheme}.png`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    for (const scheme of ["dark", "light"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await shot(page, `t20-kept-print-container-phone-${scheme}.png`);
    }
    expect(await noSideScroll(page)).toBe(true);
  });

  test("a place and a thing preselect one copy", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await useQl(page);
    await page.goto(`/lookup/kept/${encodeURIComponent(PLACE)}`);
    await expect(page.getByRole("heading", { level: 1, name: "Shelf 2" })).toBeVisible();
    await expect(copies(page)).toHaveValue("1");
    await expect(page.getByRole("radio", { name: "Automatic" })).toBeChecked();
    await expect(page.getByRole("combobox", { name: "Layout" })).toHaveCount(0);
    await expect(page.getByText("Two labels: one for each side of the box.")).toHaveCount(0);
    await expect(page.getByRole("img", { name: "Label preview" })).toBeVisible();
    await shot(page, "t20-kept-print-place-desktop-light.png");
    await page.goto(`/lookup/kept/${DRILL}`);
    await expect(page.getByRole("heading", { level: 1, name: "Cordless Drill" })).toBeVisible();
    await expect(copies(page)).toHaveValue("1");
    await expect(page.getByRole("region", { name: "Where each line comes from" }).getByText(/Path of the place/)).toBeVisible();
    await shot(page, "t20-kept-print-thing-desktop-light.png");
  });

  test("two copies of the container label print as one job with the Kept address in the QR code", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await useQl(page);
    await page.goto(`/lookup/kept/${BOX}`);
    await expect(page.getByRole("img", { name: "Label preview" })).toBeVisible();
    await page.getByRole("button", { name: "Print 2 labels" }).click();
    await expect(page.getByText(/Sent to Office QL-820NWB/)).toBeVisible();
    await page.getByRole("link", { name: "View the job" }).click();
    await expect(page).toHaveURL(/\/jobs\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { level: 1, name: BOX_NAME })).toBeVisible();
  });

  test("a box added from the list gets the hub's defaults of its kind: two copies, the Kept style in automatic direction", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await clearInbox(page.request);
    try {
      await page.goto("/integrations/kept");
      await page.getByRole("checkbox", { name: /Select Box Cables/ }).check();
      await page.getByRole("checkbox", { name: /Select Cordless Drill/ }).check();
      await page.getByRole("button", { name: /Add 2 to the print inbox/ }).click();
      await expect(page.getByText("Added 2 to the print inbox.")).toBeVisible();
      // A fresh hub defaults to the Kept style, direction automatic (P5b M11; an upgraded install is migrated to Classic).
      const inbox = (await (await page.request.get("/api/v1/inbox")).json()) as { items: { item_ref: string; copies: number; layout: { kind: string; style: string; orientation: string } }[] };
      const byRef = Object.fromEntries(inbox.items.map((l) => [l.item_ref, l]));
      expect(byRef[BOX]?.copies).toBe(2);
      expect(byRef[BOX]?.layout).toEqual({ kind: "kept_style", style: "kept", orientation: "auto" });
      expect(inbox.items.filter((l) => l.copies === 1)).toHaveLength(1); // the drill: one copy
    } finally {
      await clearInbox(page.request);
    }
  });

  test("the copies field is editable on a phone with the keyboard open", async ({ signedInPage: page }) => {
    // A short viewport stands in for the on-screen keyboard (`interactive-widget=resizes-content`).
    await page.setViewportSize({ width: 390, height: 400 });
    await useQl(page);
    await page.goto(`/lookup/kept/${BOX}`);
    const field = copies(page);
    await expect(field).toHaveValue("2");
    // The picture above settles first: its arrival would move the field after the page has been scrolled to it.
    await expect(page.getByRole("img", { name: "Label preview" })).toBeVisible();
    await field.focus();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("4");
    await expect(field).toHaveValue("4");
    // The field and the main button are both in sight, so the number can be changed and printed without closing the keyboard.
    const inView = async (locator: ReturnType<Page["locator"]>) => {
      const box = await locator.boundingBox();
      const height = page.viewportSize()!.height;
      return !!box && box.y >= 0 && box.y + box.height <= height;
    };
    await expect.poll(() => inView(field)).toBe(true);
    await expect.poll(() => inView(page.getByRole("button", { name: /^Print \d+ labels?$/ }))).toBe(true);
    // Emptying the field is allowed while typing; the next digit replaces it instead of being appended to a 1.
    await page.keyboard.press("Backspace");
    await expect(field).toHaveValue("");
    await page.keyboard.type("3");
    await expect(field).toHaveValue("3");
    expect(await noSideScroll(page)).toBe(true);
    await shot(page, "t20-kept-copies-keyboard-phone-light.png");
  });

  test("@kept-label a scanned Kept /l/<code> label opens the Kept item", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("navigation", { name: "Tabs" }).getByRole("link", { name: "Scan" }).click();
    await expect(page).toHaveURL(new RegExp(`/lookup/kept/${BOX}$`), { timeout: 20_000 });
    await expect(page.getByRole("heading", { level: 1, name: BOX_NAME })).toBeVisible();
  });

  test("@kept-thing a scanned Kept /t/<id> link opens the thing", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("navigation", { name: "Tabs" }).getByRole("link", { name: "Scan" }).click();
    await expect(page).toHaveURL(new RegExp(`/lookup/kept/${DRILL_ID}$`), { timeout: 20_000 });
    await expect(page.getByRole("heading", { level: 1, name: "Cordless Drill" })).toBeVisible();
  });
});
