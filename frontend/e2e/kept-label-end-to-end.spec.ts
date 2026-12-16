// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { MAIN } from "./env";
import { expect, mainKey, test } from "./fixtures";
import { bodyOf, postDelivery } from "./helpers/keptSender";
import { clearInbox } from "./inbox-seed";

// 1.9.0 P5a (#489): a delivery signed by the Node sender (not by the hub's control route) reaches the real hub, and hostile
// text in the name shows in the cart and in the call log as plain text: no element is made from it, no script runs.

const BASE = "/api/v1/integrations/kept/label-webhook";
const HOOK = `${MAIN.url}/api/v1/webhook/kept/label`;
const keyHeader = () => ({ "X-Label-Hub-Key": mainKey() });
// Invented. 64 characters, so it is a valid secret and its value is known to the test (the hub never returns it).
const SECRET = "d".repeat(64);
const NAME_MAX = 512;

/** Markup and a script call, repeated up to the longest name the schema accepts (512 characters). */
const hostileName = (() => {
  const unit = `<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>{{7*7}}\u202e\u0007 `;
  return unit.repeat(10).slice(0, NAME_MAX);
})();

test.describe("Kept label webhook, signed by the Node sender (#489)", () => {
  test.afterEach(async ({ request }) => {
    const removed = await request.delete(`${MAIN.url}${BASE}/secret`, { headers: keyHeader() });
    expect(removed.ok(), await removed.text()).toBe(true);
    await clearInbox(request);
  });

  test("a hostile name shows as text in the cart and in the call log", async ({ signedInPage: page, request }, testInfo) => {
    const set = await request.put(`${MAIN.url}${BASE}/secret`, { headers: keyHeader(), data: { secret: SECRET } });
    expect(set.ok(), await set.text()).toBe(true);
    const on = await request.put(`${MAIN.url}${BASE}`, { headers: keyHeader(), data: { enabled: true } });
    expect(on.ok(), await on.text()).toBe(true);
    await clearInbox(request);

    const payload = { event: "label.print", kind: "place", short_code: "P2D2QX", name: hostileName, path: ["Home", "Shelf"], copies: 1, test: false };
    const sent = await postDelivery(HOOK, bodyOf(payload), SECRET, { delivery: `pw-hostile-${testInfo.retry}-${Date.now()}` });
    expect(sent.status, await sent.text()).toBe(202);

    const dialogs: string[] = [];
    page.on("dialog", (d) => {
      dialogs.push(d.message());
      void d.dismiss();
    });
    const inert = async () => {
      // Nothing was made from the name: no image element with that source, no script element in the page body, no call, no dialog.
      await expect(page.locator("img[src='x']")).toHaveCount(0);
      expect(await page.evaluate(() => document.body.querySelectorAll("script").length)).toBe(0);
      expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
      expect(dialogs).toEqual([]);
    };

    // The cart shows the name cut short, and the markup in it as plain text that can be found by its characters.
    await page.goto("/inbox");
    const shown = page.getByRole("link", { name: /^<img src=x onerror=/ });
    await expect(shown).toBeVisible();
    expect((await shown.innerText()).length).toBeLessThan(100);
    await inert();

    // The call log shows the payload as the sender wrote it: the markup as text, the bidi and control characters as \uXXXX text.
    const listed = await request.get(`${MAIN.url}/api/v1/admin/webhook-calls?integration=kept&outcome=parked`, { headers: keyHeader() });
    expect(listed.ok(), await listed.text()).toBe(true);
    const call = ((await listed.json()) as { id: string }[])[0];
    expect(call).toBeDefined();
    await page.goto(`/settings/webhook-log/${call!.id}`);
    const box = page.getByLabel("Payload");
    await expect(box).toBeVisible();
    const text = (await box.textContent()) ?? "";
    expect(text).toContain('<img src=x onerror=\\"window.__pwned=1\\">');
    expect(text).toContain("\\u202e\\u0007");
    // No raw control or bidi-override character is left in the rendered text.
    const raw = [...text].filter((ch) => {
      const c = ch.codePointAt(0)!;
      return c <= 0x08 || (c >= 0x0b && c <= 0x1f) || (c >= 0x7f && c <= 0x9f) || (c >= 0x202a && c <= 0x202e);
    });
    expect(raw).toEqual([]);
    await inert();
  });
});
