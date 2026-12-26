// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { SHOTS } from "./env";
import { signInWith } from "./fixtures";
import { clearInbox, seedInbox } from "./inbox-seed";

/**
 * Renders the screenshots of the README into `docs/screenshots/` and those of the website (run by `pnpm screenshots`,
 * never by `pnpm e2e`).
 *
 * The views, in the order the README shows them, and the website shot each one maps to. The website gets every
 * desktop view in English and German, light and dark, as PNG in `SITE_PNG`; `scripts/optimise-screenshots.mjs` turns
 * them into `website/src/assets/screens/<shot>.<en|de>.<light|dark>.webp`:
 *
 *   overview        hero
 *   printers        printers
 *   printer-detail  printer-detail
 *   jobs            jobs
 *   sheets          sheets
 *   phone-menu      (phone only, no website shot) the menu open as admin
 *   phone-search    (phone only, no website shot) the search dialog across the integrations
 *   sheet-archive   sheet-archive
 *   sheet-code      (desktop only, no website shot) a type's sheet code: its position in the margin and where it fits per printer (#246)
 *   calibration     calibration
 *   calibration-guide  (phone only) the reading guide of step 2, opened
 *   print-dialog    print-dialog (the item page with details and picture; the phone too)
 *   item-details    (phone only, no website shot) the item page scrolled to the details
 *   search-all      search-all (desktop only): one search across the integrations
 *   search-one      search-one (desktop only): the search in one integration
 *   location        location (desktop only): a Snipe-IT location with assets ticked
 *   cart-sheet      cart-sheet (the print inbox onto a sheet; the file name stays)
 *   cart-check      cart-check (the print inbox with a line the hub cannot draw)
 *   grocy-labels    grocy-labels
 *   web-address     (desktop only, no website shot) the integrations with the Public web address callout and the Snipe-IT card (#247)
 *   paperless-settings  paperless-settings (desktop only): the connections and their series
 *   asn-print       asn-print (desktop only): the ASN job page
 *   asn-numbers     asn-numbers (desktop only): the numbers of a series
 *   notifications   notifications
 *   spool-label     (desktop only, no website shot) the spool label of a Spoolman item on the QL with 62 mm tape
 *   spool-list      (desktop only, no website shot) the Spoolman page's spool list with two spools ticked and the preview (#383)
 *   activate-back-side  (desktop only, no website shot) a 3490 sheet's code on the back: the first step
 *
 * Desktop is 1440 x 900 in light and dark for every view; the phone (390 x 844) shows `overview`, `printer-detail`
 * and `sheets`. File names are `<view>-<light|dark>[-phone].png`. The README shows English only; the German website
 * shots are the same views with the UI language set to German.
 *
 * Why two runs give the same bytes: the hub is the e2e app on its fixtures, and every seeded job and sheet carries
 * `FIXTURE_TIME` (`E2E_FIXTURE_TIME`, see `backend/tests/e2e_app.py`); the browser clock is fixed (`CLOCK`), its
 * locale and time zone are pinned, motion is off, the fonts are the bundled ones and the device scale factor is 1.
 */
const OUT = resolve(import.meta.dirname, "..", "..", "docs", "screenshots");
/** Lossless intermediates of the website shots; `scripts/optimise-screenshots.mjs` reads them. */
export const SITE_PNG = resolve(import.meta.dirname, ".tmp", "site-shots");
const CLOCK = new Date("2026-11-01T09:00:00Z");
const KEY = () => readFileSync(SHOTS.keyFile, "utf8").trim();

type Scheme = "light" | "dark";
type Size = { name: "" | "-phone"; width: number; height: number };
const DESKTOP: Size = { name: "", width: 1440, height: 900 };
const PHONE: Size = { name: "-phone", width: 390, height: 844 };

type Lang = "en" | "de";

