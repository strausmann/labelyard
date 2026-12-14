// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import type { Locator, Page } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, signInWith, test } from "./fixtures";
import { clearInbox, seedInbox } from "./inbox-seed";

const SHOTS = process.env.E2E_SHOTS_DIR;

/*
 * The print rules end to end (P3 spec section 15): a rule that says "do not print" stops a Grocy webhook, and the rule
 * editor, the tester and the webhook log stay usable on a short viewport (the on-screen keyboard open).
 */

const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
const HEIGHT = 500;

/** Is the whole box inside the visible area of a 390 x 500 screen? */
async function expectInView(locator: Locator, what: string) {
  const box = await locator.boundingBox();
  expect(box, `${what} has a box`).not.toBeNull();
  expect(box!.y, `${what} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${what} ends inside the view`).toBeLessThanOrEqual(HEIGHT + 1);
}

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

type RulesRead = { integrations: Array<{ integration: string; version: number; rules: Array<{ id: string; name: string | null }> }> };
const grocyRules = async (page: Page) => (await (await page.request.get("/api/v1/print-rules", { headers: KEY() })).json() as RulesRead).integrations.find((i) => i.integration === "grocy")!;

// One sign-in for the whole file: the hub limits sign-ins per minute.
test.describe.serial("print rules", () => {
  let page: Page;
  let webhookToken = "";
  let webhookKeyId = "";

  test.beforeAll(async ({ browser }) => {
    page = await (await browser.newContext({ baseURL: MAIN.url, viewport: { width: 1280, height: 900 } })).newPage();
    await page.goto("/");
    await signInWith(page, mainKey());
    await expect(page.getByRole("navigation", { name: /^(Main|Tabs)$/ }).first()).toBeVisible();
    await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    await clearInbox(page.request);
    // Grocy's label webhook needs the switch on and a print-scope key (its token): both are undone in afterAll.
    await putSettings(page, { "integrations.grocy.label.enabled": true });
    const created = await page.request.post("/api/v1/admin/api-keys", { headers: KEY(), data: { name: "e2e rules webhook key", scopes: ["print"] } });
    expect(created.status()).toBe(201);
    const body = (await created.json()) as { plaintext: string; key_id: string };
    webhookToken = body.plaintext;
    webhookKeyId = body.key_id;
  });
  test.afterAll(async () => {
    // Whatever a failed test left: no rule of this file stays.
    const before = await grocyRules(page);
    let version = before.version;
    for (const rule of before.rules.filter((r) => r.name?.startsWith("e2e "))) {
      const gone = await page.request.delete(`/api/v1/print-rules/grocy/rules/${rule.id}?version=${version}`, { headers: KEY() });
      expect(gone.ok(), await gone.text()).toBe(true);
      version = ((await gone.json()) as { version: number }).version;
    }
    await clearInbox(page.request);
    await putSettings(page, { "integrations.grocy.label.enabled": false });
    expect((await page.request.delete(`/api/v1/admin/api-keys/${webhookKeyId}`, { headers: KEY() })).status()).toBe(204);
    await page.context().close();
  });

  const sendGrocyLabel = (name: string, code: string) =>
    page.request.post(`/api/v1/webhook/grocy/label?token=${encodeURIComponent(webhookToken)}`, { data: { grocycode: code, chore: name } });
  const jobsNow = async () => JSON.stringify(await (await page.request.get("/api/v1/jobs", { headers: KEY() })).json());

  test("rules: a skip rule stops a webhook from printing", async () => {
    await page.setViewportSize({ width: 1280, height: 900 });
    // A rule built in the editor: Grocy chores are not printed.
    await page.goto("/settings/rules");
    const grocy = page.getByRole("group", { name: "Grocy", exact: true });
    await grocy.getByRole("link", { name: "Add rule" }).click();
    await page.getByRole("textbox", { name: "Name (optional)" }).fill("e2e skip chores");
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    await condition.locator("label", { has: page.getByRole("radio", { name: "Chore", exact: true }) }).click();
    await page.locator("label", { has: page.getByRole("radio", { name: "Do not print", exact: true }) }).click();
    await expect(page.getByRole("status", { name: "This rule says" })).toContainText("Do not print");
    await page.getByRole("button", { name: "Save rule" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Print rules" })).toBeVisible();
    await expect(grocy.getByText("e2e skip chores")).toBeVisible();

    const jobsBefore = await jobsNow();
    // The webhook answers, stores nothing and prints nothing.
    const skipped = await sendGrocyLabel("Water the plants", "grcy:c:3");
    expect(skipped.status()).toBe(202);
    expect(JSON.stringify(await skipped.json())).toContain("skipped");
    expect(((await (await page.request.get("/api/v1/inbox", { headers: KEY() })).json()) as { items: unknown[] }).items).toHaveLength(0);
    expect(await jobsNow()).toBe(jobsBefore);
    // The call is on the log as "Skipped"; with the rule gone, the same label waits in the inbox again.
    await page.goto("/settings/webhook-log");
    await expect(page.getByRole("list", { name: "Recorded calls" }).getByRole("listitem").first()).toContainText("Skipped");
    const rule = (await grocyRules(page)).rules.find((r) => r.name === "e2e skip chores")!;
    const gone = await page.request.delete(`/api/v1/print-rules/grocy/rules/${rule.id}?version=${(await grocyRules(page)).version}`, { headers: KEY() });
    expect(gone.ok(), await gone.text()).toBe(true);
    const parked = await sendGrocyLabel("Water the plants", "grcy:c:4");
    expect(parked.status()).toBe(202);
    expect(((await (await page.request.get("/api/v1/inbox", { headers: KEY() })).json()) as { items: unknown[] }).items).toHaveLength(1);
    await clearInbox(page.request);
  });

  test("rules: editor and tester stay usable on a short viewport", async () => {
    await page.setViewportSize({ width: 390, height: HEIGHT });
    // The editor: the name field takes the keyboard, the Save bar stays above it, and a list opens inside the view.
    await page.goto("/settings/rules/grocy/new");
    const name = page.getByRole("textbox", { name: "Name (optional)" });
    await name.focus();
    await page.keyboard.type("e2e keyboard");
    await expectInView(name, "the focused name field");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button");
    await page.getByRole("button", { name: "Add condition" }).click();
    const condition = page.getByRole("group", { name: "Condition 1" });
    await condition.scrollIntoViewIfNeeded();
    await condition.getByRole("button", { name: /Operator$/ }).click();
    await expectInView(page.getByRole("option").first(), "the first operator option");
    await page.keyboard.press("Escape");
    await expectInView(page.getByRole("button", { name: "Save rule" }), "the Save rule button with a list closed");
    const side = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
    expect(side, "the editor does not scroll sideways").toBe(true);

    // The tester: a pasted payload, the Run test button above the keyboard, and the result.
    await page.goto("/settings/rules/test");
    await page.locator("label", { has: page.getByRole("radio", { name: "Paste payload", exact: true }) }).click();
    const payload = page.getByRole("textbox", { name: "Payload" });
    await payload.focus();
    await page.keyboard.type('{"label_type": "chore", "name": "Water the plants"}');
    await expectInView(page.getByRole("button", { name: "Run test" }), "the Run test button");
    await page.getByRole("button", { name: "Run test" }).click();
    const result = page.getByRole("region", { name: "Result" });
    await expect(result).toBeVisible();
    await expect(result.getByText("Nothing was printed or stored")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the tester does not scroll sideways").toBe(true);
  });

  // jsdom has no layout, so the unit tests can only look at class names. In German, the longest words of the editor, the
  // tester and the inbox line must not push the page past a 390 px phone: measured here, in the browser.
  test("rules: German texts do not scroll the editor, the tester or an inbox line sideways at 390 px", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => localStorage.setItem("lph.lang", "de"));
    try {
      await seedInbox(page.request, [{ app: "grocy", ref: "7", title: "Mehl", primaryId: "7" }]);
      // A known German control per page: without it the test would pass in English too (if `lph.lang` were not honoured).
      const german: Array<[string, () => Locator]> = [
        ["/settings/rules/grocy/new", () => page.getByRole("button", { name: "Regel speichern" })],
        ["/settings/rules/test", () => page.getByRole("button", { name: "Test ausführen" })],
        ["/inbox", () => page.getByRole("checkbox", { name: "Alle Zeilen auswählen" })],
      ];
      for (const [path, marker] of german) {
        await page.goto(path);
        await expect(page.getByRole("main")).toBeVisible();
        await expect(marker(), `${path} is shown in German`).toBeVisible();
        const width = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, inner: window.innerWidth }));
        expect(width.scroll, `${path} in German fits ${width.inner} px`).toBeLessThanOrEqual(width.inner);
      }
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
      await clearInbox(page.request);
    }
  });

  test("rules: the webhook log and a call stay usable on a short viewport", async () => {
    await page.setViewportSize({ width: 390, height: HEIGHT });
    expect((await sendGrocyLabel("Feed the cat", "grcy:c:5")).status()).toBe(202);
    await page.goto("/settings/webhook-log");
    const calls = page.getByRole("list", { name: "Recorded calls" });
    const first = calls.getByRole("listitem").first();
    await expect(first).toBeVisible();
    // The filters and the heading fill the first screen; the list is reached by scrolling, and then it is fully in the view.
    await first.scrollIntoViewIfNeeded();
    await expectInView(first, "the newest call");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the log does not scroll sideways").toBe(true);
    // The filter select opens its list inside the view.
    await page.getByRole("button", { name: /Outcome$/ }).click();
    await expectInView(page.getByRole("option").first(), "the first outcome option");
    await page.keyboard.press("Escape");
    // A call opens on its own page, with the way back in view.
    await first.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/settings\/webhook-log\/[0-9a-f-]{36}/);
    await expect(page.getByRole("heading", { level: 2, name: /^Call / })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the call does not scroll sideways").toBe(true);
    await clearInbox(page.request);
  });

  // Artifacts, not a gate: the rule list, the editor and the tester in light and dark, desktop and phone.
  test("rules: screenshots (artifact)", async () => {
    test.skip(!SHOTS, "screenshots are an artifact, taken only with E2E_SHOTS_DIR");
    mkdirSync(SHOTS!, { recursive: true });
    test.setTimeout(120_000);
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      for (const [width, height] of [
        [1280, 900],
        [390, 844],
      ] as const) {
        await page.setViewportSize({ width, height });
        const shot = async (view: string, path: string, ready: Locator) => {
          await page.goto(path);
          await expect(ready).toBeVisible();
          await page.screenshot({ path: resolve(SHOTS!, `task-29-${view}-${width}-${scheme}.png`), fullPage: true });
          expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        };
        await shot("rule-list", "/settings/rules", page.getByRole("heading", { level: 2, name: "Print rules" }));
        await shot("rule-editor", "/settings/rules/grocy/new", page.getByRole("heading", { level: 2, name: "New rule" }));
        await shot("rule-tester", "/settings/rules/test", page.getByRole("heading", { level: 2, name: "Test rules" }));
      }
    }
    await page.emulateMedia({ colorScheme: "light" });
    await page.setViewportSize({ width: 1280, height: 900 });
  });
});
