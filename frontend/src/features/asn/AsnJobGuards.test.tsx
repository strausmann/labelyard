// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { job, mockApi, PRINTER_A } from "../test-api";
import { retrySeconds } from "./api";
import { asnError, asnRoutes, ASN_INFO, connection, DEFAULT, jobOut, match, MINE, numbers, preview, SHARED, seriesRow, startedSheet, summary, type RouteOptions } from "./testkit";
import { markUnsettled, unsettledStarts } from "./unsettled";

widenAppWaits();
vi.setConfig({ testTimeout: 30_000 });
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const START = /^Print \d+ labels? onto/;
const start = () => screen.findByRole("button", { name: START });
async function ready() {
  const button = await start();
  await waitFor(() => expect(button).toBeEnabled());
  return button;
}
const posts = (calls: { method: string; path: string }[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path);
const gets = (calls: { method: string; path: string }[], path: string) => calls.filter((c) => c.method === "GET" && c.path === path);

async function openJob(o: RouteOptions = {}) {
  const mocked = mockApi(asnRoutes(o));
  const app = await renderApp({ path: "/asn/print", info: ASN_INFO });
  return { ...mocked, ...app };
}

/** The clock runs `ms` ahead from now on: react-query asks Date.now whether a read is stale. */
function clockAhead(ms: number) {
  const real = Date.now.bind(Date);
  vi.spyOn(Date, "now").mockImplementation(() => real() + ms);
}
/** The tab or window comes back. */
const comeBack = () => act(async () => void window.dispatchEvent(new Event("visibilitychange")));

describe("Retry-After", () => {
  const seconds = (value: string | null) => retrySeconds(new Headers(value === null ? {} : { "Retry-After": value }));
  it("is kept between 1 and 60 seconds, and an unusable value is the default of five", () => {
    expect(seconds("0.001")).toBe(1);
    expect(seconds("1")).toBe(1);
    expect(seconds("7")).toBe(7);
    expect(seconds("60")).toBe(60);
    expect(seconds("86400")).toBe(60);
    expect(seconds("0")).toBe(5);
    expect(seconds("-3")).toBe(5);
    expect(seconds("Wed, 21 Oct 2026 07:28:00 GMT")).toBe(5);
    expect(seconds(null)).toBe(5);
  });
});

describe("the two guards of Start, each alone", () => {
  /** A job that answers only when released, so the page cannot hide behind a finished request. */
  async function slowJob() {
    let release: (value: unknown) => void = () => {};
    const gate = new Promise((r) => (release = r));
    const opened = await openJob({ extra: { "POST /api/v1/asn/jobs": async () => (await gate, jobOut()) } });
    return { ...opened, release: () => release(null) };
  }

  it("two presses inside one tick, with no render between them, send one job (the ref alone)", async () => {
    const { calls, release } = await slowJob();
    const button = await ready();
    // No render happens between the two events: `start.isPending` is still false for the second one. Only the ref can stop it.
    act(() => {
      fireEvent.click(button);
      fireEvent.click(button);
    });
    await waitFor(() => expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 200));
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    release();
    expect(await screen.findByText("Sent to the print queue")).toBeVisible();
  });

  it("a press on the button once it is turned off sends nothing (the pending state alone)", async () => {
    const { calls, release } = await slowJob();
    const button = await ready();
    await userEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    // Rendered, so the ref is the same as before; the disabled button is what turns the press away.
    await userEvent.click(button);
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
    release();
    await screen.findByText("Sent to the print queue");
  });
});

describe("the preview is asked again when it is old", () => {
  it("not within a minute, but when the tab comes back after more than a minute", async () => {
    const { calls } = await openJob();
    await ready();
    expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(1);
    await comeBack();
    await new Promise((r) => setTimeout(r, 200));
    expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(1);
    clockAhead(61_000);
    await comeBack();
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(2));
  });

  it("never while a job is being started", async () => {
    let release: (value: unknown) => void = () => {};
    const gate = new Promise((r) => (release = r));
    const { calls } = await openJob({ extra: { "POST /api/v1/asn/jobs": async () => (await gate, jobOut()) } });
    await userEvent.click(await ready());
    clockAhead(61_000);
    await comeBack();
    await new Promise((r) => setTimeout(r, 300));
    expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(1);
    release(null);
    await screen.findByText("Sent to the print queue");
  });

  it("the numbers page reads its list again when the tab comes back after a minute, not before", async () => {
    const mocked = mockApi(asnRoutes());
    await renderApp({ path: "/asn", info: ASN_INFO });
    await screen.findByRole("list", { name: "The sets of numbers" });
    const { calls } = mocked;
    expect(gets(calls, "/api/v1/asn/numbers")).toHaveLength(1);
    await comeBack();
    await new Promise((r) => setTimeout(r, 200));
    expect(gets(calls, "/api/v1/asn/numbers")).toHaveLength(1);
    clockAhead(61_000);
    await comeBack();
    await waitFor(() => expect(gets(calls, "/api/v1/asn/numbers")).toHaveLength(2));
  });
});