/** The UI texts the views wait for, from the message catalogues of each language. */
const TEXT = {
  en: {
    connected: /^Connected/,
    checking: /^Checking/,
    editConnection: /^Edit .*connection/,
    menu: "Menu",
    search: "Search",
    overview: "Overview",
    skip: "Skip",
    calibration: "Calibration",
    calibrationPage: /^Calibration page of /,
    guide: "How to read the calibration page",
    crossingFigure: "How to read one crossing",
    allSearch: (q: string) => `Search all integrations for ${q}`,
    preview: "Label preview",
    printStart: /^Print \d+ labels? onto/,
    ontoSheet: "Print onto a sheet",
    ontoSheetButton: /^Print 9 of 9 labels onto L4736-0001$/,
    selectAll: "Select all lines",
    grocyDefault: "Default",
    wontPrint: /will not print\./,
    bell: /^Notifications/,
    panel: "Notifications",
    failedEntry: /Failed cable label failed/,
    isNew: "New",
  },
  de: {
    connected: /^Verbunden/,
    checking: /^Wird geprüft/,
    editConnection: /^Verbindung .*bearbeiten/,
    menu: "Menü",
    search: "Suchen",
    overview: "Übersicht",
    skip: "Überspringen",
    calibration: "Kalibrierung",
    calibrationPage: /^Kalibrierseite für /,
    guide: "So liest du die Kalibrierseite ab",
    crossingFigure: "So liest du eine Kreuzung ab",
    allSearch: (q: string) => `Alle Integrationen nach ${q} durchsuchen`,
    preview: "Etikettenvorschau",
    printStart: /^\d+ Etiketten? auf .+ drucken$/,
    ontoSheet: "Auf einen Bogen drucken",
    ontoSheetButton: /^9 von 9 Etiketten auf L4736-0001 drucken$/,
    selectAll: "Alle Zeilen auswählen",
    grocyDefault: "Standard",
    wontPrint: /nicht gedruckt\./,
    bell: /^Benachrichtigungen/,
    panel: "Benachrichtigungen",
    failedEntry: /Failed cable label ist fehlgeschlagen/,
    isNew: "Neu",
  },
} satisfies Record<Lang, unknown>;
type Text = (typeof TEXT)["en"];

/** The website name of each view (`hero` for the overview). */
const SITE_SHOT: Record<string, string> = { overview: "hero" };

type View = {
  name: string;
  phone: boolean;
  /** Shown on one size only. */
  only?: "phone" | "desktop";
  /** `false`: a README shot only, no website shot. */
  site?: boolean;
  open: (page: Page, text: Text) => Promise<void>;
};

const id = async (page: Page, printer: string) => {
  const printers = (await (await page.request.get("/api/v1/printers")).json()) as Array<{ id: string; name: string }>;
  return printers.find((p) => p.name === printer)!.id;
};

/** Waits until the shell shows the live connection and the web fonts are in, so nothing changes under the camera. */
async function settle(page: Page, text: Text) {
  await expect(page.getByText(text.connected).first()).toBeAttached(); // the sidebar line is hidden on the phone layout; the open phone menu shows one too
  await page.evaluate(() => document.fonts.ready);
  // The bell counts entries that arrive from three queries (jobs, printers with their statuses, sheets): its name stops
  // changing once they have all landed. Three equal readings in a row, so a view is never photographed half-counted.
  const bell = page.locator("header").getByRole("button", { name: text.bell, includeHidden: true });
  let previous: string[] = [];
  await expect
    .poll(
      async () => {
        previous = [...previous, (await bell.getAttribute("aria-label")) ?? ""].slice(-3);
        return previous.length === 3 && previous.every((name) => name === previous[0]);
      },
      { timeout: 20_000, intervals: [400] },
    )
    .toBe(true);
  // Park the pointer on nothing: a hover state would depend on when the browser last updated it.
  await page.mouse.move(0, 0);
}

