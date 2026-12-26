// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { mockApi, PAGE_PRINTER, PRINTER_A, SHEET_TYPE, sheetSummary } from "../test-api";
import {
  ARCHIVE,
  asnError,
  asnRoutes,
  ASN_INFO,
  connection,
  DEFAULT,
  free,
  INVOICES,
  L4731,
  jobOut,
  match,
  MINE,
  numbers,
  preview,
  SECOND,
  seriesRow,
  SHARED,
  startedSheet,
  stale,
  summary,
  TAPE_LIKE,
  type RouteOptions,
} from "./testkit";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });
afterEach(() => vi.unstubAllGlobals());

async function openJob(o: RouteOptions = {}, language: "en" | "de" = "en") {
  const mocked = mockApi(asnRoutes(o));
  const app = await renderApp({ path: "/asn/print", info: ASN_INFO, language });
  return { ...mocked, ...app };
}

const START = /^Print \d+ labels? onto/;
const start = () => screen.findByRole("button", { name: START });
async function ready() {
  const button = await start();
  await waitFor(() => expect(button).toBeEnabled());
  return button;
}
const main = () => within(screen.getByRole("main"));
const numbersText = async () => (await main().findByLabelText("Numbers that will be printed")).textContent;
const posts = (calls: { method: string; path: string; body?: string | undefined }[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path);
const body = (call: { body?: string | undefined } | undefined) => JSON.parse(call!.body!) as Record<string, unknown>;

const TWO_SERIES: RouteOptions = {
  connections: [connection({ series_count: 2 })],
  series: {
    [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999, example: "ASN-GEM-20107" })],
  },
  summaries: {
    [DEFAULT]: [summary(MINE), summary(SHARED, { next_free: 20107, gaps: 0, highest: 20106 })],
  },
};

describe("the series picker", () => {
  it("the series picker shows connection, range and next free number", async () => {
    await openJob(TWO_SERIES);
    const picker = await screen.findByRole("radiogroup", { name: "Series" });
    const mine = within(picker).getByRole("radio", { name: /Mine/ });
    expect(mine).toHaveAccessibleName(/Family Paperless/);
    const row = mine.closest("label")!;
    expect(row).toHaveTextContent("Numbers 1–9,999 · next free ASN00461");
    expect(row).toHaveTextContent("6 free gaps below the highest number");
    const shared = within(picker).getByRole("radio", { name: /Shared/ }).closest("label")!;
    expect(shared).toHaveTextContent("Numbers 20,000–29,999 · next free ASN-GEM-20107");
    expect(shared).toHaveTextContent("No gaps, continues after 20106");
  });

  it("a used-up series is disabled with its reason", async () => {
    await openJob({
      connections: [connection({ series_count: 2 })],
      series: { [DEFAULT]: [seriesRow(), seriesRow({ id: ARCHIVE, name: "Archive", marker: "ARC", range_from: 30000, range_to: 30099 })] },
      summaries: { [DEFAULT]: [summary(MINE), summary(ARCHIVE, { next_free: null, exhausted: true, free_count: 0, gaps: 0, highest: 30099 })] },
    });
    const archive = await screen.findByRole("radio", { name: /Archive/ });
    await waitFor(() => expect(archive).toBeDisabled());
    expect(archive.closest("label")).toHaveTextContent("Range used up: this series has no free number left");
  });

  it("the picker reads next_free and exhausted as typed fields and parses no text", async () => {
    // A sentence of the hub in the summary changes nothing: the line is written from `next_free` and `exhausted`.
    await openJob({
      summaries: { [DEFAULT]: [{ ...summary(MINE, { next_free: 777, exhausted: false }), note: "SOMETHING ELSE ENTIRELY", text: "next free: 1" }] },
    });
    const row = (await screen.findByRole("radio", { name: /Mine/ })).closest("label")!;
    await waitFor(() => expect(row).toHaveTextContent("next free ASN00777"));
    expect(row).not.toHaveTextContent("SOMETHING ELSE ENTIRELY");
    expect(row).not.toHaveTextContent("next free: 1");
    expect(within(row).getByRole("radio")).toBeEnabled();
  });

  it("a series still being read says so and is asked again by itself", async () => {
    let answers = 0;
    mockApi(
      asnRoutes({
        extra: {
          [`GET /api/v1/asn/connections/${DEFAULT}/series/summary`]: () => {
            answers += 1;
            return answers === 1
              ? new Response(JSON.stringify([summary(MINE, { state: "reading", next_free: null, exhausted: null, gaps: null, highest: null, continue_exhausted: null })]), { status: 202, headers: { "Content-Type": "application/json", "Retry-After": "1" } })
              : [summary(MINE)];
          },
        },
      }),
    );
    await renderApp({ path: "/asn/print", info: ASN_INFO });
    expect(await screen.findByText(/Reading the numbers from Paperless/)).toBeVisible();
    expect(await screen.findByText(/next free/, undefined, { timeout: 4000 })).toBeVisible();
    expect(answers).toBeGreaterThan(1);
  });

  it("changing the series re-requests the preview and numbers", async () => {
    const { calls } = await openJob({
      ...TWO_SERIES,
      preview: undefined,
      extra: {
        "POST /api/v1/asn/preview": (init: RequestInit) =>
          (JSON.parse(String(init.body)) as { series: string }).series === SHARED
            ? preview({ head: "ASN-GEM-", free: free([], 20107), count: 50, ends_at: 20156, highest: 20106 })
            : preview(),
      },
    });
    expect(await numbersText()).toBe("ASN00107, 00112, 00118–00121, then from 00461");
    await userEvent.click(screen.getByRole("radio", { name: /Shared/ }));
    await waitFor(async () => expect(await numbersText()).toBe("ASN-GEM-20107–20156"));
    expect(posts(calls, "/api/v1/asn/preview").map((c) => body(c).series)).toEqual([MINE, SHARED]);
    // The numbers choice follows the series: where "Only continue" would start.
    expect(screen.getByRole("radio", { name: /Only continue after the highest number/ }).closest("label")).toHaveTextContent("Starts at ASN-GEM-20107");
  });

  it("a connection without series shows Add a series first", async () => {
    await openJob({ connections: [connection({ series_count: 0 })], series: { [DEFAULT]: [] } });
    expect(await screen.findByText("Add a series first")).toBeVisible();
    expect(screen.getByRole("link", { name: "Add a series in Settings" })).toHaveAttribute("href", "/settings/integrations/paperless/connection");
    expect(screen.queryByRole("button", { name: START })).toBeNull();
  });

  it("a series of the second connection is listed with that connection's own prefix", async () => {
    await openJob({
      connections: [connection({ series_count: 1 }), connection({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1 })],
      series: { [DEFAULT]: [seriesRow()], [SECOND]: [seriesRow({ id: INVOICES, name: "Invoices", padding: 6, range_from: 1, range_to: 99999 })] },
      summaries: { [DEFAULT]: [summary(MINE)], [SECOND]: [summary(INVOICES, { next_free: 812, gaps: 0, highest: 811 })] },
    });
    const invoices = (await screen.findByRole("radio", { name: /Invoices/ })).closest("label")!;
    await waitFor(() => expect(invoices).toHaveTextContent("next free BIZ000812"));
    expect(invoices).toHaveTextContent("Business Paperless");
  });
});