describe("a read that never ends", () => {
  const reading = () => new Response(JSON.stringify({ state: "reading" }), { status: 202, headers: { "Content-Type": "application/json", "Retry-After": "1" } });

  it("stops after ten minutes, says so and asks again on request", async () => {
    let answers = 0;
    const { calls } = await openJob({
      extra: {
        "POST /api/v1/asn/preview": () => {
          answers += 1;
          if (answers === 2) clockAhead(11 * 60_000);
          return answers <= 2 ? reading() : preview();
        },
      },
    });
    expect(await screen.findByText(/the numbers are still being read/)).toBeVisible();
    const slow = await screen.findByText("Paperless is slow to answer", undefined, { timeout: 10_000 });
    expect(slow).toBeVisible();
    // The page stopped asking: nothing more is sent however long it waits.
    const before = posts(calls, "/api/v1/asn/preview").length;
    await new Promise((r) => setTimeout(r, 1500));
    expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(before);
    await userEvent.click(screen.getByRole("button", { name: "Ask again" }));
    expect(await ready()).toBeEnabled();
  });
});

describe("a start whose answer never came survives a reload", () => {
  const lostJob = { "POST /api/v1/asn/jobs": () => Promise.reject(new TypeError("network down")) };

  it("Start stays off after the page is opened again, and the marker holds no number", async () => {
    const first = await openJob({ extra: lostJob });
    await userEvent.click(await ready());
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    first.unmount();

    mockApi(asnRoutes());
    await renderApp({ path: "/asn/print", info: ASN_INFO });
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    expect(await start()).toBeDisabled();
    const stored = sessionStorage.getItem("lph.asn.unsettled")!;
    expect(JSON.parse(stored)).toEqual([{ connection: DEFAULT, series: MINE, at: expect.any(Number) }]);
    expect(stored).not.toMatch(/ASN|00107|461/);
  });

  it("the person's 'I checked' forgets it, also for the next reload", async () => {
    await openJob({ extra: lostJob });
    await userEvent.click(await ready());
    await userEvent.click(await screen.findByRole("button", { name: "I checked, allow Start again" }));
    expect(sessionStorage.getItem("lph.asn.unsettled")).toBeNull();
    await waitFor(() => expect(start()).resolves.toBeEnabled());
  });

  it("the Jobs page forgets it once it lists an ASN job created since, and only then", async () => {
    markUnsettled(DEFAULT, MINE);
    const asnPayload = { cells: [{ source: "paperless-asn", ref: "107" }] };
    const other = job("dddddddd-0000-4000-8000-000000000001", PRINTER_A.id, "done", { payload: { label_data: { title: "Something else" } }, created_at: new Date(Date.now() + 5_000).toISOString() });
    mockApi({ "GET /api/v1/jobs": [other], "GET /api/v1/printers": [PRINTER_A] });
    const first = await renderApp({ path: "/jobs" });
    await screen.findByRole("heading", { name: "Jobs" });
    await new Promise((r) => setTimeout(r, 300));
    expect(unsettledStarts()).toHaveLength(1);
    first.unmount();

    const mine = job("dddddddd-0000-4000-8000-000000000002", PRINTER_A.id, "done", { payload: asnPayload, created_at: new Date(Date.now() + 5_000).toISOString() });
    mockApi({ "GET /api/v1/jobs": [other, mine], "GET /api/v1/printers": [PRINTER_A] });
    await renderApp({ path: "/jobs" });
    await waitFor(() => expect(unsettledStarts()).toHaveLength(0));
  });
});

