// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { randomUUID } from "node:crypto";
import type { Locator, Page } from "@playwright/test";
import { expect, mainKey, test } from "./fixtures";
import { clearInbox } from "./inbox-seed";

// 1.9.0 P5b (#551): the layout of a Kept line in the print inbox, on the real hub. A Kept line chooses one of six styles
// and a direction (the hub's `kept_style` layout), Classic shows its content type and preset, an old line keeps its
// previous layout until a style is chosen, and on a 390 x 500 screen (the on-screen keyboard has taken the rest) the
// focused select, its list and the print bar stay in view.
//
// The hub polls one tape printer, the Bench PT-P750W with 12 mm tape, and draws the inbox preview and check for it:
// that is the narrow tape (across is off, the Tower falls back). Everything is the real hub with its fake Kept (container
// 7KQ4MZ, thing 3FHT9Z).

const BOX = "7KQ4MZ";
const BOX_NAME = "Box Cables (14 × 18 × 10 cm)";
const DRILL = "3FHT9Z";
const DRILL_NAME = "Cordless Drill";
const HEIGHT = 500;
const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const SHOTS = process.env.KEPT_INBOX_SHOTS;

type StoredLine = { id: string; item_ref: string; layout: Record<string, unknown> | null; version: number };

/** The hub polls one tape printer, the Bench PT-P750W with 12 mm tape: the inbox preview and check are drawn for that tape. */
async function usePt(page: Page): Promise<void> {
  const printers = (await (await page.request.get("/api/v1/printers")).json()) as { id: string; name: string }[];
  const id = printers.find((p) => p.name === "Bench PT-P750W")!.id;
  await page.evaluate((printer) => localStorage.setItem("lph.printer", printer), id);
}