describe("the sheet, the numbers and the printer", () => {
  it("the preview names the numbers and where the job ends", async () => {
    await openJob();
    expect(await numbersText()).toBe("ASN00107, 00112, 00118–00121, then from 00461");
    const line = await main().findByText(/50 labels · 6 gaps filled, 44 new, from ASN00461 to ASN00504/);
    expect(line.parentElement).toHaveTextContent("numbers checked live just now");
    // The age changes by itself: it stays out of the live region, or a screen reader reads the whole line again every minute.
    expect(line).toHaveAttribute("role", "status");
    expect(line).not.toHaveTextContent("checked live");
    expect(await ready()).toHaveAccessibleName("Print 50 labels onto a new sheet");
  });

  it("only the words 'then from' are quiet: the number that ends the list keeps the weight of the other numbers and never breaks from its words", async () => {
    await openJob();
    const group = await main().findByLabelText("Numbers that will be printed");
    const word = group.querySelector('[data-part="word"]')!;
    const open = group.querySelector('[data-part="open"]')!;
    expect(word).toHaveTextContent("then from");
    expect(open).toHaveTextContent(/^00461$/);
    // The number is its own element, not part of the quiet words, and the pair is one unbreakable unit.
    expect(word.contains(open)).toBe(false);
    expect(open.parentElement).toBe(word.parentElement);
    expect(open.parentElement!.className).toContain("whitespace-nowrap");
    // Quiet words are sans and regular; the numbers are mono and bold, with or without a gap colour.
    expect(word.className).toContain("font-sans");
    expect(open.className).toContain("font-bold");
    expect(open.className).not.toContain("text-ink-2");
    // Gap numbers (the runs) are green, the open end is not.
    expect([...group.querySelectorAll('[data-part="gap"]')].map((el) => el.textContent)).toEqual(["ASN00107", "00112", "00118–00121"]);
    expect([...group.querySelectorAll('[data-part="gap"]')].every((el) => el.className.includes("text-ok"))).toBe(true);
    expect(open.className).not.toContain("text-ok");
  });

  it("the preview text is built in the frontend and the API answer holds no sentence", async () => {
    // The answer carries typed fields only; a stray sentence in it is never shown.
    await openJob({ preview: { ...preview(), text: "SENTENCE FROM THE HUB", summary: "ASN1, ASN2" } });
    expect(await numbersText()).toBe("ASN00107, 00112, 00118–00121, then from 00461");
    expect(screen.queryByText(/SENTENCE FROM THE HUB/)).toBeNull();
    const asked = readFileSync(resolve(__dirname, "text.ts"), "utf8");
    expect(asked).not.toMatch(/\.split\(|\.match\(|RegExp|\.replace\(\s*\//);
  });

  it("the preview names the numbers in German too", async () => {
    await openJob({}, "de");
    expect(await main().findByLabelText("Nummern, die gedruckt werden")).toHaveTextContent("ASN00107, 00112, 00118–00121, dann ab 00461");
  });

  it("one label and zero numbers read right", async () => {
    await openJob({ preview: preview({ count: 1, ends_at: 461, free: free([], 461), numbers: [461] }) });
    expect(await numbersText()).toBe("ASN00461");
  });

  it("use up lists only started ASN sheets of the chosen type", async () => {
    const { calls } = await openJob({
      sheets: [startedSheet(), startedSheet({ id: "5e1f0000-0000-4000-8000-0000000000a2", code: "L4731REV-0003", free_cells: 123 })],
      // The hub's preview of the use-up job: exactly the 40 free cells of the first sheet.
      preview: preview({ count: 40, ends_at: 500, free: free([], 461), numbers: Array.from({ length: 40 }, (_, i) => 461 + i) }),
    });
    await userEvent.click(await screen.findByRole("radio", { name: /Use up a started sheet/ }));
    const list = await screen.findByRole("radiogroup", { name: "Started sheets" });
    expect(within(list).getAllByRole("radio")).toHaveLength(2);
    expect(list).toHaveTextContent("L4731REV-0004");
    expect(list).toHaveTextContent("40 free cells of 189");
    // The question is for the chosen type only; the list is what the hub answers (it holds ASN sheets and nothing else).
    expect(calls.filter((c) => c.path === "/api/v1/asn/sheets").every((c) => new URLSearchParams(c.search).get("type") === "L4731REV")).toBe(true);
    expect(await ready()).toHaveAccessibleName("Print 40 labels onto L4731REV-0004");
  });

  it("says what printing does with the numbers in the words of before the press, and ties that to the button", async () => {
    await openJob();
    const button = await ready();
    // Nothing is held yet: the sentence speaks of what printing will do.
    await waitFor(() => expect(button).toHaveAccessibleDescription(/^Printing holds these numbers for the job\./));
  });

  it("starts with the type of the ASN sheet used last, not with the first type of the list", async () => {
    const other = { ...SHEET_TYPE, key: "A-FIRST", product_codes: ["A-FIRST"], allow_qr: true };
    await openJob({
      types: [other, L4731],
      extra: { "GET /api/v1/sheets": [sheetSummary("L4731-0004", { asn: true, type_key: "L4731REV", used: 149, free: 40, total: 189 })] },
    });
    await waitFor(() => expect(screen.getByRole("button", { name: /Sheet type/ })).toHaveTextContent("25.4 mm × 10 mm"));
  });

  it("a sheet type that cannot carry a QR code is not offered", async () => {
    await openJob();
    await userEvent.click(await screen.findByRole("button", { name: /Sheet type/ }));
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(1);
    expect(options[0]).toHaveTextContent("L4731REV");
    expect(options[0]).toHaveTextContent("25.4 mm × 10 mm");
    expect(options[0]).toHaveTextContent("189 per sheet");
  });

  it("a new sheet holds one label less than its cells, and the count is held to that", async () => {
    const { calls } = await openJob();
    await userEvent.click(await screen.findByRole("radio", { name: "Complete sheet (188)" }));
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview").some((c) => body(c).complete === true)).toBe(true));
    await userEvent.click(screen.getByRole("radio", { name: "Partly" }));
    const field = screen.getByRole("textbox", { name: "How many labels" });
    await userEvent.clear(field);
    await userEvent.type(field, "189");
    expect(field).toBeInvalid();
    expect(field).toHaveAccessibleDescription("Enter a whole number from 1 to 188.");
    expect(await start()).toBeDisabled();
  });

  it("printer list shows page printers only", async () => {
    await openJob({ extra: { "GET /api/v1/printers": [PRINTER_A, PAGE_PRINTER] } });
    await userEvent.click(await screen.findByRole("button", { name: /Page printer/ }));
    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([PAGE_PRINTER.name]);
  });

  it("the prefix, marker and padding are read-only with a link to Settings", async () => {
    await openJob();
    const format = (await screen.findByText("Format")).nextElementSibling as HTMLElement;
    expect(format).toHaveTextContent("ASN + number, 5 digits (ASN00001)");
    expect(within(format).getByRole("link", { name: "Change in Settings" })).toHaveAttribute("href", "/settings/integrations/paperless/connection");
  });
});

/** What the sheet panel must never ask for: a count of an impossible sheet, or Start for a job nobody can print. */
function expectNoImpossibleAsk() {
  expect(screen.queryByText(/Enter a whole number from 1 to 0/)).toBeNull();
  expect(screen.queryByRole("radio", { name: /Complete sheet \(0\)/ })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "How many labels" })).toBeNull();
  expect(screen.queryByRole("button", { name: START })).toBeNull();
}

describe("the sheet types are loading, failed or really none", () => {
  it("while the sheet types are still being read, the panel says so and asks for nothing", async () => {
    let release: (value: unknown) => void = () => {};
    const slow = new Promise((done) => (release = done));
    await openJob({ extra: { "GET /api/v1/sheet-types": () => slow } });
    expect(await screen.findByText("Reading the sheet types…")).toBeVisible();
    expect(screen.queryByText("No sheet type can carry a QR code")).toBeNull();
    expectNoImpossibleAsk();
    expect(screen.getByRole("button", { name: "Print labels" })).toBeDisabled();
    release([L4731]);
    expect(await screen.findByRole("button", { name: /Sheet type/ })).toHaveTextContent("25.4 mm × 10 mm");
    expect(await screen.findByRole("textbox", { name: "How many labels" })).toBeVisible();
    expect(screen.queryByText("Reading the sheet types…")).toBeNull();
  });

  it("a failed read says it could not be read and offers Try again, which asks again", async () => {
    let answers = 0;
    await openJob({
      extra: { "GET /api/v1/sheet-types": () => (++answers === 1 ? asnError(403, "insufficient_scope", "no") : [L4731]) },
    });
    expect(await screen.findByText("The sheet types could not be read.")).toBeVisible();
    expect(screen.queryByText("No sheet type can carry a QR code")).toBeNull();
    expectNoImpossibleAsk();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: /Sheet type/ })).toBeVisible();
    expect(answers).toBe(2);
  });

  it("really no usable sheet type says so, links to the sheet archive and asks for nothing", async () => {
    await openJob({ types: [TAPE_LIKE] });
    expect(await screen.findByText("No sheet type can carry a QR code")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the sheet archive" })).toHaveAttribute("href", "/sheets/archive");
    expect(screen.queryByText("The sheet types could not be read.")).toBeNull();
    expect(screen.queryByText("Reading the sheet types…")).toBeNull();
    expectNoImpossibleAsk();
  });

  it("counter-test: with a usable type the panel asks for the count and offers Start as before", async () => {
    await openJob();
    expect(await screen.findByRole("textbox", { name: "How many labels" })).toBeVisible();
    expect(await start()).toBeVisible();
    expect(screen.queryByText("No sheet type can carry a QR code")).toBeNull();
  });
});

