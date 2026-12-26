// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { INTEGRATION_APPS } from "../settings/integrations/apps";
import { mockApi, settingsList, KEY_ADMIN } from "../test-api";
import {
  asnError,
  asnRoutes,
  ASN_INFO,
  connection,
  DEFAULT,
  free,
  INVOICES,
  MINE,
  numbers,
  SECOND,
  seriesRow,
  SHARED,
  stale,
  summary,
  type RouteOptions,
} from "./testkit";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });
afterEach(() => vi.unstubAllGlobals());

async function openNumbers(o: RouteOptions = {}, language: "en" | "de" = "en", path = "/asn") {
  const mocked = mockApi(asnRoutes(o));
  const app = await renderApp({ path, info: ASN_INFO, language });
  return { ...mocked, ...app };
}
const page = () => within(screen.getByRole("main"));
const tiles = async (name = "The sets of numbers") => within(await page().findByRole("list", { name }));
const posts = (calls: { method: string; path: string; body?: string | undefined }[], suffix: string) => calls.filter((c) => c.method === "POST" && c.path.endsWith(suffix));

describe("the numbers page", () => {
  it("shows the three sets as tiles, the number line and the lost numbers", async () => {
    await openNumbers();
    const list = await tiles();
    const [assigned, printed, freeTile] = list.getAllByRole("listitem");
    expect(assigned).toHaveTextContent("237");
    expect(assigned).toHaveTextContent("Assigned · in Paperless, checked just now");
    expect(printed).toHaveTextContent("215");
    expect(printed).toHaveTextContent("Printed, not yet scanned · on 2 sheets");
    expect(freeTile).toHaveTextContent("6 + open end");
    expect(freeTile).toHaveTextContent("00107, 00112, 00118–00121, and everything from 00461");
    expect(page().getByRole("img", { name: "Number line 1 to 460: 237 assigned, 215 printed not yet scanned, 6 free gaps, 2 lost" })).toBeVisible();
    expect(page().getByText("Numbers 1 to 460, highest number so far. Everything from 461 to 9,999 is free.")).toBeVisible();
    const lost = page().getByRole("heading", { name: "Lost" }).closest("section")!;
    expect(lost).toHaveTextContent("2 numbers: ASN00056, ASN00090. They never appear in a later job.");
  });

  it("an empty series reads right: the two sentences under the heading are apart, and nothing is left open", async () => {
    await openNumbers({
      numbers: numbers({
        counts: { assigned: 0, printed: 0, printed_sheets: 0, lost: 0, free: 9999, gaps: 0 },
        free: free([], 1),
        highest: null,
        lost_numbers: [],
        stale: [],
        stale_total: 0,
      }),
    });
    const note = await page().findByText(/No printed number waits longer than this\./);
    expect(note.textContent).toBe("No printed number waits longer than this. The limit is 14 days, set under Settings › Integrations › Paperless.");
    expect(page().getByText("No number of 1 to 9,999 is in use yet. Everything in this range is free.")).toBeVisible();
    expect(page().getByText("No number is marked lost.")).toBeVisible();
  });

  it("the free numbers of the tile break between groups, never inside one", async () => {
    await openNumbers();
    const freeTile = (await tiles()).getAllByRole("listitem")[2]!;
    const groups = [...freeTile.querySelectorAll("span.whitespace-nowrap")].map((el) => el.textContent);
    expect(groups).toEqual(["00107", "00112", "00118–00121", "and everything from 00461"]);
  });

  it("reads right with one printed sheet, no gap and no lost number", async () => {
    await openNumbers({
      numbers: numbers({
        counts: { assigned: 1, printed: 1, printed_sheets: 1, lost: 0, free: 9998, gaps: 0 },
        free: free([], 3),
        highest: 2,
        lost_numbers: [],
        stale: [],
        stale_total: 0,
      }),
    });
    const [assigned, printed, freeTile] = (await tiles()).getAllByRole("listitem");
    expect(assigned).toHaveTextContent("1");
    expect(printed).toHaveTextContent("on 1 sheet");
    expect(freeTile).toHaveTextContent("Open end");
    expect(freeTile).toHaveTextContent("everything from 00003");
    expect(page().getByText("No number is marked lost.")).toBeVisible();
    expect(page().getByText(/No printed number waits longer than this\./)).toBeVisible();
  });

  it("shows zero everywhere for an empty series, and a series that is used up as zero free", async () => {
    await openNumbers({
      numbers: numbers({
        counts: { assigned: 0, printed: 0, printed_sheets: 0, lost: 0, free: 0, gaps: 0 },
        exhausted: true,
        free: free([], null),
        highest: null,
        lost_numbers: [],
        stale: [],
        stale_total: 0,
      }),
    });
    const freeTile = (await tiles()).getAllByRole("listitem")[2]!;
    expect(freeTile).toHaveTextContent("0");
    expect(freeTile).toHaveTextContent("no free number left in this range");
    expect(page().getByText(/No number of 1 to 9,999 is in use yet/)).toBeVisible();
  });

  // A series whose highest number is the end of its range: nothing above it can be taken, whatever number follows.
  const AT_THE_END = { highest: 9999, counts: { assigned: 9000, printed: 0, printed_sheets: 0, lost: 0, free: 2, gaps: 2 } };

  it("a series that reaches the end of its range calls no number above it free, with gaps left", async () => {
    await openNumbers({ numbers: numbers({ ...AT_THE_END, free: free([[5, 6]], null) }) });
    const freeTile = (await tiles()).getAllByRole("listitem")[2]!;
    expect(freeTile.querySelector("span")!.textContent).toBe("2");
    expect(freeTile).not.toHaveTextContent("open end");
    expect(page().getByText("Numbers 1 to 9,999, highest number so far. Nothing above it is left in this range.")).toBeVisible();
    expect(page().queryByText(/Everything from 10,000/)).toBeNull();
  });

  it("a used-up series says that nothing is left and names no free number", async () => {
    await openNumbers({ numbers: numbers({ ...AT_THE_END, exhausted: true, counts: { ...AT_THE_END.counts, free: 0, gaps: 0 }, free: free([], null) }) });
    const freeTile = (await tiles()).getAllByRole("listitem")[2]!;
    expect(freeTile.querySelector("span")!.textContent).toBe("0");
    expect(page().getByText("Numbers 1 to 9,999, highest number so far. Nothing above it is left in this range.")).toBeVisible();
    expect(page().queryByText(/Everything from/)).toBeNull();
  });

  it("the open end stops at the end of the range, and the number line starts where the series starts", async () => {
    await openNumbers({
      series: { [DEFAULT]: [seriesRow({ range_from: 20001, range_to: 29999 })] },
      numbers: numbers({ highest: 20460, free: free([], 20461) }),
    });
    expect(await page().findByText("Numbers 20,001 to 20,460, highest number so far. Everything from 20,461 to 29,999 is free.")).toBeVisible();
    expect(page().getByRole("img", { name: /^Number line 20,001 to 20,460:/ })).toBeVisible();
  });

  it("names the one number left at the end of the range, not a span from it to itself", async () => {
    await openNumbers({ numbers: numbers({ highest: 9998, free: free([], 9999) }) });
    expect(await page().findByText("Numbers 1 to 9,998, highest number so far. 9,999 is still free.")).toBeVisible();
    expect(page().queryByText(/Everything from/)).toBeNull();
  });

  it("the number line of an empty series says it is empty instead of counting from 1 to 0", async () => {
    await openNumbers({
      numbers: numbers({ counts: { assigned: 0, printed: 0, printed_sheets: 0, lost: 0, free: 9999, gaps: 0 }, free: free([], 1), highest: null, lost_numbers: [], stale: [], stale_total: 0 }),
    });
    expect(await page().findByRole("img", { name: "Number line 1 to 9,999: no number is in use yet" })).toBeVisible();
  });

  it("writes large values and a long series name without breaking the page", async () => {
    await openNumbers({
      series: { [DEFAULT]: [seriesRow({ name: "A very long name of a series that goes on and on and on and on", range_from: 1, range_to: 4294967295, padding: 10 })] },
      numbers: numbers({
        counts: { assigned: 123456789, printed: 98765432, printed_sheets: 4000, lost: 1, free: 4000000000, gaps: 1234567 },
        highest: 4294967290,
        padding: 10,
        free: free([[4294967200, 4294967202]], 4294967291),
        lost_numbers: [4294967295],
        stale: [],
        stale_total: 0,
      }),
    });
    const [assigned, , freeTile] = (await tiles()).getAllByRole("listitem");
    expect(assigned).toHaveTextContent("123,456,789");
    expect(freeTile).toHaveTextContent("1,234,567 + open end");
    expect(freeTile).toHaveTextContent("4294967200–4294967202, and everything from 4294967291");
    expect(page().getByText(/ASN4294967295/)).toBeVisible();
  });

  it("lists the stale numbers with sheet, cell, date and days, grouped by their sheet", async () => {
    const rows = Array.from({ length: 66 }, (_, i) => stale(246 + i, i + 1));
    await openNumbers({ numbers: numbers({ stale: rows, stale_total: 66 }) });
    expect(await page().findByRole("heading", { name: "Not scanned for 14 days or more" })).toBeVisible();
    expect(page().getByText(/66 numbers from sheet L4731REV-0003\. The limit is 14 days, set under Settings › Integrations › Paperless\./)).toBeVisible();
    // Six rows at first, the rest on request.
    const table = page().getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(1 + 6);
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent("ASN00246L4731REV-0003 · cell 12 Nov 202641 days");
    expect(page().getByText("6 of 66 shown")).toBeVisible();
    await userEvent.click(page().getByRole("button", { name: "Show the 60 other numbers" }));
    expect(within(page().getByRole("table")).getAllByRole("row")).toHaveLength(1 + 66);
    expect(page().getByText("66 of 66 shown")).toBeVisible();
  });

  it("numbers from several sheets are told as such", async () => {
    await openNumbers({ numbers: numbers({ stale: [stale(246, 1), stale(300, 2, { sheet_code: "L4731REV-0002" })], stale_total: 2 }) });
    expect(await page().findByText(/2 numbers from 2 sheets\./)).toBeVisible();
  });

  it("shows a number a person marked as not printed apart, with its reason", async () => {
    await openNumbers({
      numbers: numbers({ stale: [stale(246, 1, { reason: "reported_not_printed", days: 0 }), stale(247, 2)], stale_total: 2 }),
    });
    const apart = (await page().findByRole("heading", { name: "Marked as not printed" })).closest("div")!.parentElement!;
    expect(apart).toHaveTextContent("You marked the cells of these numbers as not printed, but the numbers stay held");
    expect(within(apart).getByRole("table")).toHaveTextContent("ASN00246");
    expect(within(apart).getByRole("table")).not.toHaveTextContent("ASN00247");
    // The ordinary list holds the other one.
    expect(page().getAllByRole("table")[1]).toHaveTextContent("ASN00247");
  });

  it("Mark lost needs no confirmation", async () => {
    let answers = 0;
    const { calls } = await openNumbers({
      extra: {
        [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => {
          answers += 1;
          return { number: 246, cell: 1, changed: true, sheet_code: "L4731REV-0003", state: "lost" };
        },
      },
    });
    await userEvent.click(await page().findByRole("button", { name: "Mark ASN00246 lost" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await page().findByText("ASN00246 is marked lost. Its label is on L4731REV-0003, cell 1.")).toBeVisible();
    expect(answers).toBe(1);
    expect(posts(calls, "/lost")).toHaveLength(1);
    // A plain press: no body, nothing to confirm.
    expect(posts(calls, "/lost")[0]!.body).toBeUndefined();
  });

  it("Release stays disabled until the checkbox is ticked", async () => {
    const { calls } = await openNumbers({
      extra: {
        [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/release`]: () => ({ number: 246, cell: 1, changed: true, sheet_code: "L4731REV-0003", state: "released" }),
      },
    });
    await userEvent.click(await page().findByRole("button", { name: "Release ASN00246" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Release ASN00246?" });
    expect(dialog).toHaveTextContent("Printed on L4731REV-0003, cell 1, on 2 Nov 2026 and never scanned.");
    const release = within(dialog).getByRole("button", { name: "Release" });
    expect(release).toBeDisabled();
    await userEvent.click(release);
    expect(posts(calls, "/release")).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "I have destroyed the old label of ASN00246." }));
    expect(release).toBeEnabled();
    // Unticked again, it is off again.
    await userEvent.click(within(dialog).getByRole("checkbox"));
    expect(release).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("checkbox"));
    await userEvent.click(release);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(JSON.parse(posts(calls, "/release")[0]!.body!)).toEqual({ confirm_label_destroyed: true });
    expect(await page().findByText("ASN00246 is free again. Its label was on L4731REV-0003, cell 1.")).toBeVisible();
  });

  it("Mark lost instead is one press away in the release dialog", async () => {
    const { calls } = await openNumbers({
      extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => ({ number: 246, cell: 1, changed: true, sheet_code: "L4731REV-0003", state: "lost" }) },
    });
    await userEvent.click(await page().findByRole("button", { name: "Release ASN00246" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Mark lost instead" }));
    await waitFor(() => expect(posts(calls, "/lost")).toHaveLength(1));
    expect(posts(calls, "/release")).toHaveLength(0);
  });

  it("a number that Paperless holds by now cannot be released and says why", async () => {
    await openNumbers({
      extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => asnError(409, "asn_number_state_conflict", "state", { state: "seen" }) },
    });
    await userEvent.click(await page().findByRole("button", { name: "Mark ASN00246 lost" }));
    expect(await page().findByText("Paperless has this number now, so it is assigned and can neither be released nor marked lost.")).toBeVisible();
  });

  const reads = (calls: { method: string; path: string }[]) => calls.filter((c) => c.method === "GET" && c.path === "/api/v1/asn/numbers").length;

  it("a refused Mark lost reads the numbers again: the hub closed the number as seen", async () => {
    const { calls } = await openNumbers({
      extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => asnError(409, "asn_number_state_conflict", "state", { state: "seen" }) },
    });
    const before = (await page().findByRole("button", { name: "Mark ASN00246 lost" }), reads(calls));
    await userEvent.click(screen.getByRole("button", { name: "Mark ASN00246 lost" }));
    await waitFor(() => expect(reads(calls)).toBeGreaterThan(before));
  });

  it("a refused Release reads the numbers again too", async () => {
    const { calls } = await openNumbers({
      extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/release`]: () => asnError(409, "asn_number_state_conflict", "state", { state: "seen" }) },
    });
    await userEvent.click(await page().findByRole("button", { name: "Release ASN00246" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("checkbox"));
    const before = reads(calls);
    await userEvent.click(within(dialog).getByRole("button", { name: "Release" }));
    await waitFor(() => expect(reads(calls)).toBeGreaterThan(before));
  });

  it("the numbers page filters by connection and series", async () => {
    const { calls } = await openNumbers({
      connections: [connection({ series_count: 2 }), connection({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1 })],
      series: {
        [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999 })],
        [SECOND]: [seriesRow({ id: INVOICES, name: "Invoices", padding: 6, range_from: 1, range_to: 99999 })],
      },
      summaries: { [DEFAULT]: [summary(MINE), summary(SHARED)], [SECOND]: [summary(INVOICES)] },
      extra: {
        "GET /api/v1/asn/numbers": (_init: RequestInit, url: URL) =>
          url.searchParams.get("connection") === SECOND ? numbers({ head: "BIZ", padding: 6, counts: { assigned: 812, printed: 0, printed_sheets: 0, lost: 0, free: 1, gaps: 0 }, stale: [], stale_total: 0, lost_numbers: [], free: free([], 813), highest: 812 }) : numbers(),
      },
    });
    await tiles();
    const asked = () => calls.filter((c) => c.path === "/api/v1/asn/numbers").map((c) => new URLSearchParams(c.search));
    expect(asked()[0]!.get("connection")).toBe(DEFAULT);
    expect(asked()[0]!.get("series")).toBe(MINE);
    await userEvent.click(page().getByRole("button", { name: /Series/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Shared" }));
    await waitFor(() => expect(asked().at(-1)!.get("series")).toBe(SHARED));
    await userEvent.click(page().getByRole("button", { name: /Connection/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Business Paperless" }));
    await waitFor(() => expect(asked().at(-1)!.get("connection")).toBe(SECOND));
    expect(asked().at(-1)!.get("series")).toBe(INVOICES);
    expect(await page().findByText(/everything from 000813/)).toBeVisible();
    // The link to the job carries the same choice.
    expect(page().getByRole("link", { name: "Print ASN labels" })).toHaveAttribute("href", `/asn/print?connection=${SECOND}&series=${INVOICES}`);
  });

  it("asks again by itself while the numbers are still being read", async () => {
    let answers = 0;
    await openNumbers({
      extra: {
        "GET /api/v1/asn/numbers": () => {
          answers += 1;
          return answers === 1 ? new Response(JSON.stringify({ state: "reading" }), { status: 202, headers: { "Content-Type": "application/json", "Retry-After": "1" } }) : numbers();
        },
      },
    });
    expect(await page().findByText(/the numbers are still being read/)).toBeVisible();
    expect((await tiles()).getAllByRole("listitem")).toHaveLength(3);
    expect(answers).toBeGreaterThan(1);
  });

  it("is written in German", async () => {
    await openNumbers({}, "de");
    const [assigned, printed, freeTile] = (await tiles("Die Nummern nach Zustand")).getAllByRole("listitem");
    expect(assigned).toHaveTextContent("Vergeben · in Paperless, geprüft gerade eben");
    expect(printed).toHaveTextContent("Gedruckt, noch nicht gescannt · auf 2 Bögen");
    expect(freeTile).toHaveTextContent("6 + offenes Ende");
    expect(freeTile).toHaveTextContent("00107, 00112, 00118–00121 und alles ab 00461");
  });
});

describe("Paperless does not answer", () => {
  const KNOWN = { read_at: "2026-12-13T13:58:00Z", numbers: numbers({ counts: { assigned: 237, printed: 215, printed_sheets: 2, lost: 2, free: 9546, gaps: 6 } }) };

  it("the numbers page shows the last known numbers with their time when the 502 carries them", async () => {
    const { calls } = await openNumbers({ numbers: undefined, extra: { "GET /api/v1/asn/numbers": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.", { last_known: KNOWN }) } });
    expect(await page().findByText("Paperless did not answer.")).toBeVisible();
    expect(page().getByText(/The assigned numbers below are from the last check, Sun, 13 Dec 2026, 13:58\. They are not live/)).toBeVisible();
    const [assigned] = (await tiles()).getAllByRole("listitem");
    expect(assigned).toHaveTextContent("237");
    expect(assigned).toHaveTextContent("in Paperless, last known at Sun, 13 Dec 2026, 13:58 (not live)");
    expect(assigned).not.toHaveTextContent("checked just now");
    // Nothing can be changed while Paperless is silent, and the page says so.
    expect(page().getByRole("button", { name: "Mark ASN00246 lost" })).toBeDisabled();
    expect(page().getByRole("button", { name: "Release ASN00246" })).toBeDisabled();
    expect(page().getByText("Mark lost and Release ask Paperless first, so they wait until it answers.")).toBeVisible();
    expect(posts(calls, "/lost")).toHaveLength(0);
  });

  it("the numbers page shows the message alone when last_known is null", async () => {
    await openNumbers({ numbers: undefined, extra: { "GET /api/v1/asn/numbers": () => asnError(502, "integration_lookup_failed", "Paperless did not answer.", { last_known: null }) } });
    expect(await page().findByText("Paperless did not answer.")).toBeVisible();
    expect(page().getByText(/The hub has no earlier reading of this series to show/)).toBeVisible();
    expect(page().queryByRole("list", { name: "The sets of numbers" })).toBeNull();
    expect(page().queryByRole("table")).toBeNull();
  });

  it("the page asks again and recovers when Paperless answers", async () => {
    let asked = 0;
    await openNumbers({
      numbers: undefined,
      extra: {
        "GET /api/v1/asn/numbers": () => {
          asked += 1;
          return asked === 1 ? asnError(502, "integration_lookup_failed", "Paperless did not answer.", { last_known: null }) : numbers();
        },
      },
    });
    expect(await page().findByText("Paperless did not answer.")).toBeVisible();
    // The poll while down is long on purpose; the page is not asked to wait for it here.
    expect(asked).toBe(1);
  });
});

describe("paperless in the settings", () => {
  it("paperless appears once in the settings overview and as no item page", async () => {
    mockApi({
      "GET /api/v1/settings": settingsList(),
      "GET /api/v1/admin/api-keys": [KEY_ADMIN],
      "GET /api/v1/settings/integrations/status": INTEGRATION_APPS.map((name) => ({ name, configured: true, state: "connected", http_status: 200, checked_at: null, web_url_set: false })),
    });
    await renderApp({ path: "/settings/integrations", info: ASN_INFO });
    const list = within(await screen.findByRole("region", { name: "Integrations" })).getByRole("list", { name: "Integrations" });
    expect(within(list).getAllByRole("heading", { name: "Paperless" })).toHaveLength(1);
  });

  it("paperless has no page of its items", async () => {
    mockApi({});
    await renderApp({ path: "/integrations/paperless", info: ASN_INFO });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
  });
});
