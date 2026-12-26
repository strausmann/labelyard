// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { readFileSync } from "node:fs";
import { test as base, expect, type APIRequestContext, type Page } from "@playwright/test";
import { INTEGRATION_NAMES, isIntegrationApp } from "../src/features/settings/integrations/apps";
import { BOOTSTRAP, MAIN } from "./env";

/** The key the test hub wrote for us: plaintext, never logged. */
export const mainKey = () => readFileSync(MAIN.keyFile, "utf8").trim();
export const bootstrapKey = () => readFileSync(BOOTSTRAP.keyFile, "utf8").trim();

/**
 * Fills the sign-in screen and waits for its outcome: `"signed-in"` (the default) until the sign-in form is gone,
 * `"refused"` until the sign-in alert shows. Returning at the click leaves the next step racing the navigation (#355).
 */
export async function signInWith(page: Page, key: string, { expect: outcome = "signed-in" }: { expect?: "signed-in" | "refused" } = {}): Promise<void> {
  await page.getByLabel("API key").fill(key);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (outcome === "refused") await expect(page.getByRole("alert")).toBeVisible();
  else await expect(page.getByLabel("API key")).toHaveCount(0);
}

/** An integration the hub offers as an item page (set up and able to look an item up). */
export type LookupIntegration = { name: string; label: string };

/**
 * The integrations that have an item page, read from `GET /api/v1/info` (configured and with the `lookup`
 * capability), in the hub's own order. Specs derive sidebar entries, lookup options and tiles from this list instead
 * of counting to three, so a fourth integration (Kept, later Paperless) breaks none of them.
 */
export async function lookupIntegrations(page: Page): Promise<LookupIntegration[]> {
  const response = await page.request.get(`${MAIN.url}/api/v1/info`);
  expect(response.ok(), await response.text()).toBe(true);
  const info = (await response.json()) as { integrations: { name: string; configured: boolean; lookup: boolean }[] };
  const list = info.integrations
    .filter((i) => i.configured && i.lookup)
    .map(({ name }) => {
      if (!isIntegrationApp(name)) throw new Error(`/api/v1/info lists the integration "${name}", which settings/integrations/apps.ts does not know`);
      return { name, label: INTEGRATION_NAMES[name] };
    });
  // A floor, not an equality: a fourth integration passes, an empty answer cannot make every assertion vacuous.
  expect(list.length, "the e2e hub offers lookup integrations").toBeGreaterThanOrEqual(3);
  return list;
}

/**
 * Whether the hub offers the Paperless ASN pages (`features.asn` of `/api/v1/info`): a connection is set up and a page
 * printer is enabled. The sidebar shows its entry exactly then, so a spec asks the hub instead of assuming either way.
 */
export async function asnOffered(page: Page): Promise<boolean> {
  const response = await page.request.get(`${MAIN.url}/api/v1/info`);
  expect(response.ok(), await response.text()).toBe(true);
  return ((await response.json()) as { features: { asn?: boolean } }).features.asn === true;
}

/** What `GET /__e2e/page-printer` answers: the fake's address and what it currently reports. */
export type PagePrinterControl = { uri: string; state: Record<string, unknown> };

/** The state the fake page printer can be switched to (test-only control path, loopback only). */
export type PagePrinterState = {
  printer_state?: number;
  reasons?: string[];
  markers?: { name: string; color?: string; level?: number; low_level?: number; type?: string }[];
  accepting_jobs?: boolean;
  job_script?: number[];
  /** Hardware margins the printer reports, in hundredths of a millimetre. */
  margins_hmm?: number;
  /** Polls that report "stopping" after a Cancel-Job. */
  cancel_steps?: number;
  /** The `media-default` keyword the printer reports; `""` stops it reporting one. */
  media_default?: string;
  /** The `printer-uuid` the printer reports: the identity the hub stores; `""` stops it reporting one. */
  printer_uuid?: string;
};

/** Switches the fake page printer; the hub notices on its next status probe (1 s in the test hub). */
export async function setPagePrinter(page: Page, state: PagePrinterState): Promise<void> {
  const response = await page.request.post(`${MAIN.url}/__e2e/page-printer/state`, { data: state });
  expect(response.ok(), await response.text()).toBe(true);
}