describe("Paperless down", () => {
  it("Paperless down shows the calm message and disables Start", async () => {
    await openJob({ preview: undefined, extra: { "POST /api/v1/asn/preview": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.") } });
    expect(await screen.findByText(/^Free numbers are always checked live against Paperless, so nothing can be printed right now\. Nothing was reserved\./)).toBeVisible();
    expect(screen.getByText(/the print button comes back by itself\.$/)).toBeVisible();
    // With no numbers on the page there is nothing that "these numbers" could mean, and nothing is held.
    expect(screen.queryByText(/holds these numbers/)).toBeNull();
    expect(screen.getAllByText("Paperless did not answer.").length).toBeGreaterThan(0);
    expect(await start()).toBeDisabled();
    expect(await screen.findByText("Not available while Paperless does not answer.")).toBeVisible();
  });

  it("a connection that was found not reachable keeps Start off while Paperless does not answer", async () => {
    await openJob({ connections: [connection({ state: "not_reachable" })], preview: undefined, extra: { "POST /api/v1/asn/preview": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.") } });
    expect(await screen.findByText("Not reachable")).toBeVisible();
    expect(await start()).toBeDisabled();
  });

  it("a probe state that is a minute old does not keep Start off when Paperless answers again", async () => {
    await openJob({ connections: [connection({ state: "not_reachable" })] });
    expect(await ready()).toBeEnabled();
  });

  it("the job page never reads last_known", async () => {
    // The numbers route answers 502 with last known numbers: the job page neither asks for it nor shows a number from it.
    const known = { read_at: "2026-12-13T13:58:00Z", numbers: numbers({ stale: [stale(99999, 1)] }) };
    const { calls } = await openJob({
      preview: undefined,
      numbers: undefined,
      extra: {
        "POST /api/v1/asn/preview": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.", { last_known: known }),
        "GET /api/v1/asn/numbers": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.", { last_known: known }),
      },
    });
    expect(await start()).toBeDisabled();
    expect(await screen.findByText("Not available while Paperless does not answer.")).toBeVisible();
    expect(calls.some((c) => c.path === "/api/v1/asn/numbers")).toBe(false);
    expect(screen.queryByText(/99999/)).toBeNull();
    expect(screen.queryByText(/last check|not live/i)).toBeNull();
    // And no function of the job page reads it either: a guard on the source, which cannot tell a comment from code (it is
    // here because no behaviour of the page can show that something is never read).
    const dir = resolve(__dirname);
    for (const name of ["AsnJobPage.tsx", "PrefixRows.tsx", "NumbersLine.tsx", "SeriesPicker.tsx", "entries.ts", "job.ts"]) {
      expect(readFileSync(resolve(dir, name), "utf8"), `${name} must not read last_known`).not.toMatch(/last_?known/i);
    }
    expect(readdirSync(dir).includes("AsnJobPage.tsx")).toBe(true);
  });

  it("the state checking shows a calm text, is not an error and is asked again until it changes", async () => {
    let asked = 0;
    const { calls } = await openJob({
      connections: [connection({ state: "checking" })],
      extra: {
        "GET /api/v1/asn/connections": () => {
          asked += 1;
          return [connection({ state: asked === 1 ? "checking" : "connected" })];
        },
      },
    });
    expect(await screen.findByText("Checking the connection")).toBeVisible();
    expect(screen.queryByText("Not reachable")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    // The series is not disabled for it, and the page does not wait on it.
    expect(await screen.findByRole("radio", { name: /Mine/ })).toBeEnabled();
    expect(await screen.findByText("Connected", undefined, { timeout: 6000 })).toBeVisible();
    expect(asked).toBeGreaterThan(1);
    expect(calls.filter((c) => c.path === "/api/v1/asn/connections").length).toBe(asked);
  });
});

describe("the prefix", () => {
  it("shows the badge of a prefix that matches, with its age", async () => {
    // The clock stands still, so no minute can pass between the setup and the assertion.
    // The age is counted from the start of the current minute, so the clock stands exactly there.
    const now = Math.floor(Date.now() / 60_000) * 60_000;
    const clock = vi.spyOn(Date, "now").mockReturnValue(now);
    await openJob({ prefix: match({ checked_at: new Date(now - 120_000).toISOString() }) });
    expect(await screen.findByText("Matches Paperless")).toBeVisible();
    expect(screen.getByText(/checked 2 min ago/)).toBeVisible();
    clock.mockRestore();
  });

  it("prefix badge states cannot be checked and the confirmation dialog stores the confirmation", async () => {
    let confirmed = false;
    const { calls } = await openJob({
      extra: {
        [`GET /api/v1/asn/connections/${DEFAULT}/prefix-check`]: () => match({ state: "cannot_be_checked", expected: null, confirmed }),
        [`POST /api/v1/asn/connections/${DEFAULT}/prefix-confirmation`]: () => {
          confirmed = true;
          return match({ state: "cannot_be_checked", expected: null, confirmed: true });
        },
      },
    });
    expect(await screen.findByText("Cannot be checked")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Confirm the prefix…" }));
    const dialog = await screen.findByRole("dialog", { name: "Confirm the barcode prefix" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, the prefix is ASN" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The confirmation belongs to the connection and may be another person's: the badge claims nothing about who reads it.
    expect(await screen.findByText("Confirmed")).toBeVisible();
    expect(screen.queryByText(/by you/)).toBeNull();
    // The prefix it showed goes with the confirmation, so a prefix that changed meanwhile is refused.
    expect(body(posts(calls, `/api/v1/asn/connections/${DEFAULT}/prefix-confirmation`)[0])).toEqual({ prefix: "ASN" });
  });

  it("Start is refused with asn_prefix_unconfirmed until the prefix is confirmed", async () => {
    let confirmed = false;
    let accepted = 0;
    const { calls } = await openJob({
      extra: {
        // The page believes the prefix is fine (a check that was read before the confirmation was lost), the hub says it is not.
        [`POST /api/v1/asn/connections/${DEFAULT}/prefix-confirmation`]: () => {
          confirmed = true;
          return match({ state: "cannot_be_checked", expected: null, confirmed: true });
        },
        "POST /api/v1/asn/jobs": () => {
          if (!confirmed) return asnError(409, "asn_prefix_unconfirmed", "Paperless does not tell its barcode prefix.");
          accepted += 1;
          return jobOut();
        },
      },
    });
    await userEvent.click(await ready());
    // The refusal says what is missing, and the dialog that stores the confirmation opens.
    expect(await screen.findByText(/Paperless does not tell its barcode prefix\. Confirm that the prefix/)).toBeVisible();
    const dialog = await screen.findByRole("dialog", { name: "Confirm the barcode prefix" });
    expect(accepted).toBe(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, the prefix is ASN" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(await ready());
    expect(await screen.findByText("Sent to the print queue")).toBeVisible();
    expect(accepted).toBe(1);
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(2);
  });

  it("a prefix that cannot be checked and is not confirmed asks before the first request", async () => {
    const { calls } = await openJob({ prefix: match({ state: "cannot_be_checked", expected: null }) });
    await userEvent.click(await ready());
    expect(await screen.findByRole("dialog", { name: "Confirm the barcode prefix" })).toBeVisible();
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(0);
  });

  it("a prefix that does not match stops Start and says what Paperless expects", async () => {
    await openJob({ prefix: match({ state: "mismatch", expected: "DOC", mismatch_kind: "different" }) });
    expect(await screen.findByText("Does not match Paperless")).toBeVisible();
    expect(screen.getByText(/Paperless expects DOC, but the labels of this connection start with ASN/)).toBeVisible();
    // Only with the numbers on screen does "Start is off" say something about the prefix: before, it is off anyway.
    await numbersText();
    expect(await start()).toBeDisabled();
  });

  it("a prefix Labelyard cannot print is said apart", async () => {
    await openJob({ prefix: match({ state: "mismatch", expected: null, mismatch_kind: "not_writable" }) });
    expect(await screen.findByText(/Paperless reads a prefix that Labelyard cannot print/)).toBeVisible();
    await numbersText();
    expect(await start()).toBeDisabled();
  });

  /** A Paperless whose prefix is wrong on the first look and right on every later one, as after a repair there. */
  const repaired = () => {
    let asked = 0;
    return {
      extra: {
        [`GET /api/v1/asn/connections/${DEFAULT}/prefix-check`]: () =>
          ++asked === 1 ? match({ state: "mismatch", expected: null, mismatch_kind: "not_writable" }) : match(),
      },
    };
  };
  const prefixReads = (calls: { path: string }[]) => calls.filter((c) => c.path.endsWith("/prefix-check")).length;

  it("a mismatch is checked again when the tab comes back, and Start follows without a reload", async () => {
    const { calls } = await openJob(repaired());
    expect(await screen.findByText("Does not match Paperless")).toBeVisible();
    await act(async () => void window.dispatchEvent(new Event("visibilitychange")));
    expect(await screen.findByText("Matches Paperless")).toBeVisible();
    expect(await ready()).toBeEnabled();
    expect(prefixReads(calls)).toBe(2);
  });

  it("a mismatch offers Check again", async () => {
    const { calls } = await openJob(repaired());
    expect(await screen.findByText("Does not match Paperless")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(await screen.findByText("Matches Paperless")).toBeVisible();
    expect(await ready()).toBeEnabled();
    expect(prefixReads(calls)).toBe(2);
  });

  it("a mismatch is checked again when the person leaves the page and comes back to it", async () => {
    const { calls, router } = await openJob(repaired());
    expect(await screen.findByText("Does not match Paperless")).toBeVisible();
    await act(() => router.navigate({ to: "/asn" }));
    await act(() => router.navigate({ to: "/asn/print" }));
    expect(await screen.findByText("Matches Paperless")).toBeVisible();
    expect(prefixReads(calls)).toBe(2);
  });

  it("a prefix that matched is not read again when the tab comes back", async () => {
    const { calls } = await openJob();
    expect(await screen.findByText("Matches Paperless")).toBeVisible();
    await act(async () => void window.dispatchEvent(new Event("visibilitychange")));
    await ready();
    expect(prefixReads(calls)).toBe(1);
  });
});

describe("warnings of the connection leave Start alone", () => {
  it("a connection whose address_shared is true shows the warning and Start stays enabled", async () => {
    await openJob({ connections: [connection({ address_shared: true })] });
    expect(await screen.findByText("Another connection points to the same Paperless")).toBeVisible();
    expect(await ready()).toBeEnabled();
  });

  it.each([
    ["hidden_documents", "This token does not see every document"],
    ["unverified", "It is not known whether this token sees every document"],
  ] as const)("a visibility of %s warns and Start stays enabled", async (visibility, title) => {
    await openJob({ connections: [connection({ visibility })] });
    expect(await screen.findByText(title)).toBeVisible();
    expect(await ready()).toBeEnabled();
  });
});

describe("starting the job", () => {
  it("sends the numbers of the preview, in order, with the choices", async () => {
    const { calls } = await openJob();
    await userEvent.click(await ready());
    expect(await screen.findByText("Sent to the print queue")).toBeVisible();
    const sent = body(posts(calls, "/api/v1/asn/jobs")[0]);
    expect(sent).toMatchObject({ connection: DEFAULT, series: MINE, sheet_type: "L4731REV", mode: "new", number_mode: "fill_gaps", complete: false, count: 50, sheet_id: null });
    expect(sent.previewed).toEqual(preview().numbers);
  });

  it("a double click sends one job", async () => {
    let release: (value: unknown) => void = () => {};
    const gate = new Promise((r) => (release = r));
    const { calls } = await openJob({ extra: { "POST /api/v1/asn/jobs": async () => (await gate, jobOut()) } });
    const button = await ready();
    await userEvent.dblClick(button);
    await userEvent.click(button);
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    expect(button).toBeDisabled();
    release(null);
    expect(await screen.findByText("Sent to the print queue")).toBeVisible();
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
  });

  it("after a job Start waits for a preview that was read after it", async () => {
    const { calls } = await openJob();
    await userEvent.click(await ready());
    await screen.findByText("Sent to the print queue");
    // The numbers changed with the job: a press before the new preview is there would send the old list.
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview").length).toBeGreaterThan(1));
    const button = await ready();
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    expect(button).toBeEnabled();
  });

  it("a slow answer says so and does not start a second job", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let release: (value: unknown) => void = () => {};
      const gate = new Promise((r) => (release = r));
      const { calls } = await openJob({ extra: { "POST /api/v1/asn/jobs": async () => (await gate, jobOut()) } });
      await userEvent.click(await ready(), { advanceTimers: vi.advanceTimersByTime });
      await vi.advanceTimersByTimeAsync(7000);
      // No button is called "Start": the text speaks of the button the person pressed.
      expect(await screen.findByText(/Do not press the button again/)).toBeVisible();
      expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
      release(null);
    } finally {
      vi.useRealTimers();
    }
  });

  it("a lost answer says the job may exist, links to the jobs page and never resends by itself", async () => {
    const { calls } = await openJob({ extra: { "POST /api/v1/asn/jobs": () => Promise.reject(new TypeError("network down")) } });
    await userEvent.click(await ready());
    const note = await screen.findByRole("alert");
    expect(note).toHaveTextContent("The hub may have started the job");
    expect(within(note).getByRole("link", { name: "Open Jobs" })).toHaveAttribute("href", "/jobs");
    // Nothing is resent, however long the page waits: a press asks first, and without a yes nothing goes (AsnLostAnswer.test.tsx).
    await userEvent.click(await start());
    expect(await screen.findByRole("alertdialog")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Do not print" }));
    await new Promise((r) => setTimeout(r, 300));
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    // The person looks and says what happened; the warning goes only then.
    await userEvent.click(within(note).getByRole("button", { name: "Nothing was started" }));
    await waitFor(() => expect(screen.queryByText("No answer came back.")).toBeNull());
  });

  it("an error of the hub that says nothing of the job is treated as a lost answer", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(500, "internal_error", "boom") } });
    await userEvent.click(await ready());
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    await userEvent.click(await start());
    expect(await screen.findByRole("alertdialog")).toBeVisible();
  });

  it("Paperless not answering at Start leaves the job unstarted and Start usable", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.") } });
    await userEvent.click(await ready());
    expect(await screen.findByText("The job was not started")).toBeVisible();
    expect(screen.queryByText("No answer came back.")).toBeNull();
  });

  it("Paperless not set up at Start is a refusal, not a lost answer", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(503, "integration_not_configured", "Paperless is not configured.") } });
    await userEvent.click(await ready());
    expect(await screen.findByText(/Paperless is not set up\./)).toBeVisible();
    expect(screen.queryByText("No answer came back.")).toBeNull();
  });

  it("hub_stopping is a refusal: the job was not started, the text says so, and Start stays usable", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(503, "hub_stopping", "stopping") } });
    await userEvent.click(await ready());
    expect(await screen.findByText(/The hub is restarting and takes no new print/)).toBeVisible();
    expect(screen.queryByText("No answer came back.")).toBeNull();
  });

  it("a code only the newer hub knows is shown with the server message, not hidden", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(409, "asn_brand_new_code", "The server says why.") } });
    await userEvent.click(await ready());
    expect(await screen.findByText(/The server says why\. \(asn_brand_new_code\)/)).toBeVisible();
  });

  it("a stale preview (409 asn_preview_stale) replaces the shown numbers with the fresh preview and asks again", async () => {
    let jobs = 0;
    const fresh = preview({ free: free([[112, 112]], 461), count: 50, ends_at: 506, numbers: [112, ...Array.from({ length: 49 }, (_, i) => 461 + i)] });
    const { calls } = await openJob({
      extra: {
        "POST /api/v1/asn/jobs": () => {
          jobs += 1;
          return jobs === 1 ? asnError(409, "asn_preview_stale", "stale", { preview: fresh }) : jobOut();
        },
      },
    });
    expect(await numbersText()).toBe("ASN00107, 00112, 00118–00121, then from 00461");
    await userEvent.click(await ready());
    expect(await screen.findByText("The numbers changed")).toBeVisible();
    await waitFor(async () => expect(await numbersText()).toBe("ASN00112, then from 00461"));
    // It asks the person again: no second job went out by itself.
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    await userEvent.click(await ready());
    await screen.findByText("Sent to the print queue");
    // The second job carries the numbers of the fresh list.
    expect(body(posts(calls, "/api/v1/asn/jobs")[1]).previewed).toEqual(fresh.numbers);
  });

  it("a code the page does not know is shown with the server's message and the code", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(409, "asn_something_new", "A brand new refusal.") } });
    await userEvent.click(await ready());
    expect(await screen.findByText("A brand new refusal. (asn_something_new)")).toBeVisible();
  });

  it("asn_count_above_room: the count field says how many fit and offers that number", async () => {
    const { calls } = await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(422, "asn_count_above_room", "too many", { field: "count", room: 120 }) } });
    await userEvent.click(await ready());
    const field = await screen.findByRole("textbox", { name: "How many labels" });
    await waitFor(() => expect(field).toBeInvalid());
    expect(field).toHaveAccessibleDescription(/Only 120 labels fit on this sheet\./);
    await userEvent.click(screen.getByRole("button", { name: "Use 120" }));
    expect(field).toHaveValue("120");
    expect(field).toBeValid();
    expect(screen.queryByRole("button", { name: "Use 120" })).toBeNull();
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview").some((c) => body(c).count === 120)).toBe(true));
  });

  it("a refusal stands above the form while Start is at the bottom, so the page scrolls it into view", async () => {
    const scrolled: Element[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this);
    };
    try {
      await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(409, "asn_something_new", "A brand new refusal.") } });
      await userEvent.click(await ready());
      const alert = await screen.findByText("A brand new refusal. (asn_something_new)");
      await waitFor(() => expect(scrolled.some((el) => el.contains(alert))).toBe(true));
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it("asn_count_above_room scrolls the count field, where the way out stands, into view", async () => {
    const scrolled: Element[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this);
    };
    try {
      await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(422, "asn_count_above_room", "too many", { field: "count", room: 120 }) } });
      await userEvent.click(await ready());
      const field = await screen.findByRole("textbox", { name: "How many labels" });
      await waitFor(() => expect(scrolled.some((el) => el.contains(field))).toBe(true));
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it("counter-test: a refusal without a room offers no number", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(422, "asn_count_above_room", "too many") } });
    await userEvent.click(await ready());
    expect(await screen.findByText(/This sheet cannot take that many labels/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Use \d+$/ })).toBeNull();
  });

  it("takes the texts of the job's refusals from the shared table", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(422, "asn_series_short", "short") } });
    await userEvent.click(await ready());
    expect(await screen.findByText(/This series has fewer free numbers left than this job needs/)).toBeVisible();
  });
});