/** A print inbox of Grocy labels (stored on the hub) and the page printer as the chosen one: what the print-onto-sheet page needs. */
async function fillInbox(page: Page) {
  const printer = await id(page, "Office page printer");
  await page.evaluate((p) => localStorage.setItem("lph.printer", p), printer);
  await seedInbox(
    page.request,
    [
      { app: "grocy", ref: "7", title: "Flour", primaryId: "7", copies: 6 },
      { app: "grocy", ref: "8", title: "Flour", primaryId: "8", copies: 3 },
    ],
    KEY(),
  );
}

/**
 * The attention lists sort by the moment this browser first saw a condition, in steps of ten seconds, then severity, then
 * id. The hub gives the seeded printers new random ids on every run, so that moment is pinned one step apart: by printer
 * name, then the sheets. The pinned instants are ahead of the frozen clock, so these rows read "just now" however long
 * the run takes. Entries that appear later (the print inbox) keep their own moment.
 */
async function pinFirstSeen(page: Page, text: Text) {
  await page.goto("/");
  await settle(page, text);
  const printers = (await (await page.request.get("/api/v1/printers")).json()) as Array<{ id: string; name: string }>;
  const ranked = [...printers].sort((a, b) => a.name.localeCompare(b.name)).map((p) => `printer:${p.id}:`);
  await page.evaluate(
    ({ ranked, base }) => {
      const state = JSON.parse(localStorage.getItem("lph.notifications") ?? "null") as { firstSeen: Record<string, string> } | null;
      if (!state) throw new Error("no notification state to pin");
      for (const entry of Object.keys(state.firstSeen)) {
        const rank = ranked.findIndex((prefix) => entry.startsWith(prefix));
        state.firstSeen[entry] = new Date(base + 600_000 - (rank < 0 ? ranked.length : rank) * 10_000).toISOString();
      }
      localStorage.setItem("lph.notifications", JSON.stringify(state));
    },
    { ranked, base: CLOCK.getTime() },
  );
}

/** The hub's QL is not polled, so its 62 mm tape is served from here (the fixtures have no tape reading for it). */
async function serveQlTape(page: Page): Promise<string> {
  const printer = await id(page, "Office QL-820NWB");
  await page.route(new RegExp(`/api/v1/printers/${printer}/status$`), async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Record<string, unknown>;
    Object.assign(body, { online: true, polled: true, stale: false, tape_loaded: "62mm", tape_width_mm: 62, last_probe_age_s: 3, note: null });
    await route.fulfill({ response, json: body });
  });
  return printer;
}

/**
 * A print inbox on the bench P-touch (12 mm tape, the one printer the hub polls): two layouts to preview and one line the hub
 * cannot draw, because it stores no QR text. The hub checks a line against the tape in its own status cache, so the unpolled QL
 * (whose tape the old cart check read from the browser) is no stand-in any more.
 */
async function fillCheckInbox(page: Page) {
  const printer = await id(page, "Bench PT-P750W");
  await page.evaluate((p) => localStorage.setItem("lph.printer", p), printer);
  await seedInbox(
    page.request,
    [
      { title: "Cordless drill", primaryId: "42", qrPayload: "https://assets.example.invalid/snipeit/42" },
      { title: "PLA red", primaryId: "7", contentType: "qr_only", copies: 2, qrPayload: "https://spools.example.invalid/spool/7" },
      { title: "Shelf label", primaryId: "none" },
    ],
    KEY(),
  );
}

/** Waits until every picture inside `scope` has loaded; a half-loaded thumbnail would be photographed as an empty box. */
async function picturesIn(scope: Locator) {
  await expect.poll(() => scope.locator("img").evaluateAll((all) => all.every((img) => (img as HTMLImageElement).complete && (img as HTMLImageElement).naturalWidth > 0))).toBe(true);
}

