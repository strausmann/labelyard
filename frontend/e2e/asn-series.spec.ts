// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Locator, Page, Request } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, signInWith, test } from "./fixtures";

// Settings › Integrations › Paperless against the e2e hub: the connection `default` (its name is a setting), the seeded
// `second`, their series (Mine 1 to 9999 with 215 printed numbers, Shared, Invoices) and a third fake Paperless that no
// connection uses until a test adds one through the page. The tokens are invented in `backend/tests/e2e_app.py`; this file
// asks the hub for the third one and holds no token of its own.

const PAGE = "/settings/integrations/paperless/connection";

const main = (page: Page) => page.getByRole("main");
const panel = (page: Page, name: string) => main(page).getByRole("region", { name, exact: true });
const editor = (page: Page, name: string) => main(page).getByRole("region", { name, exact: true });
const saveButton = (page: Page) => main(page).getByRole("button", { name: "Save", exact: true });
const thirdPaperless = async (page: Page) => (await (await page.request.post(`${MAIN.url}/__e2e/paperless-third`)).json()) as { url: string; token: string };

async function open(page: Page, size = { width: 1280, height: 900 }) {
  await page.setViewportSize(size);
  await page.goto(PAGE);
  await expect(main(page).getByRole("region", { name: "Business Paperless", exact: true })).toBeVisible();
}

/** A box is inside the visible part of the page: not above it, not below the limit. */
async function expectInSight(page: Page, what: Locator, name: string, bottomLimit?: number) {
  const box = await what.boundingBox();
  expect(box, `${name} has a box`).not.toBeNull();
  const height = page.viewportSize()!.height;
  expect(box!.y, `${name} starts inside the view`).toBeGreaterThanOrEqual(0);
  expect(box!.y + box!.height, `${name} ends above the bottom`).toBeLessThanOrEqual(bottomLimit ?? height + 1);
}