/**
 * Waits until the hub's cached status of the page printer was captured twice after this call.
 *
 * `setPagePrinter` returns as soon as the fake has switched; the hub still holds the previous reading
 * until its next probe. The first new `captured_at` may belong to a probe that was already running
 * before the switch, so the second one is the first reading that surely shows it. A test whose
 * outcome depends on that reading (the hub decides from its cache, e.g. the paper size of a test
 * print) calls this before it acts; a slow runner otherwise acts on the old reading.
 */
export async function waitForFreshProbe(page: Page): Promise<void> {
  const list = (await (await page.request.get(`${MAIN.url}/api/v1/printers`)).json()) as { id: string; name: string }[];
  const id = list.find((p) => p.name === "Office page printer")!.id;
  const capturedAt = async () => ((await (await page.request.get(`${MAIN.url}/api/v1/printers/${id}/status`)).json()) as { captured_at?: string | null }).captured_at ?? null;
  const seen = new Set<string | null>([await capturedAt()]);
  await expect
    .poll(
      async () => {
        seen.add(await capturedAt());
        return seen.size;
      },
      { message: "the hub did not capture the page printer's status twice", timeout: 15_000, intervals: [100, 200, 400] },
    )
    .toBeGreaterThanOrEqual(3);
}

/**
 * Puts the fake page printer back to idle and ready. Every spec that switches it calls this in `afterEach`.
 * It then waits until the hub's queue for that printer is empty again (see `waitForQuietQueue`).
 */
export async function resetPagePrinter(page: Page): Promise<void> {
  const response = await page.request.post(`${MAIN.url}/__e2e/page-printer/reset`);
  expect(response.ok(), await response.text()).toBe(true);
  await waitForQuietQueue(page);
}

/**
 * Waits until no job is queued or printing for the page printer and the hub has not paused it.
 *
 * The fake printer is not the only shared state: the hub's print queue is too. A job that is still
 * queued behind a running one is dispatched when that one ends, and if the printer is stopped by
 * then, the queue defers the job and PAUSES the printer until the stop is cleared. A spec that sets a
 * stopped state at that moment (printers.spec does) sees "Paused" where it expects "Stopped".
 * Specs that start jobs and end without waiting for them hand such a queue to the next spec.
 */
export async function waitForQuietQueue(page: Page): Promise<void> {
  const named = async () => {
    const list = await page.request.get(`${MAIN.url}/api/v1/printers`);
    if (!list.ok()) return null; // not signed in: there is no queue to ask about
    const printers = (await list.json()) as { id: string; name: string; paused?: boolean }[];
    return printers.find((p) => p.name === "Office page printer") ?? null;
  };
  const printer = await named();
  if (!printer) return;
  await expect
    .poll(
      async () => {
        const queue = await page.request.get(`${MAIN.url}/api/v1/printers/${printer.id}/queue`);
        const jobs = queue.ok() ? ((await queue.json()) as unknown[]).length : -1;
        return { jobs, paused: (await named())?.paused ?? null };
      },
      { message: "the hub still has page jobs in flight or the page printer paused", timeout: 60_000, intervals: [250, 500, 1000] },
    )
    .toEqual({ jobs: 0, paused: false });
}

/** The fake's `ipp://` address and its current state. */
export async function pagePrinterControl(page: Page): Promise<PagePrinterControl> {
  const response = await page.request.get(`${MAIN.url}/__e2e/page-printer`);
  expect(response.headers()["content-type"]).toContain("application/json");
  return (await response.json()) as PagePrinterControl;
}

/**
 * Discards every held tape run of the e2e key.
 *
 * Held runs live in the hub's queue for the whole e2e session, not per test: a job another spec
 * retried on a mock printer that refuses it stays as a stopped run ("Tape prints that wait for
 * you"), and a batch left between its parts waits for ever. Both would show up in a later spec
 * and make its outcome depend on which specs ran before it. The API key needs no CSRF token.
 */