describe("the focus follows the answer", () => {
  it("a finished job takes the focus to its result, not to the page", async () => {
    await openJob();
    await userEvent.click(await ready());
    const result = (await screen.findByText("Sent to the print queue")).closest("[tabindex='-1']")!;
    await waitFor(() => expect(result).toHaveFocus());
  });

  it("a refusal takes the focus to the note that says why", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(409, "asn_sheet_full", "full") } });
    await userEvent.click(await ready());
    const note = (await screen.findByText("The job was not started")).closest("[tabindex='-1']")!;
    await waitFor(() => expect(note).toHaveFocus());
  });

  it("Mark lost on the numbers page leaves the focus on the notice, not on the page", async () => {
    mockApi(asnRoutes({ extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => ({ number: 246, cell: 1, changed: true, sheet_code: "L4731REV-0003", state: "lost" }) } }));
    await renderApp({ path: "/asn", info: ASN_INFO });
    await userEvent.click(await screen.findByRole("button", { name: "Mark ASN00246 lost" }));
    const notice = await screen.findByText(/ASN00246 is marked lost/);
    await waitFor(() => expect(notice).toHaveFocus());
  });
});

describe("the notice of one series does not stay under another", () => {
  it("switching the series drops the notice of the first", async () => {
    mockApi(
      asnRoutes({
        connections: [connection({ series_count: 2 })],
        series: { [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999 })] },
        summaries: { [DEFAULT]: [summary(MINE), summary(SHARED)] },
        numbers: numbers(),
        extra: { [`POST /api/v1/asn/connections/${DEFAULT}/numbers/246/lost`]: () => ({ number: 246, cell: 1, changed: true, sheet_code: "L4731REV-0003", state: "lost" }) },
      }),
    );
    await renderApp({ path: "/asn", info: ASN_INFO });
    await userEvent.click(await screen.findByRole("button", { name: "Mark ASN00246 lost" }));
    expect(await screen.findByText(/ASN00246 is marked lost/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Series/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Shared" }));
    await waitFor(() => expect(screen.queryByText(/ASN00246 is marked lost/)).toBeNull());
  });
});

describe("Paperless does not answer on the job page", () => {
  it("says that the page asks again by itself, offers Check again and asks at once", async () => {
    let answers = 0;
    const { calls } = await openJob({
      extra: {
        "POST /api/v1/asn/preview": () => {
          answers += 1;
          return answers === 1 ? asnError(502, "integration_lookup_failed", "Paperless did not answer.") : preview();
        },
      },
    });
    expect(await screen.findByText(/asks again every 20 seconds/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(2));
    expect(await ready()).toBeEnabled();
  });
});

describe("the prefix question says what happens next", () => {
  it("the dialog tells that the answer prints nothing and Start has to be pressed again", async () => {
    await openJob({ prefix: match({ state: "cannot_be_checked", expected: null }) });
    await userEvent.click(await screen.findByRole("button", { name: "Confirm the prefix…" }));
    expect(await screen.findByText(/Your answer prints nothing\. After you confirm, press Start again\./)).toBeVisible();
  });
});

describe("what the hub answers to a count and to a sheet", () => {
  it("asn_count_above_room with room 0 from the preview says so and offers no count", async () => {
    await openJob({ extra: { "POST /api/v1/asn/preview": () => asnError(422, "asn_count_above_room", "no room", { field: "count", room: 0 }) } });
    const alert = await screen.findByText("A sheet of this type has no free cell for a label. Choose a sheet type with more cells.");
    expect(alert).toBeVisible();
    expect(await start()).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^Use \d+/ })).toBeNull();
  });

  it("asn_count_above_room with room 0 after a press on a complete sheet is said and offers no 'Use 0'", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => asnError(422, "asn_count_above_room", "no room", { field: "count", room: 0 }) } });
    await userEvent.click(await ready());
    expect(await screen.findByText("A sheet of this type has no free cell for a label. Choose a sheet type with more cells.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Use \d+/ })).toBeNull();
    expect(screen.queryByText(/Only 0 labels fit/)).toBeNull();
  });

  it("asn_sheet_not_usable for a started sheet that vanished: the list of started sheets is read again and the sheet is gone from it", async () => {
    let sheets = 0;
    const { calls } = await openJob({
      sheets: [startedSheet()],
      extra: {
        "GET /api/v1/asn/sheets": () => {
          sheets += 1;
          return sheets === 1 ? [startedSheet()] : [];
        },
        "POST /api/v1/asn/jobs": () => asnError(409, "asn_sheet_not_usable", "gone"),
      },
    });
    await userEvent.click(await screen.findByRole("radio", { name: /Use up a started sheet/ }));
    await userEvent.click(await ready());
    expect(await screen.findByText(/This sheet cannot take ASN labels/)).toBeVisible();
    await waitFor(() => expect(gets(calls, "/api/v1/asn/sheets").length).toBeGreaterThan(1));
    await waitFor(() => expect(screen.getByRole("radio", { name: /Use up a started sheet/ })).toBeDisabled());
    expect(screen.getByRole("radio", { name: /Prepare a new sheet/ })).toBeChecked();
  });
});
