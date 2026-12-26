// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Locator, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, test } from "./fixtures";

// 1.9.0 P5a (#489): the rule editor and the rule tester with the Kept source, on the real hub. A rule for containers is
// built in the editor (print now on the sheet printer), and the tester is given Kept's container sample: the rule wins,
// the answer says the copies come from Kept, and the label is drawn. Nothing is printed or stored by the test.

const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const RULE = "e2e kept boxes";
const HEIGHT = 500;

type RulesRead = { integrations: Array<{ integration: string; version: number; rules: Array<{ id: string; name: string | null }> }> };
const keptRules = async (page: Page) => ((await (await page.request.get(`${MAIN.url}/api/v1/print-rules`, { headers: KEY() })).json()) as RulesRead).integrations.find((i) => i.integration === "kept")!;

/** The box lies inside the visible area of a 390 x 500 screen (the on-screen keyboard has taken the rest). */
async function expectInView(locator: Locator, what: string) {
  const box = await locator.boundingBox();
  expect(box, `${what} has a box`).not.toBeNull();
  expect(box!.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${what} ends inside the view`).toBeLessThanOrEqual(HEIGHT + 1);
}

/** Screens named by `KEPT_RULES_SHOTS` (a directory): light and dark, with the 150 ms colour transitions given time to settle. */
async function shoot(page: Page, name: string, sizes: ReadonlyArray<readonly [number, number]>): Promise<void> {
  const dir = process.env.KEPT_RULES_SHOTS;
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

test.describe("Kept rules (#489)", () => {
  test.afterEach(async ({ signedInPage: page }) => {
    // No rule of this file stays.
    const before = await keptRules(page);
    let version = before.version;
    for (const rule of before.rules.filter((r) => r.name === RULE)) {
      const gone = await page.request.delete(`${MAIN.url}/api/v1/print-rules/kept/rules/${rule.id}?version=${version}`, { headers: KEY() });
      expect(gone.ok(), await gone.text()).toBe(true);
      version = ((await gone.json()) as { version: number }).version;
    }
  });

  test("a rule for containers sends the sample to the sheet printer and the tester says so", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/rules/kept/new");
    await expect(page.getByRole("heading", { level: 2, name: "New rule" })).toBeVisible();
    // Copies are the sender's: a read-only note instead of the stepper.
    const decision = page.getByRole("group", { name: "Decision 1" });
    await expect(decision.getByText("As chosen in Kept")).toBeVisible();
    await expect(decision.getByRole("button", { name: "More copies" })).toHaveCount(0);

    await page.getByRole("textbox", { name: "Name (optional)" }).fill(RULE);
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    // The seven properties, each with its hint.
    await condition.getByRole("button", { name: /Property$/ }).click();
    await expect(page.getByRole("option")).toHaveCount(7);
    await expect(page.getByRole("option", { name: /Place kind/ })).toContainText("Shelf, room (places only)");
    await shoot(page, "t13-properties", [[1280, 900]]);
    await page.keyboard.press("Escape");
    await condition.locator("label", { has: page.getByRole("radio", { name: "Container", exact: true }) }).click();
    await decision.locator("label", { has: page.getByRole("radio", { name: "Print now", exact: true }) }).click();
    await decision.getByRole("button", { name: /Printer$/ }).click();
    await page.getByRole("option", { name: /Office page printer/ }).click();
    await decision.getByRole("button", { name: /Sheet type$/ }).click();
    await page.getByRole("option").first().click();
    await expect(page.getByRole("status", { name: "This rule says" })).toContainText("copies as chosen in Kept");
    await shoot(page, "t13-editor", [[1280, 900]]);
    await page.getByRole("button", { name: "Save rule" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Print rules" })).toBeVisible();
    const saved = (await keptRules(page)).rules.find((r) => r.name === RULE) as unknown as { outcome: { decisions: Array<{ copies: number; target: string }> } };
    expect(saved.outcome.decisions[0]).toMatchObject({ target: "print_now", copies: 1 });

    // The tester, with Kept's container sample.
    await page.goto("/settings/rules/test");
    await expect(page.getByRole("heading", { level: 2, name: "Test rules" })).toBeVisible();
    await page.getByRole("button", { name: /Integration$/ }).click();
    await page.getByRole("option", { name: "Kept", exact: true }).click();
    await page.locator("label", { has: page.getByRole("radio", { name: "Container", exact: true }) }).click();
    await page.getByRole("button", { name: "Run test" }).click();
    const result = page.getByRole("region", { name: "Result" });
    await expect(result.getByText("Nothing was printed or stored")).toBeVisible();
    await expect(result.getByRole("listitem").filter({ hasText: RULE }).getByText("Wins")).toBeVisible();
    await expect(result.getByText(/Print now on Office page printer.*copies as chosen in Kept/)).toBeVisible();
    // The label of the winning decision is drawn by the hub.
    const picture = result.getByRole("img", { name: "Label preview" });
    await expect(picture).toBeVisible();
    await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
    // The shot starts at the result, which is below the form.
    await result.evaluate((el) => el.scrollIntoView({ block: "start" }));
    await shoot(page, "t13-tester-result", [[1280, 900]]);
    // Nothing was printed or parked by the test.
    const jobs = (await (await page.request.get(`${MAIN.url}/api/v1/inbox`, { headers: KEY() })).json()) as { items: unknown[] };
    expect(jobs.items).toHaveLength(0);
  });

  test("the editor and the tester stay usable with the keyboard open on a short phone", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 390, height: HEIGHT });
    await page.goto("/settings/rules/kept/new");
    const name = page.getByRole("textbox", { name: "Name (optional)" });
    await name.focus();
    await page.keyboard.type("e2e keyboard");
    await expectInView(name, "the focused name field");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button");
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    await condition.scrollIntoViewIfNeeded();
    const value = condition.getByRole("button", { name: /Property$/ });
    await value.click();
    await expectInView(page.getByRole("option").first(), "the first property option");
    await page.keyboard.press("Escape");
    // A text property: its value field takes the keyboard and the Save bar stays above it.
    await condition.getByRole("button", { name: /Property$/ }).click();
    await page.getByRole("option", { name: /Place kind/ }).click();
    const text = condition.getByRole("textbox", { name: "Value" });
    await text.focus();
    await page.keyboard.type("shelf");
    await expectInView(text, "the focused value field");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button with a value typed");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the editor does not scroll sideways").toBe(true);
    await shoot(page, "t13-editor-keyboard", [[390, HEIGHT]]);

    await page.goto("/settings/rules/test");
    await page.getByRole("button", { name: /Integration$/ }).click();
    await page.getByRole("option", { name: "Kept", exact: true }).click();
    const label = page.getByRole("textbox", { name: "Name on the label" });
    await label.focus();
    await page.keyboard.type(" Camping");
    await expectInView(label, "the focused name field of the tester");
    await expectInView(page.getByRole("button", { name: "Run test" }), "the Run test button");
    await shoot(page, "t13-tester-keyboard", [[390, HEIGHT]]);
    await page.getByRole("button", { name: "Run test" }).click();
    const result = page.getByRole("region", { name: "Result" });
    await expect(result).toBeVisible();
    await expect(result.getByRole("img", { name: "Label preview" })).toBeVisible();
    await result.getByRole("heading", { name: "The label this decision would print" }).evaluate((el) => el.scrollIntoView({ block: "start" }));
    await shoot(page, "t13-tester-label-keyboard", [[390, HEIGHT]]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the tester does not scroll sideways").toBe(true);
  });

  // 1.9.0 P5b (#551, mockup P5b-5): a Kept decision names one of six styles and a direction instead of a generic layout,
  // Classic shows its content type and preset, and the tester says which variant the hub drew for the winning decision.
  test("a Kept decision names a style and a direction and the tester says what was drawn (#551)", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/settings/rules/kept/new");
    await expect(page.getByRole("heading", { level: 2, name: "New rule" })).toBeVisible();
    await page.getByRole("textbox", { name: "Name (optional)" }).fill(RULE);
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    await condition.locator("label", { has: page.getByRole("radio", { name: "Container", exact: true }) }).click();
    const decision = page.getByRole("group", { name: "Decision 1" });
    // No generic layout: the Style field and the direction.
    await expect(decision.getByRole("button", { name: /Layout$/ })).toHaveCount(0);
    await decision.getByRole("button", { name: /Style$/ }).click();
    await expect(page.getByRole("option")).toHaveCount(7);
    await shoot(page, "t17-styles", [[1280, 900]]);
    await page.getByRole("option", { name: /^Classic/ }).click();
    await decision.getByRole("button", { name: /Content type$/ }).click();
    await page.getByRole("option", { name: "QR code with two lines" }).click();
    await shoot(page, "t17-classic", [[1280, 900]]);
    await decision.getByRole("button", { name: /Style$/ }).click();
    await page.getByRole("option", { name: /^Tower/ }).click();
    // The Tower takes Automatic: it draws the Tower on every medium that has one.
    const direction = decision.getByRole("radiogroup", { name: "Direction" });
    await expect(direction.getByRole("radio", { name: "Automatic" })).toBeChecked();
    await expect(direction.getByRole("radio", { name: "Across" })).toBeDisabled();
    await expect(direction.getByRole("radio", { name: "Along" })).toBeDisabled();
    await shoot(page, "t17-tower", [[1280, 900]]);
    await decision.getByRole("button", { name: /Style$/ }).click();
    await page.getByRole("option", { name: /^Name first/ }).click();
    await direction.locator("label", { has: page.getByRole("radio", { name: "Along", exact: true }) }).click();
    await expect(page.getByRole("status", { name: "This rule says" })).toContainText("style Name first, direction Along");
    await shoot(page, "t17-editor", [[1280, 900]]);
    await page.getByRole("button", { name: "Save rule" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Print rules" })).toBeVisible();
    const saved = (await keptRules(page)).rules.find((r) => r.name === RULE) as unknown as { outcome: { decisions: Array<{ layout: unknown }> } };
    expect(saved.outcome.decisions[0]!.layout).toEqual({ kind: "kept_style", style: "name_first", orientation: "along" });

    // The tester draws the winning decision with that style and names the variant the hub answered.
    await page.goto("/settings/rules/test");
    await page.getByRole("button", { name: /Integration$/ }).click();
    await page.getByRole("option", { name: "Kept", exact: true }).click();
    await page.locator("label", { has: page.getByRole("radio", { name: "Container", exact: true }) }).click();
    await page.getByRole("button", { name: "Run test" }).click();
    const result = page.getByRole("region", { name: "Result" });
    await expect(result.getByRole("listitem").filter({ hasText: RULE }).getByText("Wins")).toBeVisible();
    await expect(result.getByRole("heading", { name: "What would happen" }).locator("..")).toContainText("style Name first, direction Along, copies as chosen in Kept");
    // The hub draws for the 62 mm roll: Name first has no form there and no Kept label prints along it, so the answer says
    // both: what it drew instead, and that it printed across.
    await expect(result.getByText(/^Drawn as/)).toContainText("Headline, across");
    await expect(result.getByText("Style changed")).toBeVisible();
    await expect(result.getByText(/Name first is not available on this tape\. Drawn as Headline\./)).toBeVisible();
    await expect(result.getByText("Direction changed")).toBeVisible();
    await expect(result.getByText("The 62 mm roll prints Kept labels across only. Printed across.")).toBeVisible();
    await result.evaluate((el) => el.scrollIntoView({ block: "start" }));
    await shoot(page, "t17-tester-result", [[1280, 900]]);
  });

  test("the style and the direction stay usable with the keyboard open on a short phone (#551)", async ({ signedInPage: page }) => {
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await page.setViewportSize({ width: 390, height: HEIGHT });
    await page.goto("/settings/rules/kept/new");
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    await condition.getByRole("button", { name: /Property$/ }).click();
    await page.getByRole("option", { name: /Place kind/ }).click();
    const text = condition.getByRole("textbox", { name: "Value" });
    await text.focus();
    await page.keyboard.type("shelf");
    await expectInView(text, "the focused value field");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button");
    await shoot(page, "t17-editor-keyboard", [[390, HEIGHT]]);
    const decision = page.getByRole("group", { name: "Decision 1" });
    const style = decision.getByRole("button", { name: /Style$/ });
    await style.scrollIntoViewIfNeeded();
    await style.click();
    await expectInView(page.getByRole("option").first(), "the first style option");
    await shoot(page, "t17-styles-keyboard", [[390, HEIGHT]]);
    await page.getByRole("option", { name: /^Classic/ }).click();
    await decision.getByRole("button", { name: /Content type$/ }).scrollIntoViewIfNeeded();
    await decision.getByRole("button", { name: /Content type$/ }).click();
    // By name: the list of styles is still in the page while it fades out, and its first option lies far above the view.
    await expectInView(page.getByRole("listbox", { name: /Content type/ }).getByRole("option").first(), "the first content type option");
    await shoot(page, "t17-classic-keyboard", [[390, HEIGHT]]);
    await page.keyboard.press("Escape");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button with Classic chosen");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the editor does not scroll sideways").toBe(true);
  });

  // Artifact, not a gate: the German texts of the Kept editor and tester (a long German word must not push the page sideways).
  test("German texts fit a phone (artifact)", async ({ signedInPage: page }) => {
    test.skip(!process.env.KEPT_RULES_SHOTS, "screenshots are an artifact, taken only with KEPT_RULES_SHOTS");
    await page.evaluate(() => localStorage.setItem("lph.lang", "de"));
    try {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto("/settings/rules/kept/new");
      await expect(page.getByRole("button", { name: "Regel speichern" })).toBeVisible();
      await page.getByRole("button", { name: "Bedingung hinzufügen" }).click();
      await shoot(page, "t13-de-editor", [[390, 844], [1280, 900]]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the German editor fits").toBe(true);
      await page.goto("/settings/rules/test");
      await page.getByRole("button", { name: /Integration$/ }).click();
      await page.getByRole("option", { name: "Kept", exact: true }).click();
      await page.getByRole("button", { name: "Test ausführen" }).click();
      const result = page.getByRole("region", { name: "Ergebnis" });
      await expect(result.getByRole("img", { name: "Etikettenvorschau" })).toBeVisible();
      await result.evaluate((el) => el.scrollIntoView({ block: "start" }));
      await shoot(page, "t13-de-tester-result", [[390, 844], [1280, 900]]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the German tester fits").toBe(true);
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
  });

  // Artifact, not a gate: the answer of a hub without a web address. The e2e hub has one, so the tester's answer is
  // changed on its way to the page (the label carries no code and the hub says a web address is needed).
  test("the web address notice (artifact)", async ({ signedInPage: page }) => {
    test.skip(!process.env.KEPT_RULES_SHOTS, "screenshots are an artifact, taken only with KEPT_RULES_SHOTS");
    await page.route("**/api/v1/print-rules/test", async (route) => {
      const response = await route.fetch();
      const body = (await response.json()) as { label?: { qr_payload?: string | null }; label_blocked?: string | null; decisions: Array<{ target: string; printer: string | null }> };
      if (body.label) body.label.qr_payload = null;
      // The hub blocks only a print now on a tape printer: the winning decision is one.
      body.decisions = body.decisions.map((d, i) => (i === 0 ? { ...d, target: "print_now", printer: "bench-pt" } : d));
      body.label_blocked = "web_address_required";
      await route.fulfill({ response, json: body });
    });
    try {
      for (const [lang, test_, integration] of [["en", "Run test", "Kept"], ["de", "Test ausführen", "Kept"]] as const) {
        await page.evaluate((l) => localStorage.setItem("lph.lang", l), lang);
        await page.setViewportSize({ width: 390, height: HEIGHT });
        await page.goto("/settings/rules/test");
        await page.getByRole("button", { name: /Integration$/ }).click();
        await page.getByRole("option", { name: integration, exact: true }).click();
        await page.getByRole("button", { name: test_ }).click();
        const note = page.getByRole("note").filter({ hasText: /Kept/ }).first();
        await expect(note).toBeVisible();
        await expect(page.getByRole("img", { name: /^(Label preview|Etikettenvorschau)$/ })).toBeVisible();
        await note.evaluate((el) => el.scrollIntoView({ block: "start" }));
        await shoot(page, `t13-blocked-${lang}`, [[390, HEIGHT], [1280, 900]]);
      }
    } finally {
      await page.unroute("**/api/v1/print-rules/test");
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
  });
});
