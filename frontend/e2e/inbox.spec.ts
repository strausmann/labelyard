// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Browser, BrowserContext, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, resetPagePrinter, setPagePrinter, signInWith, test } from "./fixtures";
import { clearInbox, numberedLines, seedInbox } from "./inbox-seed";

/*
 * The print inbox end to end (P3 spec section 15): the list lives on the hub, so a second browser sees an add at once;
 * a Grocy label parked by the default shows up with a notification; a sheet page prints the device's selection onto the
 * sheet; what was not selected stays; the print bar and the sheet preview stay usable with the on-screen keyboard open;
 * the changes of a refreshed line open in a sheet that Back closes.
 */

const SHOTS = process.env.E2E_SHOTS_DIR;
const SHEET = "L4736-0001"; // 48 cells, seeded partly used: tests here only look at it, none prints onto it
const TYPE_48 = "avery-zweckform-l4736rev";

const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const list = (page: Page) => page.getByRole("list", { name: "Print inbox" });
const lines = (page: Page) => list(page).getByRole("listitem");
const noSideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const sheetUsed = async (page: Page, code: string) => ((await (await page.request.get(`/api/v1/sheets/${code}`)).json()) as { used: number }).used;
const inboxLines = async (page: Page) => ((await (await page.request.get("/api/v1/inbox", { headers: KEY() })).json()) as { items: unknown[] }).items.length;
const printerId = async (page: Page, name: string) => ((await (await page.request.get("/api/v1/printers")).json()) as Array<{ id: string; name: string }>).find((p) => p.name === name)!.id;
/** The selection is per device and survives a reseed as "nothing ticked": tick everything, whatever an earlier test left. */
const selectAll = (page: Page) => page.getByRole("checkbox", { name: "Select all lines" }).check();
const choosePrinter = async (page: Page, name: string) => {
  const id = await printerId(page, name);
  await page.evaluate((p) => localStorage.setItem("lph.printer", p), id);
};

/** A hub setting the way the page writes it: the session cookie plus the CSRF token of the session. */
async function putSettings(page: Page, values: Record<string, unknown>): Promise<void> {
  const status = await page.evaluate(async (v) => {
    const session = await (await fetch("/api/v1/auth/session")).json();
    const response = await fetch("/api/v1/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
      body: JSON.stringify({ values: v }),
    });
    return response.status;
  }, values);
  expect(status).toBe(200);
}

async function signedIn(browser: Browser, size = { width: 1280, height: 900 }): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ baseURL: MAIN.url, viewport: size });
  const page = await context.newPage();
  await page.goto("/");
  await signInWith(page, mainKey());
  await expect(page.getByRole("navigation", { name: /^(Main|Tabs)$/ }).first()).toBeVisible();
  await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
  return { context, page };
}