/** Opens the search across the integrations with `query`: from the top bar on a desktop, with the magnifier on a phone. */
async function searchAll(page: Page, text: Text, query: string, from: "top-bar" | "magnifier") {
  if (from === "magnifier") await page.locator("header").getByRole("button", { name: text.search, exact: true }).click();
  else {
    // The shell first settles (live connection, bell counted): text typed before that can be lost to a late render,
    // and the suggestion list then never opens.
    await settle(page, text);
    await page.getByRole("combobox", { name: text.search, exact: true }).fill(query);
    await page.getByRole("option", { name: text.allSearch(query) }).click({ timeout: 20_000 });
  }
  const dialog = page.getByRole("dialog", { name: text.search });
  if (from === "magnifier") await dialog.getByRole("combobox", { name: text.search }).fill(query);
  // All three integrations that have the word have answered before the camera looks.
  for (const name of ["Grocy", "Spoolman", "Kept"]) await expect(dialog.getByRole("region", { name, exact: true }).getByRole("listitem").first()).toBeVisible();
  await picturesIn(dialog);
}

const VIEWS: View[] = [
  {
    name: "overview",
    phone: true,
    open: async (page, text) => {
      await page.goto("/");
      await expect(page.getByRole("heading", { level: 1, name: text.overview })).toBeVisible();
      await expect(page.getByText("12 mm").first()).toBeVisible();
    },
  },
  {
    name: "printers",
    phone: false,
    open: async (page) => {
      await page.goto("/printers");
      await expect(page.getByRole("link", { name: /Bench PT-P750W/ })).toBeVisible();
      await expect(page.getByText("12 mm").first()).toBeVisible();
    },
  },
  {
    name: "printer-detail",
    phone: true,
    open: async (page, text) => {
      await page.goto(`/printers/${await id(page, "Bench PT-P750W")}`);
      await expect(page.getByRole("heading", { level: 1, name: "Bench PT-P750W" })).toBeVisible();
      await expect(page.getByText("12 mm").first()).toBeVisible();
      // The roll prompt first says "Loading...", then offers the colours: wait for the second state.
      await expect(page.getByRole("button", { name: text.skip })).toBeVisible();
    },
  },
  {
    name: "jobs",
    phone: false,
    open: async (page) => {
      await page.goto("/jobs");
      await expect(page.getByRole("link", { name: "Failed cable label" })).toBeVisible();
    },
  },
  {
    name: "sheets",
    phone: true,
    open: async (page) => {
      await page.goto("/sheets");
      await expect(page.getByRole("link", { name: "L4736-0001" })).toBeVisible();
    },
  },
  {
    // The phone menu open as admin: every area of the sidebar, then the settings sections.
    name: "phone-menu",
    phone: true,
    only: "phone",
    open: async (page, text) => {
      await page.goto("/sheets");
      await expect(page.getByRole("link", { name: "L4736-0001" })).toBeVisible();
      await page.getByRole("button", { name: text.menu, exact: true }).click();
      await expect(page.getByRole("dialog", { name: text.menu })).toBeVisible();
    },
  },
  {
    // The search the magnifier opens on a phone: hits from several integrations.
    name: "phone-search",
    phone: true,
    only: "phone",
    open: async (page, text) => {
      await page.goto("/sheets");
      await expect(page.getByRole("link", { name: "L4736-0001" })).toBeVisible();
      await searchAll(page, text, "il", "magnifier");
    },
  },
  {
    name: "sheet-archive",
    phone: false,
    open: async (page) => {
      await page.goto("/sheets/archive");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    },
  },
  {
    name: "sheet-code",
    phone: false,
    only: "desktop",
    site: false,
    open: async (page) => {
      await page.goto("/sheets/archive?type=avery-zweckform-l4736rev");
      await page.getByRole("tab", { name: "Sheet code" }).click();
      await expect(page.getByRole("list", { name: "Printers" }).getByRole("listitem").first()).toBeVisible();
      await expect(page.getByRole("img", { name: /^Sheet front with/ }).locator("[data-id-rect]")).toHaveCount(1);
      // The new part in the frame: the position, the printers and (sticky beside them) the chosen place.
      await page.getByRole("heading", { name: "Position in the margin" }).evaluate((el) => el.scrollIntoView({ block: "start" }));
    },
  },
  {
    name: "calibration",
    phone: false,
    open: async (page, text) => {
      // Step 1 with the schematic; a tray with a stored correction would open on Result.
      await page.goto(`/calibration?printer=${await id(page, "Office page printer")}&tray=main-tray&view=print`);
      await expect(page.getByRole("heading", { level: 1, name: text.calibration })).toBeVisible();
      await expect(page.getByRole("img", { name: text.calibrationPage })).toBeVisible();
    },
  },
  {
    // Step 2 with the guide open on the phone: the drawing of one crossing and its legend. The guide is
    // collapsed in the `calibration` view above.
    name: "calibration-guide",
    phone: true,
    only: "phone",
    open: async (page, text) => {
      // The guide sits on the Readings tab (mockups M7, M8).
      await page.goto(`/calibration?printer=${await id(page, "Office page printer")}&tray=main-tray&view=readings`);
      await expect(page.getByRole("heading", { level: 1, name: text.calibration })).toBeVisible();
      const trigger = page.getByRole("button", { name: text.guide });
      await trigger.click();
      await expect(trigger).toHaveAttribute("aria-expanded", "true");
      await expect(page.getByRole("img", { name: text.crossingFigure })).toBeVisible();
      // Bring the guide's top below the sticky top bar: the drawing and the start of its legend fill the view.
      await trigger.evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 72));
    },
  },
  {
    // The item page of an invented Snipe-IT asset: picture, preview, print controls and details (the person's name is
    // hidden, which is the default).
    name: "print-dialog",
    phone: true,
    open: async (page, text) => {
      await page.goto("/asset/AT-0001");
      await expect(page.getByRole("heading", { level: 1, name: "Dell Latitude 7440" })).toBeVisible();
      const preview = page.getByRole("img", { name: text.preview });
      await expect(preview).toBeVisible();
      await expect(page.getByText("SN00001").first()).toBeVisible();
      await picturesIn(page.getByRole("main"));
    },
  },
  {
    // The same item page on a phone, scrolled to the facts read from Snipe-IT.
    name: "item-details",
    phone: true,
    only: "phone",
    open: async (page, text) => {
      await page.goto("/asset/AT-0001");
      const heading = page.getByRole("heading", { level: 2, name: "Details from Snipe-IT" });
      await expect(heading).toBeVisible();
      // The preview and the print controls above push the details down when they arrive: they come first, then the scroll.
      await expect(page.getByRole("img", { name: text.preview })).toBeVisible();
      await expect(page.getByText("SN00001").first()).toBeVisible();
      await expect(page.getByRole("main").locator("select")).toHaveCount(2);
      await picturesIn(page.getByRole("main"));
      // Below the sticky top bar.
      await heading.evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 92));
    },
  },
  {
    // #343: one word, hits grouped by integration.
    name: "search-all",
    phone: false,
    only: "desktop",
    open: async (page, text) => {
      await page.goto("/");
      await searchAll(page, text, "il", "top-bar");
    },
  },
  {
    // The search field of one integration, with the hits under it.
    name: "search-one",
    phone: false,
    only: "desktop",
    open: async (page) => {
      await page.goto("/integrations/snipeit");
      await page.getByRole("searchbox").first().fill("Dell");
      const hits = page.getByRole("main").getByRole("list").first();
      await expect(hits.getByRole("listitem")).toHaveCount(4);
      await picturesIn(hits);
    },
  },
  {
    // #236: the page a scanned location label opens, two of the assets ticked.
    name: "location",
    phone: false,
    only: "desktop",
    open: async (page) => {
      await page.goto("/loc/DE-HAM-01");
      await expect(page.getByRole("heading", { level: 1 })).toContainText("DE-HAM-01");
      for (const asset of ["Dell Latitude 7440", "Dell Precision 5680"]) await page.getByRole("checkbox", { name: new RegExp(asset) }).check();
      await expect(page.getByTestId("print-line")).toContainText("12 mm");
      await picturesIn(page.getByRole("main"));
    },
  },
  {
    name: "cart-sheet",
    phone: false,
    open: async (page, text) => {
      await page.goto("/");
      await fillInbox(page);
      await page.goto("/inbox?sheet=L4736-0001");
      await page.getByRole("checkbox", { name: text.selectAll }).check();
      await expect(page.getByRole("heading", { level: 2, name: text.ontoSheet })).toBeVisible();
      await expect(page.getByRole("button", { name: text.ontoSheetButton })).toBeEnabled({ timeout: 30_000 });
    },
  },
  {
    name: "cart-check",
    phone: false,
    open: async (page, text) => {
      await page.goto("/");
      await fillCheckInbox(page);
      await page.goto("/inbox");
      await page.getByRole("checkbox", { name: text.selectAll }).check();
      await expect(page.getByText(text.wontPrint)).toBeVisible({ timeout: 30_000 });
      // Two layouts are in the inbox (two-line QR and QR only), so the preview section draws two; the scroll below hides them, which is
      // why this is asserted before it and not left to the picture.
      await expect(page.getByRole("img", { name: text.preview })).toHaveCount(2);
      // Bring the flagged line's top below the sticky top bar: its note and the lines above it fit one view.
      await page.getByRole("listitem").filter({ hasText: "Shelf label" }).evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 88));
    },
  },
  {
    name: "grocy-labels",
    phone: false,
    open: async (page, text) => {
      await page.goto("/settings/integrations/grocy/labels");
      // The default panel and the read-only rules below it are what the tab shows; the switch above is a short panel.
      const panel = page.getByRole("region", { name: text.grocyDefault, exact: true });
      await expect(panel).toBeVisible();
      // Bring the panel's top below the sticky top bar.
      await panel.evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 88));
    },
  },
  {
    // #247: the Snipe-IT connection with the public web address the e2e hub gets from the container (locked), the badge that says
    // links are shown, and the host they open on.
    name: "web-address",
    phone: false,
    only: "desktop",
    site: false,
    open: async (page) => {
      // The hub's Snipe-IT address is a reserved name that answers nothing: the state is served from here as reachable,
      // like `serveQlTape` does for the tape.
      await page.route(/\/api\/v1\/settings\/integrations\/status/, async (route) => {
        const response = await route.fetch();
        const body = (await response.json()) as Array<Record<string, unknown>>;
        await route.fulfill({ response, json: body.map((s) => (s.name === "snipeit" ? { ...s, state: "connected", http_status: 200 } : s)) });
      });
      await page.goto("/settings/integrations/snipeit/connection");
      const card = page.getByRole("group", { name: "Snipe-IT" });
      await expect(card.getByRole("textbox", { name: "Public web address" })).toHaveValue("https://assets.example.invalid");
      await expect(card.getByText("Links shown")).toBeVisible();
      await expect(page.getByRole("main").getByText("Connected", { exact: true })).toBeVisible();
    },
  },
  {
    // Settings > Integrations > Paperless: two connections, each with its series.
    name: "paperless-settings",
    phone: false,
    only: "desktop",
    open: async (page, text) => {
      await page.goto("/settings/integrations/paperless/connection");
      const main = page.getByRole("main");
      await expect(main.getByText("Invoices").first()).toBeVisible();
      await expect(main.getByText("Shared").first()).toBeVisible();
      await expect(main.getByText(text.connected).first()).toBeVisible({ timeout: 30_000 });
      await expect(main.getByText(text.checking)).toHaveCount(0, { timeout: 30_000 });
      // Both connections with their series in one picture: the first card starts below the top bar.
      await main.getByRole("button", { name: text.editConnection }).first().evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 100));
    },
  },
  {
    // The ASN job: the series, the numbers that will be printed and the sheet they go onto.
    name: "asn-print",
    phone: false,
    only: "desktop",
    open: async (page, text) => {
      await page.goto("/asn/print");
      const main = page.getByRole("main");
      await expect(main.getByText(/00107/).first()).toBeVisible();
      await expect(main.getByRole("button", { name: text.printStart })).toBeEnabled({ timeout: 30_000 });
    },
  },
  {
    // The numbers of the series: assigned, printed and not scanned, free gaps, lost.
    name: "asn-numbers",
    phone: false,
    only: "desktop",
    open: async (page) => {
      // The hub counts the age of a number from its own clock, which is not frozen: the age is served as the 41 days
      // between the seeded print date and the frozen instant of the pictures.
      await page.route(/\/api\/v1\/asn\/numbers\?/, async (route) => {
        const response = await route.fetch();
        const body = (await response.json()) as { stale: Array<Record<string, unknown>> | null };
        await route.fulfill({ response, json: { ...body, stale: body.stale?.map((n) => ({ ...n, days: 41 })) ?? null } });
      });
      await page.goto("/asn");
      const main = page.getByRole("main");
      await expect(main.getByText(/00461/).first()).toBeVisible();
      await expect(main.getByText(/ASN00056/).first()).toBeVisible();
    },
  },
  {
    // The panel open on the seeded jobs and printers: the failed job leads, nothing read yet.
    name: "notifications",
    phone: true,
    open: async (page, text) => {
      // The entries come from the printers' statuses, and a cold hub reads them in its own time ("not monitored" until the
      // first probe has landed). The two printers that are probed are served as ready from here, like `serveQlTape` does,
      // so the list is the same in every run; the bench printer is never polled and stays "Not monitored" on its own.
      for (const name of ["Office QL-820NWB", "Office page printer"]) {
        const printer = await id(page, name);
        await page.route(new RegExp(`/api/v1/printers/${printer}/status$`), async (route) => {
          const response = await route.fetch();
          const body = (await response.json()) as Record<string, unknown>;
          Object.assign(body, { online: true, polled: true, stale: false, last_probe_age_s: 3, note: null, error_state: null, last_error: null });
          await route.fulfill({ response, json: body });
        });
      }
      await page.goto("/");
      await page.getByRole("button", { name: text.bell }).click();
      const panel = page.getByRole("dialog", { name: text.panel });
      await expect(panel.getByRole("link", { name: text.failedEntry })).toBeVisible();
      await expect(panel.getByText(text.isNew).first()).toBeVisible();
    },
  },
  {
    // #350: activating a 3490 sheet, whose code goes on the back of the liner: the first step, with the tray's
    // loading question (the screenshot hub has no tray set up).
    name: "activate-back-side",
    phone: false,
    only: "desktop",
    site: false,
    open: async (page) => {
      await page.goto("/sheets");
      await page.getByRole("button", { name: "New sheet" }).click();
      const dialog = page.getByRole("dialog", { name: "Add a sheet" });
      const box = dialog.getByRole("combobox", { name: /Sheet type/ });
      await box.click();
      await page.keyboard.type("3490");
      await page.getByRole("option", { name: /3490/ }).first().click();
      await dialog.getByRole("button", { name: /Printer/ }).click();
      await page.getByRole("option", { name: /Office page printer/ }).click();
      await expect(dialog.getByRole("radio", { name: /On the back of the liner/ })).toBeChecked();
      await dialog.getByRole("button", { name: "Continue" }).click();
      await expect(page.getByRole("dialog", { name: "Activate new sheet" }).getByTestId("loading-picture")).toBeVisible();
    },
  },
  {
    // #346, #493: the Classic spool label of a fictitious Spoolman spool, previewed for the QL with 62 mm tape.
    name: "spool-label",
    phone: false,
    only: "desktop",
    site: false,
    open: async (page, text) => {
      await page.goto("/");
      const printer = await serveQlTape(page);
      await page.evaluate((p) => localStorage.setItem("lph.printer", p), printer);
      await page.goto("/spool/31");
      const preview = page.getByRole("img", { name: text.preview });
      await expect.poll(() => preview.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth)).toBe(1279);
    },
  },
  {
    // #383: the spool list, newest first, two spools ticked, and the preview of the first ticked one for the P-touch.
    name: "spool-list",
    phone: false,
    only: "desktop",
    site: false,
    open: async (page, text) => {
      await page.goto("/");
      await page.evaluate((p) => localStorage.setItem("lph.printer", p), await id(page, "Workshop PT-P750W"));
      await page.goto("/integrations/spoolman");
      const list = page.getByRole("list", { name: "All spools" });
      await expect(list.getByRole("listitem")).toHaveCount(7);
      await list.getByRole("checkbox", { name: "Select TecBears PETG Orange (#31)" }).check();
      await list.getByRole("checkbox", { name: "Select Polar Filament PLA Silk Gold (#33)" }).check();
      const preview = page.getByRole("complementary", { name: "Preview" }).getByRole("img", { name: text.preview });
      await expect.poll(() => preview.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
      // Bring the list's heading below the sticky top bar: the toolbar, the rows and the preview fill the view.
      await page.getByRole("heading", { level: 2, name: "All spools" }).evaluate((el) => window.scrollTo(0, el.getBoundingClientRect().top + window.scrollY - 88));
    },
  },
];