describe("a read that failed is not a read that found nothing", () => {
  const failed = () => asnError(500, "internal_error", "boom");
  const never = () => new Promise(() => {});
  const useUp = () => screen.findByRole("radio", { name: /Use up a started sheet/ });

  it("the preview that cannot be read again keeps its numbers on screen, with the error beside them, while Start stays on", async () => {
    let broken = false;
    await openJob({ extra: { "POST /api/v1/asn/preview": () => (broken ? asnError(409, "asn_brand_new_code", "The server says why.") : preview()) } });
    const shown = await numbersText();
    broken = true;
    const real = Date.now.bind(Date);
    const clock = vi.spyOn(Date, "now").mockImplementation(() => real() + 600_000);
    await act(async () => void window.dispatchEvent(new Event("visibilitychange")));
    expect(await main().findByText(/The server says why\./)).toBeVisible();
    // What a press sends is still on screen.
    expect(await numbersText()).toBe(shown);
    expect(await start()).toBeEnabled();
    clock.mockRestore();
  });

  it("started sheets that are still being read are not called absent", async () => {
    await openJob({ extra: { "GET /api/v1/asn/sheets": never } });
    expect((await useUp()).closest("label")).toHaveTextContent("Looking for started sheets…");
    expect(screen.queryByText(/There is no started ASN sheet/)).toBeNull();
  });

  it("started sheets that could not be read say so and can be read again", async () => {
    let broken = true;
    await openJob({ extra: { "GET /api/v1/asn/sheets": () => (broken ? failed() : [startedSheet()]) } });
    // A 5xx is asked twice more, with pauses of one and two seconds, before the page calls it failed.
    expect(await screen.findByText("The started sheets could not be read.", undefined, { timeout: 12_000 })).toBeVisible();
    expect(screen.queryByText(/There is no started ASN sheet/)).toBeNull();
    broken = false;
    await userEvent.click(screen.getByRole("button", { name: "Read the sheets again" }));
    await waitFor(async () => expect(await useUp()).toBeEnabled());
    expect(screen.queryByText("The started sheets could not be read.")).toBeNull();
  });

  it("printers that are still being read are not called missing", async () => {
    await openJob({ extra: { "GET /api/v1/printers": never } });
    expect(await screen.findByRole("button", { name: /Page printer/ })).toHaveTextContent("Reading the printers…");
    expect(screen.queryByText("No page printer is enabled")).toBeNull();
    // The count is filled in: the preview must not ask for it when it is the printer that is missing.
    // The sheet types arrive on their own: until then the panel waits for those.
    expect(await screen.findByText("The numbers appear as soon as there is a page printer to print on.")).toBeVisible();
    expect(screen.queryByText("Choose how many labels to print to see their numbers.")).toBeNull();
  });

  it("printers that could not be read say so and can be read again", async () => {
    let broken = true;
    await openJob({ extra: { "GET /api/v1/printers": () => (broken ? failed() : [PAGE_PRINTER]) } });
    expect(await screen.findByText("The printers could not be read.", undefined, { timeout: 12_000 })).toBeVisible();
    expect(screen.queryByText("No page printer is enabled")).toBeNull();
    broken = false;
    await userEvent.click(screen.getByRole("button", { name: "Read the printers again" }));
    expect(await ready()).toBeEnabled();
    expect(screen.queryByText("The printers could not be read.")).toBeNull();
  });
});