test.describe("Paperless connections and series", () => {
  test("the page lists both connections with their series and the hub's own Looks like", async ({ signedInPage: page }) => {
    await open(page);
    const business = panel(page, "Business Paperless");
    await expect(business.getByText("BIZ", { exact: true })).toBeVisible();
    await expect(business.getByText(/token \(sealed\), the hub only reads/)).toBeVisible();
    await expect(business.getByRole("table", { name: "Series of Business Paperless" }).getByText("BIZ000107")).toBeVisible();
    // The default connection: its name is the setting (`Paperless` until someone changes it), its series are the hub's.
    // The 107th number of Shared is 20106 (its range starts at 20000), and the text comes from the hub.
    const family = panel(page, "Paperless");
    await expect(family.getByRole("table").getByText("ASN00107", { exact: true })).toBeVisible();
    await expect(family.getByRole("table").getByText("ASN-GEM-20106", { exact: true })).toBeVisible();
    await expect(family.getByText("1–9,999")).toBeVisible();
    await expect(family.getByText("20,000–29,999")).toBeVisible();
  });

  test("the series table keeps a gap between the Looks like text and the Edit button at 1280", async ({ signedInPage: page }) => {
    await open(page);
    const row = panel(page, "Paperless").getByRole("table").getByRole("row").filter({ hasText: "ASN-GEM-20106" });
    const text = row.getByText("ASN-GEM-20106", { exact: true });
    const edit = row.getByRole("button", { name: /^Edit/ });
    const [textBox, editBox] = [await text.boundingBox(), await edit.boundingBox()];
    expect(textBox && editBox && editBox.x - (textBox.x + textBox.width)).toBeGreaterThanOrEqual(12);
    const template = await row.evaluate((r) => `${getComputedStyle(r).gridTemplateColumns} in ${r.getBoundingClientRect().width}`);
    // No column runs into the next one: every cell of the row ends before the next begins, and the marker stays on one line.
    const cells = await row.getByRole("cell").evaluateAll((all) => all.map((c) => { const b = c.getBoundingClientRect(); return { left: b.left, right: b.right, overflow: c.scrollWidth > c.clientWidth + 1 }; }));
    for (let i = 1; i < cells.length; i++) expect(cells[i]!.left, `cell ${i} starts after cell ${i - 1}`).toBeGreaterThanOrEqual(cells[i - 1]!.right - 1);
    expect(cells.filter((c) => c.overflow), `no cell holds more than it shows (${template})`).toEqual([]);
    expect(await row.getByRole("cell").nth(1).evaluate((c) => c.getBoundingClientRect().height), "the marker is one line").toBeLessThan(60);
    // The label text is one line: `getClientRects` of an inline element has one rectangle per line box (an overflow that wraps anywhere is green otherwise).
    expect(await text.evaluate((e) => e.getClientRects().length), "the label text is one line").toBe(1);
    const shots = process.env.E2E_SHOTS_DIR;
    if (shots) await panel(page, "Paperless").screenshot({ path: `${shots}/series-table-1280-light.png` });
  });

  test("the longest label text (a marker of 8 letters, 10 digits) stays on one line at 1280 and has room to its right", async ({ signedInPage: page }) => {
    await open(page);
    const business = panel(page, "Paperless");
    await business.getByRole("button", { name: /^Add series/ }).click();
    const form = editor(page, "Add series to Paperless");
    await form.getByRole("textbox", { name: "Name" }).fill("Widest");
    await form.getByRole("textbox", { name: "Marker" }).fill("abcdefgh");
    // Mine holds 1 to 9,999 and Shared 20,000 to 29,999: the new series stays above them.
    await form.getByRole("textbox", { name: "Numbers from" }).fill("30000");
    await form.getByRole("textbox", { name: "Numbers to" }).fill("39999");
    await form.getByRole("textbox", { name: "Digits" }).fill("10");
    await saveButton(page).click();
    const row = business.getByRole("table").getByRole("row").filter({ hasText: "Widest" });
    const text = row.locator("code").last();
    await expect(text).toHaveText(/^ASN-ABCDEFGH-\d{10}$/);
    expect(await text.evaluate((e) => e.getClientRects().length), "the longest label text is one line").toBe(1);
    const [textBox, editBox] = [await text.boundingBox(), await row.getByRole("button", { name: /^Edit/ }).boundingBox()];
    const template = await row.evaluate((r) => `${getComputedStyle(r).gridTemplateColumns} in ${r.getBoundingClientRect().width}`);
    expect(textBox && editBox && editBox.x - (textBox.x + textBox.width), `there is room between the text and Edit (${template})`).toBeGreaterThanOrEqual(8);
    const overflow = await row.getByRole("cell").evaluateAll((all) => all.map((c, i) => (c.scrollWidth > c.clientWidth + 1 ? `${i}: ${c.scrollWidth} in ${c.clientWidth}` : null)).filter((x) => x !== null));
    expect(overflow, `no cell holds more than it shows (${template}, room ${editBox!.x - (textBox!.x + textBox!.width)})`).toEqual([]);
    const shots = process.env.E2E_SHOTS_DIR;
    if (shots) await business.screenshot({ path: `${shots}/series-table-widest-1280-light.png` });
    // German words on the buttons are wider than the English ones: the text must not run under them there either.
    try {
      await page.evaluate(() => localStorage.setItem("lph.lang", "de"));
      await open(page);
      const german = business.getByRole("table").getByRole("row").filter({ hasText: "Widest" });
      const germanText = german.locator("code").last();
      const [code, button] = [await germanText.boundingBox(), await german.getByRole("button", { name: /bearbeiten|^Widest/i }).first().boundingBox()];
      expect(code && button && button.x - (code.x + code.width), "German: there is room between the text and the button").toBeGreaterThanOrEqual(8);
      expect(await germanText.evaluate((e) => e.getClientRects().length), "German: the longest label text is one line").toBe(1);
      // Only the row that needs the room stacks its actions: an ordinary row keeps both on one line.
      const actions = business.getByRole("table").getByRole("row").filter({ hasText: "Shared" }).getByRole("button");
      const [edit, remove] = [await actions.first().boundingBox(), await actions.last().boundingBox()];
      expect(edit && remove && Math.abs(edit.y + edit.height / 2 - (remove.y + remove.height / 2)), "German: an ordinary row has its actions side by side").toBeLessThanOrEqual(2);
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
    await open(page);
    await business.getByRole("button", { name: "Delete Widest" }).click();
    await page.getByRole("alertdialog", { name: "Delete the series “Widest”?" }).getByRole("button", { name: "Delete series" }).click();
    await expect(row).toHaveCount(0);
  });

  test("a third connection is added through the page, tested, given a series and removed again, and its token is never shown again", async ({ signedInPage: page }) => {
    const third = await thirdPaperless(page);
    const writes: string[] = [];
    const watch = (request: Request) => {
      if (request.method() !== "GET" && request.postData()) writes.push(`${request.method()} ${new URL(request.url()).pathname} ${request.postData()}`);
    };
    page.on("request", watch);
    await open(page);

    await main(page).getByRole("button", { name: "Add Paperless connection" }).click();
    const form = editor(page, "Add Paperless connection");
    await expect(form).toBeVisible();
    await expect(form.getByText(/Every connection must be a different Paperless/)).toBeVisible();
    await form.getByRole("textbox", { name: "Name" }).fill("Third Paperless");
    await form.getByRole("textbox", { name: "Address the hub uses" }).fill(third.url);
    const token = form.getByLabel("Token");
    await expect(token).toHaveAttribute("type", "password");
    await token.fill(third.token);
    await saveButton(page).click();

    const added = panel(page, "Third Paperless");
    await expect(added).toBeVisible();
    // A new connection has no series yet; the badge is calm (checking) or already answered, never an alert.
    await expect(added.getByText("Add a series first")).toBeVisible();
    await expect(added.getByText(/^(Checking|Connected)$/)).toBeVisible();

    // The token is empty in the form that edits the connection, says that one is saved, and is in no page text.
    await added.getByRole("button", { name: /^Edit connection/ }).click();
    const edit = editor(page, "Edit connection “Third Paperless”");
    await expect(edit).toBeVisible();
    const again = edit.getByLabel("Token");
    await expect(again).toHaveValue("");
    await expect(again).toHaveAttribute("placeholder", "Saved — enter a new value to replace");
    await main(page).getByRole("button", { name: "Test connection" }).click();
    await expect(main(page).getByRole("status", { name: "Test result" }).getByText("Connected")).toBeVisible();
    await edit.getByRole("button", { name: "Cancel" }).click();

    // The first series of the connection: the hub builds the text of its labels.
    await added.getByRole("button", { name: /^Add series/ }).click();
    const series = editor(page, "Add series to Third Paperless");
    await series.getByRole("textbox", { name: "Name" }).fill("Travel");
    await series.getByRole("textbox", { name: "Marker" }).fill("trv");
    await series.getByRole("textbox", { name: "Numbers from" }).fill("1");
    await series.getByRole("textbox", { name: "Numbers to" }).fill("99");
    await saveButton(page).click();
    await expect(added.getByRole("table", { name: "Series of Third Paperless" }).getByText("ASN-TRV-00099", { exact: true })).toBeVisible();

    // A series, then the connection, asks first and names what goes.
    await added.getByRole("button", { name: "Delete Travel" }).click();
    const ask = page.getByRole("alertdialog", { name: "Delete the series “Travel”?" });
    await expect(ask).toContainText("1–99");
    await ask.getByRole("button", { name: "Delete series" }).click();
    await expect(added.getByText("Add a series first")).toBeVisible();
    await added.getByRole("button", { name: /^Edit connection/ }).click();
    await main(page).getByRole("button", { name: "Delete connection" }).click();
    const gone = page.getByRole("alertdialog", { name: "Delete the connection “Third Paperless”?" });
    await expect(gone).toContainText("its sealed token");
    await gone.getByRole("button", { name: "Delete connection" }).click();
    await expect(added).toHaveCount(0);

    // The token went out once: in the request that created the connection, in no other request and in no text of the page.
    page.off("request", watch);
    expect(writes.filter((w) => w.includes(third.token))).toHaveLength(1);
    expect(writes.find((w) => w.includes(third.token))).toMatch(/^POST \/api\/v1\/asn\/connections /);
    expect(await page.content()).not.toContain(third.token);
  });

  test("changing the address demands the token again, and a rename does not", async ({ signedInPage: page }) => {
    await open(page);
    await panel(page, "Business Paperless").getByRole("button", { name: /^Edit connection/ }).click();
    const form = editor(page, "Edit connection “Business Paperless”");
    const address = form.getByRole("textbox", { name: "Address the hub uses" });
    await expect(address).toHaveValue(/^http:\/\/127\.0\.0\.1:\d+$/);
    const saved = await address.inputValue();
    await address.fill(`${saved}/moved`);
    await expect(form.getByText("This token is saved for the old address. Enter it again to use the new address.")).toBeVisible();
    await expect(saveButton(page)).toBeDisabled();
    await expect(main(page).getByRole("button", { name: "Test connection" })).toBeDisabled();
    await address.fill(saved);
    await expect(saveButton(page)).toBeDisabled();
    await expect(form.getByText(/saved for the old address/)).toHaveCount(0);
    await form.getByRole("button", { name: "Cancel" }).click();
  });

  test("the hub's refusals land on their fields: overlap, a digit in the marker, a range that leaves numbers outside", async ({ signedInPage: page }) => {
    await open(page);
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Edit Shared" }).click();
    const form = editor(page, "Edit series “Shared”");
    await expect(form).toBeVisible();
    // A digit is named while it is typed, and Save waits.
    const marker = form.getByRole("textbox", { name: "Marker" });
    await marker.fill("G3M");
    await expect(form.getByText("Letters only: remove the digit.")).toBeVisible();
    await expect(marker).toHaveAttribute("aria-invalid", "true");
    await expect(saveButton(page)).toBeDisabled();
    await marker.fill("GEM");
    await expect(saveButton(page)).toBeDisabled(); // nothing differs from what is saved
    // A range that runs into Mine: the hub says so, with the other series and its range.
    await form.getByRole("textbox", { name: "Numbers from" }).fill("5000");
    await form.getByRole("textbox", { name: "Numbers to" }).fill("25000");
    await saveButton(page).click();
    await expect(form.getByText(/This range overlaps the series “Mine” \(1–9,999\) on the same connection\./)).toBeVisible();
    await expect(form.getByRole("textbox", { name: "Numbers to" })).toHaveAttribute("aria-invalid", "true");
    await expect(form.getByRole("textbox", { name: "Numbers from" })).toHaveAttribute("aria-invalid", "true");
    await expect(main(page).getByRole("alert").filter({ hasText: "Not saved." })).toBeVisible();
    await form.getByRole("button", { name: "Cancel" }).click();
    await expect(form).toHaveCount(0);

    // Mine has 215 printed numbers up to 460: a range that ends at 400 would leave them outside.
    await family.getByRole("button", { name: "Edit Mine" }).click();
    const mine = editor(page, "Edit series “Mine”");
    await mine.getByRole("textbox", { name: "Numbers to" }).fill("400");
    await saveButton(page).click();
    await expect(mine.getByText(/would leave numbers of this series outside it/)).toBeVisible();
    await expect(mine.getByText(/Release the ones you can on the numbers page first/)).toBeVisible();
    await expect(mine.getByRole("link", { name: "Open the ASN numbers" })).toHaveAttribute("href", "/asn");
    await mine.getByRole("button", { name: "Cancel" }).click();
  });

  test("a series with numbers in use cannot be deleted: the refusal names the reason and the way on", async ({ signedInPage: page }) => {
    await open(page);
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Delete Mine" }).click();
    const ask = page.getByRole("alertdialog", { name: "Delete the series “Mine”?" });
    await expect(ask).toContainText("1–9,999");
    await ask.getByRole("button", { name: "Delete series" }).click();
    const refused = page.getByRole("alertdialog", { name: "The series “Mine” cannot be deleted" });
    await expect(refused).toContainText("still holds numbers");
    await expect(refused).toContainText("can be left unused");
    await expect(refused.getByRole("link", { name: "Open the ASN numbers" })).toBeVisible();
    await refused.getByRole("button", { name: "Close" }).click();
    await expect(family.getByRole("table").getByText("Mine", { exact: true })).toBeVisible();
    // A connection with series says so before anything is sent.
    await panel(page, "Business Paperless").getByRole("button", { name: /^Edit connection/ }).click();
    await main(page).getByRole("button", { name: "Delete connection" }).click();
    await expect(page.getByRole("alertdialog", { name: "The connection “Business Paperless” cannot be deleted yet" })).toContainText("It still has 1 series.");
    await page.getByRole("button", { name: "Close" }).click();
    await main(page).getByRole("button", { name: "Cancel" }).click();
  });

  test("after a refusal the focus is in the field that carries the message, in the browser too", async ({ signedInPage: page }) => {
    await open(page);
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Edit Shared" }).click();
    const form = editor(page, "Edit series “Shared”");
    // A range that runs into Mine (1 to 9,999): the hub refuses, and the words stand under the end of the range.
    await form.getByRole("textbox", { name: "Numbers from" }).fill("5000");
    await saveButton(page).click();
    const to = form.getByRole("textbox", { name: "Numbers to" });
    await expect(form.getByText(/overlaps the series/)).toBeVisible();
    await expect(to).toBeFocused();
    await form.getByRole("button", { name: "Cancel" }).click();
  });

  test("leaving with an unsaved series edit asks first, in the browser too", async ({ signedInPage: page }) => {
    await open(page);
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Edit Shared" }).click();
    await editor(page, "Edit series “Shared”").getByRole("textbox", { name: "Name" }).fill("Shared with family");
    await expect(main(page).getByText("Unsaved")).toBeVisible();
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Jobs" }).click();
    const ask = page.getByRole("alertdialog", { name: "Leave without saving?" });
    await expect(ask).toBeVisible();
    await ask.getByRole("button", { name: "Keep editing" }).click();
    await expect(page).toHaveURL(new RegExp(`${PAGE}$`));
    await expect(editor(page, "Edit series “Shared”").getByRole("textbox", { name: "Name" })).toHaveValue("Shared with family");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Jobs" }).click();
    await page.getByRole("alertdialog", { name: "Leave without saving?" }).getByRole("button", { name: "Discard changes" }).click();
    await expect(page).toHaveURL(/\/jobs$/);
  });

  test("the session ends in the middle of an edit: the sign-in comes, and what was typed is gone like on every other settings page", async ({ signedInPage: page }) => {
    await open(page);
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Edit Shared" }).click();
    await editor(page, "Edit series “Shared”").getByRole("textbox", { name: "Name" }).fill("Shared with family");
    // The cookie of the session goes: the next request is a 401, and the shell asks for the key again.
    await page.context().clearCookies();
    await saveButton(page).click();
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    await signInWith(page, mainKey());
    await expect(page).toHaveURL(new RegExp(`${PAGE}$`));
    // Nothing was saved, and nothing of the typed entry is kept (the app keeps no draft elsewhere either): the saved name is what shows.
    await expect(main(page).getByRole("region", { name: "Business Paperless", exact: true })).toBeVisible();
    await expect(main(page).getByRole("table").first().getByText("Shared", { exact: true })).toBeVisible();
    await expect(main(page).getByText("Shared with family")).toHaveCount(0);
  });

  test("on a phone the bar of the page reaches down to the tab bar: no strip of the page shows between them", async ({ signedInPage: page }) => {
    for (const editorOpen of [false, true]) {
      await open(page, { width: 390, height: 844 });
      if (editorOpen) await main(page).getByRole("button", { name: "Edit Shared" }).click();
      const bar = (await saveButton(page).locator("xpath=..").boundingBox())!;
      const tabs = (await page.getByRole("navigation", { name: "Tabs" }).boundingBox())!;
      expect(bar.y + bar.height, "the bar ends above the tab bar").toBeLessThanOrEqual(tabs.y + 0.5);
      // From the lower edge of the bar to the top of the tab bar, at its two ends, the topmost thing is the bar itself.
      const shining = await saveButton(page).evaluate((button) => {
        const barEl = button.parentElement!;
        const box = barEl.getBoundingClientRect();
        const tabTop = document.querySelector("[data-tabbar]")!.getBoundingClientRect().top;
        for (let y = Math.ceil(box.bottom) + 1; y < tabTop - 1; y += 2) {
          for (const x of [box.left + 6, box.right - 6]) {
            const hit = document.elementFromPoint(x, y);
            if (!hit || !barEl.contains(hit)) return `${hit?.tagName ?? "nothing"} at ${Math.round(x)},${y}: "${(hit?.textContent ?? "").slice(0, 40)}"`;
          }
        }
        return null;
      });
      expect(shining, `the page does not shine through between the bar and the tab bar (editor open: ${editorOpen})`).toBeNull();
    }
  });

  test("the note of a lost answer is brought wholly above the bar on a phone", async ({ signedInPage: page }) => {
    await page.route(/\/api\/v1\/asn\/connections\/[^/]+\/series\/[^/]+$/, (route) => (route.request().method() === "PATCH" ? route.abort("connectionreset") : route.fallback()));
    // In German "Not saved" no longer fits beside the two buttons, and the bar is two lines high.
    await open(page, { width: 390, height: 844 });
    try {
      await page.evaluate(() => localStorage.setItem("lph.lang", "de"));
      await open(page, { width: 390, height: 844 });
      await main(page).getByRole("button", { name: "Shared bearbeiten" }).click();
      await main(page).getByRole("region", { name: "Serie „Shared“ bearbeiten" }).getByRole("textbox", { name: "Name" }).fill("Shared with family");
      const save = main(page).getByRole("button", { name: "Speichern", exact: true });
      await save.click();
      const note = main(page).getByRole("alert").first();
      await expect(note).toBeVisible();
      await expect
        .poll(async () => {
          const [box, bar] = [await note.boundingBox(), await save.locator("xpath=..").boundingBox()];
          return box && bar ? Math.round(box.y + box.height - bar.y) : null;
        })
        .toBeLessThanOrEqual(0);
    } finally {
      await page.evaluate(() => localStorage.setItem("lph.lang", "en"));
    }
  });

  test("the series editor fields stay visible on 390x500 with the keyboard open", async ({ signedInPage: page }) => {
    await open(page, { width: 390, height: 500 });
    const family = main(page).getByRole("region").filter({ has: page.getByRole("button", { name: "Edit Shared" }) });
    await family.getByRole("button", { name: "Edit Shared" }).click();
    const form = editor(page, "Edit series “Shared”");
    const marker = form.getByRole("textbox", { name: "Marker" });
    await marker.focus();
    await marker.fill("G3M");
    const problem = form.getByText("Letters only: remove the digit.");
    await expect(problem).toBeVisible();
    // The top bar above and the tab bar below take their share; the field, its error and Save are in what is left.
    const tabBar = (await page.getByRole("navigation", { name: "Tabs" }).boundingBox())!;
    await expectInSight(page, marker, "the marker field", tabBar.y);
    await expectInSight(page, problem, "its error", tabBar.y);
    const save = saveButton(page);
    await expectInSight(page, save, "Save", tabBar.y);
    // The bar does not stand on the field or on its error.
    const bar = (await save.locator("xpath=..").boundingBox())!;
    const field = (await marker.boundingBox())!;
    const line = (await problem.boundingBox())!;
    expect(field.y + field.height, "the field ends above the bar").toBeLessThanOrEqual(bar.y + 0.5);
    expect(line.y + line.height, "its error ends above the bar").toBeLessThanOrEqual(bar.y + 0.5);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await form.getByRole("button", { name: "Cancel" }).click();
  });
});