export async function discardHeldRuns(request: APIRequestContext): Promise<void> {
  const list = await request.get("/api/v1/batches/runs/held");
  expect(list.ok(), await list.text()).toBe(true);
  const held = (await list.json()) as Array<{ batch_id: string }>;
  for (const run of held) {
    const response = await request.post(`/api/v1/batches/${run.batch_id}/discard`);
    expect(response.status(), await response.text()).toBe(204);
  }
}

/** The printers the e2e hub seeds (`backend/tests/e2e_app.py`). Every spec may rely on them being there, ready. */
export const SEEDED_PRINTERS = ["Workshop PT-P750W", "Office QL-820NWB", "Bench PT-P750W", "Office page printer"] as const;

type AdminPrinter = { id: string; slug: string; name: string; enabled: boolean; hardware_id?: string | null; observed_id: string | null; observed_kind: string | null };

/** What `restoreSeededPrinters` had to put back (one line each) and what it could not. */
export type PrinterRestore = { repaired: string[]; errors: string[] };

/**
 * Whether a printer has a device swap the restore has to settle: only the page printer, and either the hub already
 * noticed one (`observed_id`) or the fake reports an identity that is not the stored one and the next probe will.
 */
export function needsSwapSettling(
  printer: { name: string; hardware_id?: string | null; observed_id: string | null },
  fakeUuid: string | null,
): boolean {
  if (printer.name !== "Office page printer") return false;
  if (printer.observed_id) return true;
  const reported = fakeUuid?.replace(/^urn:uuid:/, "");
  return Boolean(reported && printer.hardware_id && !printer.hardware_id.includes(reported));
}

/** Waits until the hub captured the printer's status twice after this call (see `waitForFreshProbe`), without a page. */
async function waitForTwoCaptures(request: APIRequestContext, id: string): Promise<void> {
  const capturedAt = async () => ((await (await request.get(`/api/v1/printers/${id}/status`)).json()) as { captured_at?: string | null }).captured_at ?? null;
  const seen = new Set<string | null>([await capturedAt()]);
  await expect.poll(async () => (seen.add(await capturedAt()), seen.size), { timeout: 15_000, intervals: [100, 200, 400] }).toBeGreaterThanOrEqual(3);
}

/**
 * Puts the seeded printers back to enabled, not paused and without a pending device swap, through the API with the
 * e2e key. Returns what it repaired and what failed instead of asserting: it also runs in teardown, where an
 * `expect` would hide the error of the test that leaked.
 *
 * A spec that pauses, disables or swaps a shared printer through the page and undoes it with a later click in the
 * same test leaves it so when the test times out or fails in between (a `finally` driven through the page dies with
 * the page). The hub is shared by every spec, so each later spec that prints to that printer then fails while the
 * same file passes alone. Printers a spec created itself are not touched.
 */