// One sign-in per context for the whole file: the hub limits sign-ins per minute.
test.describe.serial("print inbox", () => {
  let one: Page;
  let two: Page;
  let contexts: BrowserContext[] = [];
  let webhookToken = "";
  let webhookKeyId = "";

  test.beforeAll(async ({ browser }) => {
    const a = await signedIn(browser);
    const b = await signedIn(browser);
    contexts = [a.context, b.context];
    one = a.page;
    two = b.page;
    await clearInbox(one.request);
    // Grocy's label webhook needs the switch on and a print-scope key (its token): both are undone in afterAll.
    await putSettings(one, { "integrations.grocy.label.enabled": true });
    const created = await one.request.post("/api/v1/admin/api-keys", { headers: KEY(), data: { name: "e2e inbox webhook key", scopes: ["print"] } });
    expect(created.status()).toBe(201);
    const body = (await created.json()) as { plaintext: string; key_id: string };
    webhookToken = body.plaintext;
    webhookKeyId = body.key_id;
  });
  test.afterAll(async () => {
    await clearInbox(one.request);
    await putSettings(one, { "integrations.grocy.label.enabled": false });
    const revoked = await one.request.delete(`/api/v1/admin/api-keys/${webhookKeyId}`, { headers: KEY() });
    expect(revoked.status()).toBe(204);
    for (const context of contexts) await context.close();
  });
  test.afterEach(async () => {
    await resetPagePrinter(one);
    // The renamed source of a refresh test must not reach later tests or files, whatever happened inside the test.
    await one.request.post(`${MAIN.url}/__e2e/lookup/reset`);
  });

  /** One Grocy label the way Grocy's webhook sends it. */
  const sendGrocyLabel = (page: Page, name: string, code: string) =>
    page.request.post(`/api/v1/webhook/grocy/label?token=${encodeURIComponent(webhookToken)}`, { data: { grocycode: code, chore: name } });

  test("inbox: the old cart addresses lead to the print inbox", async () => {
    // Bookmarks, scanned sheet codes and old links point at /cart: they land on the inbox and keep the sheet and the tray.
    await one.goto("/cart");
    await expect(one).toHaveURL(/\/inbox$/);
    await expect(one.getByRole("heading", { level: 1, name: "Print inbox" })).toBeVisible();
    await one.goto(`/cart?sheet=${SHEET}&tray=main-tray`);
    await expect(one).toHaveURL(new RegExp(`/inbox\\?sheet=${SHEET}&tray=main-tray$`));
    await expect(one.getByRole("heading", { level: 1, name: "Print inbox" })).toBeVisible();
  });

  test("inbox: two contexts stay in sync", async () => {
    await clearInbox(one.request);
    await two.goto("/inbox");
    await expect(two.getByText("The print inbox is empty.")).toBeVisible();
    // Context one adds from an item page; context two never reloads.
    await one.goto("/product/3");
    await one.getByRole("region", { name: "Print", exact: true }).getByRole("button", { name: "Add to print inbox" }).click();
    await expect(one.getByText("Added to the print inbox.")).toBeVisible();
    await expect(lines(two)).toHaveCount(1, { timeout: 15_000 });
    await expect(two.getByRole("link", { name: "Print inbox, 1 item" })).toBeVisible();
    // The other way round: a removal in context two empties the list of context one.
    await one.goto("/inbox");
    await expect(lines(one)).toHaveCount(1);
    await two.getByRole("button", { name: /^Remove / }).click();
    await expect(two.getByText("The print inbox is empty.")).toBeVisible();
    await expect(one.getByText("The print inbox is empty.")).toBeVisible({ timeout: 15_000 });
  });

  test("inbox: a parked Grocy label shows up with a notification", async () => {
    await clearInbox(one.request);
    await two.goto("/inbox");
    await expect(two.getByText("The print inbox is empty.")).toBeVisible();
    const sent = await sendGrocyLabel(one, "Water the plants", "grcy:c:3");
    expect(sent.status()).toBe(202);
    // The default of the e2e hub parks it; the open page gets it without a reload.
    await expect(lines(two)).toHaveCount(1, { timeout: 15_000 });
    await expect(lines(two).first()).toContainText("Water the plants");
    await two.getByRole("button", { name: /^Notifications/ }).click();
    const panel = two.getByRole("dialog", { name: "Notifications" });
    await expect(panel.getByText("1 label waits in the print inbox")).toBeVisible();
    await two.keyboard.press("Escape");
    await expect(panel).toBeHidden();
  });

  test("inbox: scan to sheet prints and removes the line", async () => {
    // A sheet of its own: this test prints onto it, and the seeded L4736-0001 keeps the count the page-printer spec asserts.
    await one.request.post(`${MAIN.url}/__e2e/tray-loading/reset`);
    await resetPagePrinter(one);
    const first = [{ content_type: "text_two_lines", data: { title: "E2E inbox sheet", primary_id: "S-1" } }];
    const created = await one.request.post("/api/v1/print/office-page/sheet", {
      data: { items: first, placements: [{ new_sheet: { type: TYPE_48 } }] },
      headers: KEY(),
    });
    expect(created.ok()).toBe(true);
    const sheetCode = ((await created.json()) as { pages: { sheet_code: string }[] }).pages[0]!.sheet_code;
    await expect
      .poll(async () => ((await (await one.request.get(`/api/v1/sheets/${sheetCode}`, { headers: KEY() })).json()) as { id_printed: boolean }).id_printed, {
        timeout: 20_000,
      })
      .toBe(true);
    await setPagePrinter(one, { job_script: [3, 5, 9] });
    await choosePrinter(one, "Office page printer");
    await seedInbox(
      one.request,
      [{ app: "grocy", ref: "7", title: "Flour", primaryId: "7", copies: 2 }, { app: "grocy", ref: "8", title: "Oats", primaryId: "8", copies: 1 }],
    );
    const before = await sheetUsed(one, sheetCode);
    // What a scan of the sheet's code opens: the sheet page, with the device's selection offered for this sheet.
    await one.goto(`/sheet/${sheetCode}`);
    await expect(one.getByRole("heading", { level: 1, name: sheetCode })).toBeVisible();
    await one.getByRole("link", { name: "Print 3 labels onto this sheet" }).click();
    await expect(one).toHaveURL(new RegExp(`/inbox\\?sheet=${sheetCode}`));
    await expect(one.getByRole("combobox", { name: "Sheet", exact: true })).toHaveValue(sheetCode);
    await expect(one.getByText("3 printed now")).toBeVisible({ timeout: 30_000 });
    await one.getByRole("button", { name: `Print 3 of 3 labels onto ${sheetCode}` }).click();
    await expect(one.getByRole("status", { name: "Sent to the print queue" })).toBeVisible();
    // The line is gone and the cells are used once the printer reports the job done.
    await expect.poll(() => inboxLines(one), { timeout: 20_000 }).toBe(0);
    await expect.poll(() => sheetUsed(one, sheetCode), { timeout: 40_000, intervals: [1000] }).toBe(before + 3);
    await one.request.post(`${MAIN.url}/__e2e/tray-loading/reset`);
    await expect
      .poll(async () => (await one.request.post(`/api/v1/sheets/${sheetCode}/discard`, { headers: KEY() })).status(), { timeout: 20_000 })
      .toBeLessThan(300);
  });

  test("inbox: unselected lines survive a partial print and a reload", async () => {
    await choosePrinter(one, "Bench PT-P750W");
    await seedInbox(one.request, numberedLines(3));
    await one.goto("/inbox");
    await expect(lines(one)).toHaveCount(3);
    await expect(one.getByText("3 selected")).toBeVisible();
    await one.getByRole("checkbox", { name: "Select Item 2" }).uncheck();
    await expect(one.getByRole("button", { name: "Print 2 of 3 labels" })).toBeEnabled();
    await one.getByRole("button", { name: "Print 2 of 3 labels" }).click();
    await expect(one.getByText(/2 labels sent to Bench PT-P750W/)).toBeVisible();
    await expect(lines(one)).toHaveCount(1);
    await one.reload();
    await expect(lines(one)).toHaveCount(1);
    await expect(lines(one).first()).toContainText("Item 2");
    // What was left out stays out: nothing is ticked again behind the person's back.
    await expect(one.getByText("0 selected")).toBeVisible();
    await expect(one.getByRole("button", { name: "Print 0 of 1 label" })).toBeDisabled();
  });

  test("inbox: the print bar sits above the tab bar and keeps the focused copies field and Print in view with the keyboard open", async () => {
    await choosePrinter(one, "Bench PT-P750W");
    await seedInbox(one.request, numberedLines(3));
    // 390 x 844: the phone, tab bar at the bottom.
    await one.setViewportSize({ width: 390, height: 844 });
    await one.goto("/inbox");
    await expect(lines(one)).toHaveCount(3);
    await selectAll(one);
    const print = one.getByRole("button", { name: "Print 3 of 3 labels" });
    await expect(print).toBeVisible();
    const tabs = one.getByRole("navigation", { name: "Tabs" });
    const bar = (await print.boundingBox())!;
    const tabBar = (await tabs.boundingBox())!;
    expect(bar.y + bar.height, "Print ends above the tab bar").toBeLessThanOrEqual(tabBar.y + 1);
    expect(await noSideScroll(one)).toBe(true);
    if (SHOTS) {
      mkdirSync(SHOTS, { recursive: true });
      await one.screenshot({ path: resolve(SHOTS, "task-29-inbox-390.png") });
    }
    // 390 x 500: the keyboard takes the lower part of the screen (the viewport resizes the content).
    await one.setViewportSize({ width: 390, height: 500 });
    const copies = one.getByRole("spinbutton", { name: "Copies of Item 3" });
    await copies.scrollIntoViewIfNeeded();
    await copies.focus();
    await one.keyboard.type("2");
    for (const [what, locator] of [["the focused copies field", copies], ["the Print button", print]] as const) {
      const box = (await locator.boundingBox())!;
      expect(box.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
      expect(box.y + box.height, `${what} ends inside the view`).toBeLessThanOrEqual(500);
    }
    // The bar is not laid over the field the person is typing in.
    const fieldBox = (await copies.boundingBox())!;
    const barBox = (await print.boundingBox())!;
    expect(fieldBox.y + fieldBox.height, "the field ends above the print bar").toBeLessThanOrEqual(barBox.y + 1);
    await one.setViewportSize({ width: 1280, height: 900 });
  });

  test("inbox: sheet preview keeps its controls visible with the keyboard open", async () => {
    await choosePrinter(one, "Office page printer");
    await seedInbox(one.request, numberedLines(4));
    await one.setViewportSize({ width: 390, height: 500 });
    await one.goto(`/inbox?sheet=${SHEET}`);
    await selectAll(one);
    await expect(one.getByRole("region", { name: "Print onto a sheet" })).toBeVisible();
    await expect(one.getByText(/4 printed now|4 labels? printed now/)).toBeVisible({ timeout: 30_000 });
    // The sheet field takes the keyboard; its list, the sheet's own Print button and Clear selection stay reachable.
    const sheet = one.getByRole("combobox", { name: "Sheet", exact: true });
    await sheet.scrollIntoViewIfNeeded();
    await sheet.click();
    await expect(one.getByRole("listbox")).toBeVisible();
    const option = one.getByRole("option").first();
    const optionBox = (await option.boundingBox())!;
    expect(optionBox.y, "the first sheet option starts inside the view").toBeGreaterThanOrEqual(0);
    expect(optionBox.y + optionBox.height, "the first sheet option ends inside the view").toBeLessThanOrEqual(500);
    await one.keyboard.press("Escape");
    const print = one.getByRole("button", { name: `Print 4 of 4 labels onto ${SHEET}` });
    await expect(print).toBeVisible();
    const printBox = (await print.boundingBox())!;
    expect(printBox.y, "Print starts inside the view").toBeGreaterThanOrEqual(0);
    expect(printBox.y + printBox.height, "Print ends inside the view").toBeLessThanOrEqual(500);
    await one.setViewportSize({ width: 1280, height: 900 });
  });

  test("inbox: the changes of a refreshed line open in a sheet that Back closes", async () => {
    await choosePrinter(one, "Bench PT-P750W");
    // A line stored from the source, then the source renames its item: refreshing finds the change.
    await seedInbox(one.request, [{ app: "grocy", ref: "7", title: "Flour", primaryId: "7" }]);
    const renamed = await one.request.post(`${MAIN.url}/__e2e/lookup/state`, { data: { suffix: " (renamed)" } });
    expect(renamed.ok()).toBe(true);
    try {
      await one.goto("/inbox");
      await expect(lines(one)).toHaveCount(1);
      await one.getByRole("button", { name: "Refresh data" }).click();
      const changes = one.getByRole("button", { name: /^Show changes: / });
      await expect(changes).toBeVisible({ timeout: 20_000 });
      await changes.click();
      await expect(one).toHaveURL(/\/inbox\?.*diff=/);
      const sheet = one.getByRole("dialog");
      await expect(sheet).toBeVisible();
      // Back closes the sheet and stays on the inbox.
      await one.goBack();
      await expect(one).toHaveURL(/\/inbox$/);
      await expect(sheet).toBeHidden();
      await expect(lines(one)).toHaveCount(1);
    } finally {
      await one.request.post(`${MAIN.url}/__e2e/lookup/reset`);
    }
  });

  // Artifacts, not a gate: the inbox, the sheet preview and the diff sheet in light and dark, desktop and phone.
  test("inbox: screenshots (artifact)", async () => {
    test.skip(!SHOTS, "screenshots are an artifact, taken only with E2E_SHOTS_DIR");
    mkdirSync(SHOTS!, { recursive: true });
    test.setTimeout(120_000);
    await seedInbox(one.request, [{ app: "grocy", ref: "7", title: "Flour", primaryId: "7", copies: 2 }, ...numberedLines(2)]);
    const renamed = await one.request.post(`${MAIN.url}/__e2e/lookup/state`, { data: { suffix: " (renamed)" } });
    expect(renamed.ok()).toBe(true);
    try {
      for (const scheme of ["light", "dark"] as const) {
        await one.emulateMedia({ colorScheme: scheme });
        for (const [width, height] of [
          [1280, 900],
          [390, 844],
        ] as const) {
          await one.setViewportSize({ width, height });
          const name = (view: string) => resolve(SHOTS!, `task-29-${view}-${width}-${scheme}.png`);
          await choosePrinter(one, "Bench PT-P750W");
          await one.goto("/inbox");
          await selectAll(one);
          await expect(lines(one)).toHaveCount(3);
          await one.screenshot({ path: name("inbox"), fullPage: true });
          await one.getByRole("button", { name: "Refresh data" }).click();
          const changes = one.getByRole("button", { name: /^Show changes: / });
          await expect(changes).toBeVisible({ timeout: 20_000 });
          await changes.click();
          await expect(one.getByRole("dialog")).toBeVisible();
          await one.screenshot({ path: name("diff") });
          await one.goBack();
          await choosePrinter(one, "Office page printer");
          await one.goto(`/inbox?sheet=${SHEET}`);
          await selectAll(one);
          await expect(one.getByText(/printed now/)).toBeVisible({ timeout: 30_000 });
          await one.screenshot({ path: name("preview"), fullPage: true });
          expect(await noSideScroll(one)).toBe(true);
        }
      }
    } finally {
      await one.request.post(`${MAIN.url}/__e2e/lookup/reset`);
      await one.emulateMedia({ colorScheme: "light" });
      await one.setViewportSize({ width: 1280, height: 900 });
    }
  });
});