async function newContext(browser: Browser, scheme: Scheme, size: Size, lang: Lang): Promise<BrowserContext> {
  const context = await browser.newContext({
    baseURL: SHOTS.url,
    viewport: { width: size.width, height: size.height },
    deviceScaleFactor: 1,
    colorScheme: scheme,
    serviceWorkers: "block",
    reducedMotion: "reduce",
    locale: lang === "de" ? "de-DE" : "en-US",
    timezoneId: "UTC",
  });
  await context.clock.install({ time: CLOCK });
  return context;
}

/** Signs in, sets the UI language and photographs the views of `size` in one browser context. */
async function shoot(browser: Browser, scheme: Scheme, size: Size, lang: Lang, save: (view: View, png: Buffer) => void) {
  const context = await newContext(browser, scheme, size, lang);
  // A selector that matches nothing fails after half a minute, not at the end of the whole run.
  context.setDefaultTimeout(30_000);
  try {
    const page = await context.newPage();
    await page.goto("/");
    await signInWith(page, KEY());
    // The hub is shared by all runs: each starts with an empty print inbox, so the light and dark pictures of a view match.
    await clearInbox(page.request, KEY());
    await expect(page.getByRole("navigation").first()).toBeVisible();
    await page.evaluate((l) => localStorage.setItem("lph.lang", l), lang);
    await pinFirstSeen(page, TEXT[lang]);
    for (const view of VIEWS.filter((v) => (size === DESKTOP ? v.only !== "phone" : v.phone && v.only !== "desktop"))) {
      if (lang !== "en" && view.site === false) continue;
      await view.open(page, TEXT[lang]);
      await settle(page, TEXT[lang]);
      save(view, await page.screenshot({ animations: "disabled" }));
    }
  } finally {
    await context.close();
  }
}

const sitePng = (view: View, lang: Lang, scheme: Scheme) =>
  resolve(SITE_PNG, `${SITE_SHOT[view.name] ?? view.name}.${lang}.${scheme}.png`);

for (const scheme of ["light", "dark"] as const) {
  for (const size of [DESKTOP, PHONE]) {
    test(`README screenshots, ${scheme}${size.name}`, async ({ browser }) => {
      test.setTimeout(420_000);
      mkdirSync(SITE_PNG, { recursive: true });
      await shoot(browser, scheme, size, "en", (view, png) => {
        const readme = resolve(OUT, `${view.name}-${scheme}${size.name}.png`);
        writeFileSync(readme, png);
        // The English desktop shot is also the website's English shot.
        if (size === DESKTOP && view.site !== false) copyFileSync(readme, sitePng(view, "en", scheme));
      });
    });
  }
  test(`website screenshots in German, ${scheme}`, async ({ browser }) => {
    test.setTimeout(420_000);
    mkdirSync(SITE_PNG, { recursive: true });
    await shoot(browser, scheme, DESKTOP, "de", (view, png) => writeFileSync(sitePng(view, "de", scheme), png));
  });
}