export async function restoreSeededPrinters(request: APIRequestContext): Promise<PrinterRestore> {
  const result: PrinterRestore = { repaired: [], errors: [] };
  const attempt = async (what: string, run: () => Promise<{ status: () => number }>, ok: number[]) => {
    try {
      const response = await run();
      if (!ok.includes(response.status())) result.errors.push(`${what}: HTTP ${response.status()}`);
    } catch (error) {
      result.errors.push(`${what}: ${error instanceof Error ? error.message : String(error)}`);
    }
  };
  try {
    // The admin list also holds the disabled printers; the public one leaves them out.
    const list = await request.get("/api/v1/admin/printers?include_disabled=true");
    if (!list.ok()) return { ...result, errors: [`list printers: HTTP ${list.status()}`] };
    const printers = ((await list.json()) as AdminPrinter[]).filter((p) => (SEEDED_PRINTERS as readonly string[]).includes(p.name));
    // A disabled printer is not on the public list, which is where the pause state is: enable first, read the pauses after.
    for (const printer of printers.filter((p) => !p.enabled)) {
      await attempt(`enable ${printer.name}`, () => request.post(`/api/v1/admin/printers/${printer.slug}/enable`), [200]);
      result.repaired.push(`${printer.name} was disabled`);
    }
    const publicList = await request.get("/api/v1/printers");
    if (!publicList.ok()) result.errors.push(`list public printers: HTTP ${publicList.status()}`);
    else {
      const paused = new Set(((await publicList.json()) as { id: string; paused: boolean }[]).filter((p) => p.paused).map((p) => p.id));
      for (const printer of printers.filter((p) => paused.has(p.id))) {
        await attempt(`resume ${printer.name}`, () => request.post(`/api/v1/printers/${printer.id}/resume`), [204]);
        result.repaired.push(`${printer.name} was paused`);
      }
    }
    // Only the page printer has an identity the e2e hub can switch (the fake answers for it) and a status that is
    // captured on a probe; the tape printers have neither, so waiting on them would only run into the timeout.
    const fake = (await (await request.get(`${MAIN.url}/__e2e/page-printer`)).json()) as { state?: { printer_uuid?: string | null } };
    for (const printer of printers.filter((p) => needsSwapSettling(p, fake.state?.printer_uuid ?? null))) {
      // A device swap waits for an admin, or is about to be noticed on the next probe. The fake goes back to its own
      // identity first, so the identity the hub then accepts is the one the fake keeps reporting; accepting the
      // swapped-in one would raise the next swap.
      await attempt("reset the page printer", () => request.post(`${MAIN.url}/__e2e/page-printer/reset`), [200]);
      await waitForTwoCaptures(request, printer.id);
      const again = (await (await request.get(`/api/v1/admin/printers/${printer.slug}`)).json()) as AdminPrinter;
      if (again.observed_id) {
        await attempt(
          `settle the device swap of ${printer.name}`,
          () => request.post(`/api/v1/admin/printers/${printer.id}/identity/resolve`, { data: { resolution: "same_device", expected_observed_id: again.observed_id, expected_observed_kind: again.observed_kind } }),
          [200, 409],
        );
      }
      result.repaired.push(`${printer.name} had a device swap pending or not yet noticed`);
    }
  } catch (error) {
    result.errors.push(`restore: ${error instanceof Error ? error.message : String(error)}`);
  }
  return result;
}

export const test = base.extend<{ signedInPage: Page; cleanHeldRuns: void; sharedPrinters: void }>({
  // Automatic: every test of every spec starts without held runs (263-71).
  cleanHeldRuns: [
    async ({ playwright }, use) => {
      const request = await playwright.request.newContext({ baseURL: MAIN.url, extraHTTPHeaders: { "X-Label-Hub-Key": mainKey() } });
      try {
        await discardHeldRuns(request);
        await use();
      } finally {
        await request.dispose();
      }
    },
    { auto: true },
  ],
  // Automatic, and restored on teardown too: fixture teardown still runs when the test timed out or failed,
  // which a restore driven through the page in the test body does not survive. Whatever it had to repair is
  // written on the test as an annotation, so a spec that leaks stays visible and can be fixed.
  sharedPrinters: [
    async ({ playwright }, use, testInfo) => {
      const request = await playwright.request.newContext({ baseURL: MAIN.url, extraHTTPHeaders: { "X-Label-Hub-Key": mainKey() } });
      const note = (when: string, { repaired }: PrinterRestore) => {
        for (const what of repaired) testInfo.annotations.push({ type: `restored-printer-${when}`, description: what });
      };
      let failure: string[] = [];
      try {
        const before = await restoreSeededPrinters(request);
        note("before", before);
        failure = before.errors;
        await use();
      } finally {
        const after = await restoreSeededPrinters(request);
        note("after", after);
        await request.dispose();
        failure = [...failure, ...after.errors];
      }
      if (failure.length > 0) throw new Error(`The seeded printers could not be restored: ${failure.join("; ")}`);
    },
    { auto: true },
  ],
  signedInPage: async ({ page }, use) => {
    await page.goto("/");
    await signInWith(page, mainKey());
    await expect(page.getByRole("navigation", { name: /^(Main|Tabs)$/ }).first()).toBeVisible();
    await use(page);
    // A route handler that is still inside `route.fetch()` when the test ends throws "Test ended"
    // into whatever test is reported next. Drop every route and let in-flight handlers fail quietly.
    await page.unrouteAll({ behavior: "ignoreErrors" });
  },
});

export { expect };