describe("the note of a refused job belongs to the choice it was made on", () => {
  const refused = { "POST /api/v1/asn/jobs": () => asnError(422, "asn_count_above_room", "too many", { field: "count", room: 120 }) };
  async function refuse(o: RouteOptions) {
    await openJob(o);
    await userEvent.click(await ready());
    expect(await screen.findByText("The job was not started")).toBeVisible();
    expect(screen.getByRole("button", { name: "Use 120" })).toBeVisible();
  }
  const cases: [string, RouteOptions, () => Promise<void>][] = [
    ["series", TWO_SERIES, async () => void (await userEvent.click(screen.getByRole("radio", { name: /Shared/ })))],
    ["numbering", {}, async () => void (await userEvent.click(screen.getByRole("radio", { name: /Only continue after the highest number/ })))],
    ["count", {}, async () => void (await userEvent.type(screen.getByRole("textbox", { name: "How many labels" }), "1"))],
    [
      "how much of the sheet",
      {},
      async () => {
        await userEvent.click(screen.getByRole("radio", { name: "Complete sheet (188)" }));
        await userEvent.click(screen.getByRole("radio", { name: "Partly" }));
      },
    ],
    ["which sheet", { sheets: [startedSheet()] }, async () => void (await userEvent.click(screen.getByRole("radio", { name: /Use up a started sheet/ })))],
  ];

  it.each(cases)("another %s takes the note and the offered count away", async (_name, options, change) => {
    await refuse({ ...options, extra: { ...options.extra, ...refused } });
    await change();
    expect(screen.queryByText("The job was not started")).toBeNull();
    expect(screen.queryByRole("button", { name: "Use 120" })).toBeNull();
  });
});

describe("the page in German", () => {
  it("is written in the du form", async () => {
    await openJob(TWO_SERIES, "de");
    expect(await screen.findByRole("heading", { name: "Serie" })).toBeVisible();
    expect(await screen.findByRole("radio", { name: /Lücken füllen/ })).toBeVisible();
    expect(screen.getAllByText(/Wähle das, wenn die Lücken nicht gewollt sind/).length).toBeGreaterThan(0);
    expect(await screen.findByRole("button", { name: /^50 Etiketten auf einen neuen Bogen drucken$/ })).toBeVisible();
  });
});

