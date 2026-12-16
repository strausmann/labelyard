// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { APIRequestContext } from "@playwright/test";
import { MAIN } from "./env";
import { expect, mainKey, needsSwapSettling, setPagePrinter, test, waitForFreshProbe } from "./fixtures";

/*
 * The `sharedPrinters` fixture puts the seeded printers back after every test, so a spec that leaves one paused,
 * disabled or swapped (a timeout between the change and its undo) cannot break the specs after it. Test one leaves
 * all three behind on purpose, test two is the next test and finds them undone. Without the fixture test two fails.
 */

const KEY = () => ({ "X-Label-Hub-Key": mainKey() });
type Row = { id: string; slug: string; name: string; enabled: boolean; hardware_id: string | null; observed_id: string | null; observed_kind: string | null };

/** The admin list: it also holds the disabled printers, but carries no pause state. */
const named = async (request: APIRequestContext, name: string): Promise<Row> => {
  const response = await request.get(`${MAIN.url}/api/v1/admin/printers?include_disabled=true`, { headers: KEY() });
  expect(response.ok(), await response.text()).toBe(true);
  return ((await response.json()) as Row[]).find((p) => p.name === name)!;
};
/** The public list carries the pause state, but a disabled printer is not on it. */
const isPaused = async (request: APIRequestContext, id: string): Promise<boolean> => {
  const response = await request.get(`${MAIN.url}/api/v1/printers`, { headers: KEY() });
  return ((await response.json()) as { id: string; paused: boolean }[]).some((p) => p.id === id && p.paused);
};

test.describe.serial("shared printers are restored between tests", () => {
  test("leaves a printer paused and disabled and a device swap pending", async ({ signedInPage: page }) => {
    const request = page.request;
    const bench = await named(request, "Bench PT-P750W");
    expect((await request.post(`${MAIN.url}/api/v1/printers/${bench.id}/pause`, { headers: KEY() })).status()).toBe(204);
    expect(await isPaused(request, bench.id)).toBe(true);
    expect((await request.post(`${MAIN.url}/api/v1/admin/printers/${bench.slug}/disable`, { headers: KEY() })).status()).toBe(200);
    expect((await named(request, "Bench PT-P750W")).enabled).toBe(false);

    // The hub learns one identity for the page printer, then another one answers at the same address.
    const first = crypto.randomUUID();
    const second = crypto.randomUUID();
    await setPagePrinter(page, { printer_uuid: `urn:uuid:${first}` });
    await expect
      .poll(
        async () => {
          const p = await named(request, "Office page printer");
          if (p.observed_id?.includes(first)) {
            await request.post(`${MAIN.url}/api/v1/admin/printers/${p.id}/identity/resolve`, {
              headers: KEY(),
              data: { resolution: "same_device", expected_observed_id: p.observed_id, expected_observed_kind: p.observed_kind },
            });
          }
          return p.hardware_id?.includes(first) ?? false;
        },
        { message: "the hub stores the first device", timeout: 30_000, intervals: [500, 1000] },
      )
      .toBe(true);
    await setPagePrinter(page, { printer_uuid: `urn:uuid:${second}` });
    await expect.poll(async () => (await named(request, "Office page printer")).observed_id?.includes(second) ?? false, { timeout: 30_000 }).toBe(true);
  });

  test("the next test finds them undone", async ({ signedInPage: page }) => {
    const bench = await named(page.request, "Bench PT-P750W");
    expect(bench.enabled).toBe(true);
    expect(await isPaused(page.request, bench.id)).toBe(false);
    expect((await named(page.request, "Office page printer")).observed_id).toBeNull();
    // The restore did not just clear the flag: the fake and the hub agree, so no new swap shows up on the next probe.
    await waitForFreshProbe(page);
    expect((await named(page.request, "Office page printer")).observed_id).toBeNull();
  });
});

// A swap the hub has not noticed yet: the fake already answers with another identity, the next probe is up to a second away.
test.describe.serial("a swap that is not noticed yet is settled too", () => {
  test("leaves the fake with another identity and does not wait for the probe", async ({ signedInPage: page }) => {
    const first = crypto.randomUUID();
    await setPagePrinter(page, { printer_uuid: `urn:uuid:${first}` });
    await expect
      .poll(
        async () => {
          const p = await named(page.request, "Office page printer");
          if (p.observed_id?.includes(first)) {
            await page.request.post(`${MAIN.url}/api/v1/admin/printers/${p.id}/identity/resolve`, {
              headers: KEY(),
              data: { resolution: "same_device", expected_observed_id: p.observed_id, expected_observed_kind: p.observed_kind },
            });
          }
          return p.hardware_id?.includes(first) ?? false;
        },
        { timeout: 30_000, intervals: [500, 1000] },
      )
      .toBe(true);
    await setPagePrinter(page, { printer_uuid: `urn:uuid:${crypto.randomUUID()}` });
  });

  test("the next test finds no swap, now or after a probe", async ({ signedInPage: page }) => {
    expect((await named(page.request, "Office page printer")).observed_id).toBeNull();
    await waitForFreshProbe(page);
    expect((await named(page.request, "Office page printer")).observed_id).toBeNull();
  });
});

// Which printers the restore waits on: a tape printer has no probe to wait for, so it must never be selected.
test.describe("needsSwapSettling", () => {
  const swapped = "11111111-1111-1111-1111-111111111111";
  const other = "22222222-2222-2222-2222-222222222222";
  test("never selects a tape printer, even with an observed identity", () => {
    expect(needsSwapSettling({ name: "Bench PT-P750W", hardware_id: swapped, observed_id: other }, `urn:uuid:${other}`)).toBe(false);
  });
  test("selects the page printer with a noticed swap, and one the next probe will notice", () => {
    expect(needsSwapSettling({ name: "Office page printer", hardware_id: swapped, observed_id: other }, null)).toBe(true);
    expect(needsSwapSettling({ name: "Office page printer", hardware_id: swapped, observed_id: null }, `urn:uuid:${other}`)).toBe(true);
  });
  test("leaves a page printer alone when the fake reports the stored identity, none, or the printer has none yet", () => {
    expect(needsSwapSettling({ name: "Office page printer", hardware_id: `urn:uuid:${swapped}`, observed_id: null }, `urn:uuid:${swapped}`)).toBe(false);
    expect(needsSwapSettling({ name: "Office page printer", hardware_id: swapped, observed_id: null }, null)).toBe(false);
    expect(needsSwapSettling({ name: "Office page printer", hardware_id: null, observed_id: null }, `urn:uuid:${other}`)).toBe(false);
  });
});
