// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { APIRequestContext, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

// 1.9.0 P5a (#489): the Kept label webhook tab and the secret dialog, on the real hub. The secret is made in the browser,
// saved, and shown once; a delivery is signed with it by the control route of the e2e app, which reads the plaintext
// through the store's own accessor (the sealed store never returns it through the API).

const TAB = "/settings/integrations/kept/webhook";
const BASE = "/api/v1/integrations/kept/label-webhook";
const keyHeader = () => ({ "X-Label-Hub-Key": mainKey() });

type Size = readonly [number, number];
const BOTH: readonly Size[] = [
  [1280, 900],
  [390, 800],
];

/**
 * Takes the screens named by `KEPT_WEBHOOK_SHOTS` (a directory) at each size, light and dark. Off by default. The colour
 * transitions (150 ms) are given time to settle before every shot, so a dark shot never shows light buttons half way.
 */
async function shoot(page: Page, name: string, sizes: readonly Size[] = BOTH): Promise<void> {
  const dir = process.env.KEPT_WEBHOOK_SHOTS;
  if (!dir) return;
  const original = page.viewportSize()!;
  for (const [width, height] of sizes) {
    for (const scheme of ["light", "dark"] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: scheme });
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${dir}/${name}-${width}x${height}-${scheme}.png`, fullPage: false });
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize(original);
}

async function reset(request: APIRequestContext): Promise<void> {
  // The hub keeps the secret between specs: take it away (this also switches the webhook off), empty the inbox.
  const removed = await request.delete(`${MAIN.url}${BASE}/secret`, { headers: keyHeader() });
  expect(removed.ok(), await removed.text()).toBe(true);
  await clearInbox(request);
}

/** Opens the dialog, waits for the saved secret, ticks "copied" and closes it with Done. Returns the secret that was shown. */
async function setSecret(page: Page): Promise<string> {
  await page.getByRole("button", { name: "Generate and set secret" }).click();
  const dialog = page.getByRole("dialog", { name: "Secret for the Kept webhook" });
  const shown = dialog.getByTestId("kept-secret");
  await expect(shown).toBeVisible();
  const secret = (await shown.textContent())!;
  expect(secret).toMatch(/^[0-9a-f]{64}$/);
  // The groups of the secret stay inside their box at desktop width: nothing is cut off at the right border.
  const fits = await shown.evaluate((box) => {
    const outer = box.getBoundingClientRect();
    return {
      noScroll: box.scrollWidth <= box.clientWidth,
      groupsInside: [...box.children].every((child) => {
        const r = child.getBoundingClientRect();
        return r.left >= outer.left && r.right <= outer.right;
      }),
    };
  });
  expect(fits).toEqual({ noScroll: true, groupsInside: true });
  await shoot(page, "dialog-generate");
  await dialog.getByRole("checkbox", { name: "I copied the secret" }).check();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
  return secret;
}

test.describe("Kept label webhook tab (#489)", () => {
  test.afterEach(async ({ request }) => {
    await reset(request);
  });

  test("a signed delivery posted by the control route appears as the last call and in the cart once the webhook is enabled", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(TAB);
    await expect(page.getByRole("switch", { name: "Receive Kept labels" })).toBeDisabled();
    await shoot(page, "tab-none");
    const secret = await setSecret(page);
    // The secret is not on the page any more, only its fingerprint.
    await expect(page.getByText("A secret is set")).toBeVisible();
    expect(await page.content()).not.toContain(secret);

    // With a secret and the switch still off, the hub refuses a correctly signed delivery.
    const refused = await page.request.post(`${MAIN.url}/__e2e/kept-delivery`, { data: { name: "Cordless drill" } });
    expect(refused.ok()).toBe(true);
    expect((await refused.json()).status).toBeGreaterThanOrEqual(400);

    await page.locator("label:has(input[role=switch])").click();
    await expect(page.getByRole("switch", { name: "Receive Kept labels" })).toBeChecked();
    const sent = await page.request.post(`${MAIN.url}/__e2e/kept-delivery`, { data: { name: "Cordless drill" } });
    expect(sent.ok()).toBe(true);
    expect(await sent.json()).toMatchObject({ status: 202, outcome: "parked" });

    await page.reload();
    const calls = page.getByRole("list", { name: "Last calls" });
    await expect(calls.getByRole("listitem").first()).toContainText("Waiting in the inbox");
    await shoot(page, "tab-ok");

    // A test delivery answers 200 and prints and parks nothing.
    const test = await page.request.post(`${MAIN.url}/__e2e/kept-delivery`, { data: { name: "Webhook test", test: true } });
    expect((await test.json()).status).toBe(200);
    await page.reload();
    await expect(page.getByRole("list", { name: "Last calls" }).getByRole("listitem").first()).toContainText("Test");

    // In the cart, which is the print inbox.
    await page.goto("/inbox");
    await expect(page.getByText("Cordless drill").first()).toBeVisible();
    await expect(page.getByText("Webhook test")).toHaveCount(0);
  });

  test("rotating asks first, then shows the new secret and the end of the previous one", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(TAB);
    const first = await setSecret(page);
    await page.getByRole("button", { name: "Rotate secret" }).click();
    const ask = page.getByRole("alertdialog", { name: "Rotate the secret?" });
    await expect(ask).toContainText("60 minutes");
    await shoot(page, "dialog-rotate-confirm");
    await ask.getByRole("button", { name: "Rotate and show the new secret" }).click();
    const dialog = page.getByRole("dialog", { name: "New secret for the Kept webhook" });
    await expect(dialog.getByTestId("kept-secret")).toBeVisible();
    expect(await dialog.getByTestId("kept-secret").textContent()).not.toBe(first);
    await expect(dialog.getByText(/The previous secret works until/)).toBeVisible();
    await dialog.getByRole("button", { name: "Close without copying" }).click();
    const previous = page.getByRole("group", { name: "Previous secret" });
    await expect(previous).toContainText("min left");
    await shoot(page, "tab-rotated");
    await previous.getByRole("button", { name: "Remove previous now" }).click();
    await expect(previous).toHaveCount(0);
  });

  test("the dialog primary button and the field stay inside a 390 x 500 viewport", async ({ signedInPage: page }) => {
    await page.setViewportSize({ width: 390, height: 500 });
    await page.goto(TAB);
    await page.getByRole("button", { name: "Generate and set secret" }).click();
    const dialog = page.getByRole("dialog", { name: "Secret for the Kept webhook" });
    const field = dialog.getByTestId("kept-secret");
    await expect(field).toBeVisible();
    const inside = async (locator: ReturnType<Page["locator"]>) => {
      const box = (await locator.boundingBox())!;
      return box.y >= 0 && box.y + box.height <= 500 && box.x >= 0 && box.x + box.width <= 390;
    };
    // Where the page is scrolled does not matter: the field is in the first screen of the dialog, the footer sticks.
    expect(await inside(field)).toBe(true);
    const done = dialog.getByRole("button", { name: "Done" });
    expect(await inside(done)).toBe(true);
    // Scrolled to the end of the dialog, the buttons are still in sight.
    await dialog.getByRole("button", { name: "Close without copying" }).scrollIntoViewIfNeeded();
    expect(await inside(done)).toBe(true);
    // The footer sits flush with the bottom edge of the dialog: no strip below it where the scrolled content shows through.
    const gap = async () => {
      const footer = (await done.locator("xpath=..").boundingBox())!;
      const modal = (await dialog.locator("xpath=..").boundingBox())!;
      return modal.y + modal.height - (footer.y + footer.height);
    };
    for (const top of [0, 80, 100000]) {
      await dialog.locator("xpath=..").evaluate((el, y) => (el.scrollTop = y), top);
      expect(Math.abs((await gap()) - 1), `scrolled to ${top}`).toBeLessThanOrEqual(1);
    }
    await shoot(page, "dialog-keyboard", [[390, 500]]);
    await dialog.getByRole("button", { name: "Close without copying" }).click();
    await expect(dialog).toHaveCount(0);
  });

  test("the German page and dialog", async ({ signedInPage: page, browser, request }) => {
    const set = await request.put(`${MAIN.url}${BASE}/secret`, { headers: keyHeader(), data: { secret: "c".repeat(64) } });
    expect(set.ok(), await set.text()).toBe(true);
    const context = await browser.newContext({ baseURL: MAIN.url, locale: "de-DE", storageState: await page.context().storageState(), viewport: { width: 1280, height: 900 } });
    try {
      // The language is a choice kept in the browser (`lph.lang`), not read from the locale.
      await context.addInitScript(() => localStorage.setItem("lph.lang", "de"));
      const german = await context.newPage();
      await german.goto(TAB);
      await expect(german.getByRole("region", { name: "Kept-Etiketten empfangen" })).toBeVisible();
      await expect(german.getByText(/Geändert /)).toBeVisible();
      await shoot(german, "tab-german");
      await german.getByRole("button", { name: "Geheimnis erneuern" }).click();
      const ask = german.getByRole("alertdialog", { name: "Geheimnis erneuern?" });
      await expect(ask).toBeVisible();
      await ask.getByRole("button", { name: "Erneuern und neues Geheimnis anzeigen" }).click();
      await expect(german.getByRole("dialog", { name: "Neues Geheimnis für den Kept-Webhook" }).getByTestId("kept-secret")).toBeVisible();
      await shoot(german, "dialog-german");
    } finally {
      await context.close();
    }
  });
});