/** Puts Kept lines into the inbox the way the hub's own add does; a layout is only sent when the test wants an old one. */
async function seed(page: Page, lines: { ref: string; name: string; layout?: Record<string, unknown> }[]): Promise<void> {
  await clearInbox(page.request);
  const response = await page.request.post("/api/v1/inbox/items", {
    headers: KEY(),
    data: {
      items: lines.map((l) => ({ lookup: { app: "kept", identifier: l.ref }, ...(l.layout ? { layout: l.layout } : {}), data: { title: l.name, primary_id: l.ref }, idempotency_key: randomUUID() })),
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
}

const stored = async (page: Page, ref: string): Promise<StoredLine> => {
  const inbox = (await (await page.request.get("/api/v1/inbox", { headers: KEY() })).json()) as { items: StoredLine[] };
  return inbox.items.find((l) => l.item_ref === ref)!;
};

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const chip = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^Label layout of ${escape(name)}:`) });
const panel = (page: Page, name: string) => page.getByRole("group", { name: `Label layout for ${name}` });

async function expectInView(locator: Locator, what: string) {
  const box = await locator.boundingBox();
  expect(box, `${what} has a box`).not.toBeNull();
  expect(box!.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${what} ends inside the view`).toBeLessThanOrEqual(HEIGHT + 1);
}

async function shoot(page: Page, name: string, sizes: ReadonlyArray<readonly [number, number, boolean]>): Promise<void> {
  if (!SHOTS) return;
  const original = page.viewportSize()!;
  for (const [width, height, fullPage] of sizes) {
    for (const scheme of ["light", "dark"] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: scheme });
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${SHOTS}/${name}-${width}x${height}-${scheme}.png`, fullPage });
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize(original);
}

test.describe("the layout of a Kept line (#551)", () => {
  test.use({ serviceWorkers: "block" });
  test.afterEach(async ({ request }) => {
    await clearInbox(request);
  });

  test("a style and a direction are chosen, the hub answers what they mean on the roll, and the layout is stored as kept_style", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 1280, height: 900 });
    await seed(page, [{ ref: BOX, name: BOX_NAME }, { ref: DRILL, name: DRILL_NAME }]);
    await usePt(page);
    await page.goto("/inbox");

    // A fresh hub files a Kept line under the kind's style, in automatic direction.
    await expect(chip(page, BOX_NAME)).toHaveText(/Kept style · Automatic/);
    expect(await stored(page, BOX)).toMatchObject({ layout: { kind: "kept_style", style: "kept", orientation: "auto" } });
    await chip(page, BOX_NAME).click();
    const editor = panel(page, BOX_NAME);
    await expect(editor).toBeVisible();
    // No generic layout is offered for a Kept line.
    await expect(page.getByRole("combobox", { name: new RegExp(`Layout of ${escape(BOX_NAME)}`) })).toHaveCount(0);
    const picture = editor.getByRole("img", { name: "Label preview" });
    await expect(picture).toBeVisible();
    await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
    await expect(editor.getByText(/Drawn as/)).toBeVisible();
    // 12 mm tape: the hub names Across as not drawn, with its reason; Along is open.
    const direction = editor.getByRole("radiogroup", { name: "Direction" });
    await expect(direction.getByRole("radio", { name: "Across", exact: true })).toBeDisabled();
    await expect(direction.getByRole("radio", { name: "Along", exact: true })).toBeEnabled();
    await expect(direction.getByText("This tape is too narrow for an across label.")).toBeVisible();
    await shoot(page, "t16-inbox-kept", [[1280, 900, true], [390, 800, true]]);

    await editor.getByRole("button", { name: /Style/ }).click();
    await expect(page.getByRole("listbox").getByRole("option")).toHaveCount(6);
    await page.getByRole("option", { name: /^Tower/ }).click();
    await expect(chip(page, BOX_NAME)).toHaveText(/Tower · Automatic/);
    expect(await stored(page, BOX)).toMatchObject({ layout: { kind: "kept_style", style: "tower", orientation: "auto" } });
    // The Tower does not exist on 12 mm tape: the hub draws the Kept style and says so.
    await expect(editor.getByText("Style changed")).toBeVisible();
    await expect(editor.getByText("Tower is not available on this tape. Drawn as Kept style.")).toBeVisible();
    await shoot(page, "t16-inbox-tower", [[1280, 900, true], [390, 800, true]]);

    // Classic keeps its two choices; the other styles hide them.
    await editor.getByRole("button", { name: /Style/ }).click();
    await page.getByRole("option", { name: /^Classic/ }).click();
    await expect(editor.getByRole("button", { name: /Content type/ })).toBeVisible();
    await expect(editor.getByRole("button", { name: /Layout preset/ })).toBeVisible();
    await expect(chip(page, BOX_NAME)).toHaveText(/Classic · Automatic/);
    expect(await stored(page, BOX)).toMatchObject({ layout: { kind: "kept_style", style: "classic", orientation: "auto", classic: { content_type: "qr_three_lines", layout_preset: "compact" } } });
    await editor.getByRole("button", { name: /Content type/ }).click();
    await page.getByRole("option", { name: "QR code with two lines" }).click();
    await expect.poll(async () => (await stored(page, BOX)).layout).toMatchObject({ classic: { content_type: "qr_two_lines", layout_preset: "compact" } });
    await shoot(page, "t16-inbox-classic", [[1280, 900, true], [390, 800, true]]);

    await editor.getByRole("button", { name: /Style/ }).click();
    await page.getByRole("option", { name: /^Headline/ }).click();
    await expect(editor.getByRole("button", { name: /Content type/ })).toHaveCount(0);
    // The wide style list is drawn over the direction group until it has closed: a click on Along that comes while it still
    // fades out lands on one of its options (CI hit the Kind bar), so the test waits for the list and the choice to be gone.
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect.poll(async () => (await stored(page, BOX)).layout).toMatchObject({ style: "headline", orientation: "auto" });
    await direction.locator("label", { has: page.getByRole("radio", { name: "Along", exact: true }) }).click();
    await expect.poll(async () => (await stored(page, BOX)).layout).toEqual({ kind: "kept_style", style: "headline", orientation: "along" });

    // The other line keeps its own layout.
    expect(await stored(page, DRILL)).toMatchObject({ layout: { kind: "kept_style", style: "kept", orientation: "auto" } });
  });

  test("a line from before Kept styles shows its previous layout until a style is chosen", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 1280, height: 900 });
    await seed(page, [{ ref: DRILL, name: DRILL_NAME, layout: { kind: "content_type", content_type: "qr_two_lines" } }]);
    await usePt(page);
    await page.goto("/inbox");
    await expect(chip(page, DRILL_NAME)).toHaveText(/Previous layout \(QR code, code and title\)/);
    await chip(page, DRILL_NAME).click();
    const editor = panel(page, DRILL_NAME);
    await expect(editor.getByText("This line keeps its old layout.")).toBeVisible();
    await expect(editor.getByRole("button", { name: /Style/ })).toHaveText(/Previous layout: QR code, code and title/);
    await shoot(page, "t16-inbox-old", [[1280, 900, true], [390, 800, true]]);
    // Looking at it changes nothing.
    expect((await stored(page, DRILL)).layout).toEqual({ kind: "content_type", content_type: "qr_two_lines" });
    await editor.getByRole("button", { name: /Style/ }).click();
    await expect(page.getByRole("listbox").getByRole("option")).toHaveCount(7);
    await page.getByRole("option", { name: /^Name first/ }).click();
    await expect.poll(async () => (await stored(page, DRILL)).layout).toEqual({ kind: "kept_style", style: "name_first", orientation: "auto" });
    await expect(editor.getByText("This line keeps its old layout.")).toHaveCount(0);
  });

  test("stays usable with the keyboard open on a short phone", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 390, height: HEIGHT });
    await seed(page, [{ ref: BOX, name: BOX_NAME }]);
    await usePt(page);
    await page.goto("/inbox");
    await chip(page, BOX_NAME).click();
    const editor = panel(page, BOX_NAME);
    const select = editor.getByRole("button", { name: /Style/ });
    await select.scrollIntoViewIfNeeded();
    await select.focus();
    await expectInView(select, "the focused Style select");
    await select.click();
    const options = page.getByRole("listbox").getByRole("option");
    await expect(options.first()).toBeVisible();
    await expectInView(options.first(), "the first style of the list");
    // The list keeps the select in sight too: the person sees which field they are choosing for.
    await expectInView(select, "the Style select with its list open");
    await shoot(page, "t16-inbox-keyboard", [[390, HEIGHT, false]]);
    await page.keyboard.press("Escape");
    // The phone's print bar stays in view at the bottom.
    await expectInView(page.getByRole("button", { name: /^Print \d+ of \d+ labels?$/ }), "the print button");
  });
});
