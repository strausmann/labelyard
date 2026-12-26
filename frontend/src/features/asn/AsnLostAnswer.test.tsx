// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { job, mockApi, PRINTER_A } from "../test-api";
import { asnRoutes, ASN_INFO, connection, DEFAULT, free, jobOut, MINE, preview, SHARED, seriesRow, summary, type RouteOptions } from "./testkit";
import { markUnsettled, settleStarts, unsettledStarts } from "./unsettled";

widenAppWaits();
vi.setConfig({ testTimeout: 30_000 });
beforeEach(() => sessionStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  settleStarts(unsettledStarts());
});

const START = /^Print \d+ labels? onto/;
const start = () => screen.findByRole("button", { name: START });
async function ready() {
  const button = await start();
  await waitFor(() => expect(button).toBeEnabled());
  return button;
}
const posts = (calls: { method: string; path: string; body?: string | undefined }[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path);
const bodyOf = (call: { body?: string | undefined } | undefined) => JSON.parse(call!.body!) as Record<string, unknown>;

async function openJob(o: RouteOptions = {}) {
  const mocked = mockApi(asnRoutes(o));
  const app = await renderApp({ path: "/asn/print", info: ASN_INFO });
  return { ...mocked, ...app };
}

/** An ASN page job as the hub lists it: the cells carry the source, the detail carries the connection and the series. */
const asnJob = (id: string, createdAt: number, over: { connection?: string; series?: string; count?: number } = {}) =>
  job(id, PRINTER_A.id, "done", {
    created_at: new Date(createdAt).toISOString(),
    payload: {
      kind: "sheet_page",
      detail: {
        asn: { connection: over.connection ?? DEFAULT, series: over.series ?? MINE },
        job_summary: { sheet_code: "L4731REV-0005", cell_count: over.count ?? 50 },
        cells: [{ cell: 2, content_type: "qr_one_line", label_data: { source: "paperless-asn" } }],
      },
    },
  });
const ID_A = "dddddddd-0000-4000-8000-0000000000a1";
const ID_B = "dddddddd-0000-4000-8000-0000000000b2";
const ID_C = "dddddddd-0000-4000-8000-0000000000c3";

describe("the marker of a start whose answer never came", () => {
  it("holds the time of the press, not the time the failure was noticed", async () => {
    await openJob({ extra: { "POST /api/v1/asn/jobs": () => new Promise((_, reject) => setTimeout(() => reject(new TypeError("network down")), 400)) } });
    const button = await ready();
    const before = Date.now();
    await userEvent.click(button);
    await screen.findByText("No answer came back.");
    const [marker] = unsettledStarts();
    expect(marker!.at).toBeGreaterThanOrEqual(before);
    // The call hung for 400 ms before it failed: the marker is that much older than the moment the page noticed.
    expect(Date.now() - marker!.at).toBeGreaterThanOrEqual(350);
    expect(marker).toMatchObject({ connection: DEFAULT, series: MINE, count: 50 });
  });

  it("never goes away by itself: the Jobs page listing an earlier job, another series' job and a job after the press changes nothing", async () => {
    const at = Date.now() - 60_000;
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 0 });
    const jobs = [asnJob(ID_A, at - 90_000), asnJob(ID_B, at + 5_000, { series: SHARED }), asnJob(ID_C, at + 5_000)];
    mockApi({ "GET /api/v1/jobs": jobs, "GET /api/v1/printers": [PRINTER_A] });
    await renderApp({ path: "/jobs" });
    await screen.findByRole("heading", { name: "Jobs" });
    await new Promise((r) => setTimeout(r, 400));
    expect(unsettledStarts()).toHaveLength(1);
  });

  it("stays on the job page, also with a job named, until the person says that nothing was started", async () => {
    const at = Date.now() - 60_000;
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 0 });
    await openJob({ extra: { "GET /api/v1/jobs": [asnJob(ID_C, at + 5_000)] } });
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Nothing was started" }));
    await waitFor(() => expect(screen.queryByText("No answer came back.")).toBeNull());
    expect(sessionStorage.getItem("lph.asn.unsettled")).toBeNull();
  });

  it("'A job was started' ends it too, and the numbers are read again because they moved", async () => {
    markUnsettled({ connection: DEFAULT, series: MINE, at: Date.now() - 60_000, count: 50, offset: 0 });
    const { calls } = await openJob();
    await screen.findByText("No answer came back.");
    await ready();
    const before = posts(calls, "/api/v1/asn/preview").length;
    await userEvent.click(screen.getByRole("button", { name: "A job was started" }));
    await waitFor(() => expect(screen.queryByText("No answer came back.")).toBeNull());
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview").length).toBeGreaterThan(before));
    expect(sessionStorage.getItem("lph.asn.unsettled")).toBeNull();
  });
});

describe("a start that is still out", () => {
  const JOBS = "POST /api/v1/asn/jobs";
  /** An answer the test gives when it wants to. */
  const held = () => {
    let answer!: (value: unknown) => void;
    let fail!: (error: unknown) => void;
    const promise = new Promise((resolve, reject) => {
      answer = resolve;
      fail = reject;
    });
    return { promise, answer, fail };
  };

  it("is remembered before the request goes out, so a reload meanwhile keeps the warning; the page itself shows none yet", async () => {
    const call = held();
    const app = await openJob({ extra: { [JOBS]: () => call.promise } });
    await userEvent.click(await ready());
    await screen.findByRole("button", { name: "Starting…" });
    expect(unsettledStarts()).toMatchObject([{ connection: DEFAULT, series: MINE, count: 50 }]);
    expect(screen.queryByText("No answer came back.")).toBeNull();
    app.unmount();
    await openJob();
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    await act(async () => call.fail(new TypeError("network down")));
  });

  it("is forgotten when the hub took the job", async () => {
    const call = held();
    await openJob({ extra: { [JOBS]: () => call.promise } });
    await userEvent.click(await ready());
    await waitFor(() => expect(unsettledStarts()).toHaveLength(1));
    await act(async () => call.answer(jobOut()));
    await waitFor(() => expect(unsettledStarts()).toEqual([]));
    expect(screen.queryByText("No answer came back.")).toBeNull();
  });

  it("is forgotten when the hub took the job after the person left the page", async () => {
    const call = held();
    const app = await openJob({ extra: { [JOBS]: () => call.promise } });
    await userEvent.click(await ready());
    await waitFor(() => expect(unsettledStarts()).toHaveLength(1));
    app.unmount();
    await act(async () => call.answer(jobOut()));
    await waitFor(() => expect(unsettledStarts()).toEqual([]));
  });

  it("stays when the answer is lost after the person left the page", async () => {
    const call = held();
    const app = await openJob({ extra: { [JOBS]: () => call.promise } });
    await userEvent.click(await ready());
    await waitFor(() => expect(unsettledStarts()).toHaveLength(1));
    app.unmount();
    await act(async () => call.fail(new TypeError("network down")));
    expect(unsettledStarts()).toHaveLength(1);
  });

  it("a blocked storage still keeps the warning on the open page", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    await openJob({ extra: { [JOBS]: () => Promise.reject(new TypeError("network down")) } });
    await userEvent.click(await ready());
    expect(await screen.findByText("No answer came back.")).toBeVisible();
  });
});

describe("two series with a start of unknown outcome", () => {
  it.each(["Nothing was started", "A job was started"])("'%s' answers for the shown series only", async (answer) => {
    const at = Date.now() - 60_000;
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 0 });
    markUnsettled({ connection: DEFAULT, series: SHARED, at: at + 1, count: 50, offset: 0 });
    await openJob({
      series: { [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999 })] },
      connections: [connection({ series_count: 2 })],
      summaries: { [DEFAULT]: [summary(MINE), summary(SHARED)] },
    });
    await userEvent.click(await screen.findByRole("button", { name: answer }));
    await waitFor(() => expect(unsettledStarts()).toMatchObject([{ series: SHARED }]));
  });
});

describe("the page names the jobs created since the press, as a help and nothing more", () => {
  it("names the job of the same series after the press, with its time, series, count and a link, and not the earlier or foreign ones", async () => {
    const at = Date.now() - 60_000;
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 0 });
    await openJob({
      series: { [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999 })] },
      connections: [connection({ series_count: 2 })],
      summaries: { [DEFAULT]: [summary(MINE), summary(SHARED)] },
      extra: { "GET /api/v1/jobs": [asnJob(ID_A, at - 90_000), asnJob(ID_B, at + 5_000, { series: SHARED }), asnJob(ID_C, at + 5_000, { count: 37 })] },
    });
    const warning = (await screen.findByText("No answer came back.")).closest("[role='alert']") as HTMLElement;
    const links = await within(warning).findAllByRole("link", { name: "Open job" });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", `/jobs/${ID_C}`);
    expect(warning).toHaveTextContent("This may be your job");
    expect(warning).toHaveTextContent("Mine");
    expect(warning).toHaveTextContent("37 labels");
    expect(warning).toHaveTextContent(/\d{2}:\d{2}/);
    // The help does not lift the warning: the person still has to say what happened.
    expect(unsettledStarts()).toHaveLength(1);
  });

  it("counts on the hub's clock: a job is 'since the press' by the time the hub says, not by the browser's", async () => {
    const at = Date.now() - 60_000;
    // The hub's clock runs 90 s ahead of the browser's: its press happened at at + 90 s on its own clock.
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 90_000 });
    await openJob({ extra: { "GET /api/v1/jobs": [asnJob(ID_A, at + 30_000), asnJob(ID_C, at + 91_000)] } });
    const warning = (await screen.findByText("No answer came back.")).closest("[role='alert']") as HTMLElement;
    const links = await within(warning).findAllByRole("link", { name: "Open job" });
    expect(links.map((l) => l.getAttribute("href"))).toEqual([`/jobs/${ID_C}`]);
  });

  it("names nothing when no job was created since", async () => {
    const at = Date.now() - 60_000;
    markUnsettled({ connection: DEFAULT, series: MINE, at, count: 50, offset: 0 });
    await openJob({ extra: { "GET /api/v1/jobs": [asnJob(ID_A, at - 90_000)] } });
    const warning = (await screen.findByText("No answer came back.")).closest("[role='alert']") as HTMLElement;
    await new Promise((r) => setTimeout(r, 300));
    expect(within(warning).queryByRole("link", { name: "Open job" })).toBeNull();
    expect(warning).not.toHaveTextContent("This may be your job");
  });
});

describe("pressing Start while the warning stands asks first", () => {
  const stand = () => markUnsettled({ connection: DEFAULT, series: MINE, at: Date.now() - 60_000, count: 50, offset: 0 });

  it("Start can be pressed; the question is short; 'do not print' sends nothing and keeps the warning", async () => {
    stand();
    const { calls } = await openJob();
    await userEvent.click(await ready());
    const question = await screen.findByRole("alertdialog");
    expect(within(question).getByRole("button", { name: "Print another sheet" })).toBeVisible();
    await userEvent.click(within(question).getByRole("button", { name: "Do not print" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(0);
    expect(screen.getByText("No answer came back.")).toBeVisible();
  });

  it("the person says yes: one job goes, with the numbers that were shown", async () => {
    stand();
    const { calls } = await openJob();
    await userEvent.click(await ready());
    await userEvent.click(await screen.findByRole("button", { name: "Print another sheet" }));
    await waitFor(() => expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1));
    expect(bodyOf(posts(calls, "/api/v1/asn/jobs")[0]).previewed).toEqual(preview().numbers);
  });

  it("the warning of another series does not make the press of this one ask", async () => {
    markUnsettled({ connection: DEFAULT, series: SHARED, at: Date.now() - 60_000, count: 50, offset: 0 });
    const { calls } = await openJob({
      connections: [connection({ series_count: 2 })],
      series: { [DEFAULT]: [seriesRow(), seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999 })] },
      summaries: { [DEFAULT]: [summary(MINE), summary(SHARED)] },
    });
    // The page opens on the series whose start is unsettled, so the warning is seen.
    expect(await screen.findByText("No answer came back.")).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: /Mine/ }));
    await waitFor(() => expect(screen.queryByText("No answer came back.")).toBeNull());
    await userEvent.click(await ready());
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1));
  });
});

describe("a press meets a preview that is read again", () => {
  // The numbers are drawn from the free runs: another first gap is another list.
  const changed = () => preview({ free: free([[108, 108], [112, 112], [118, 121]], 461), numbers: [108, 112, 118, 119, 120, 121, ...Array.from({ length: 44 }, (_, i) => 461 + i)] });

  it("numbers that changed between pointer-down and release: nothing is sent, and the page shows the new ones", async () => {
    let reads = 0;
    const { calls, queryClient } = await openJob({ extra: { "POST /api/v1/asn/preview": () => (++reads === 1 ? preview() : changed()) } });
    const button = await ready();
    const user = userEvent.setup();
    await user.pointer({ keys: "[MouseLeft>]", target: button });
    await act(async () => void (await queryClient.invalidateQueries({ queryKey: ["asn", "preview"] })));
    expect((await screen.findAllByText(/ASN00108/)).length).toBeGreaterThan(0);
    await user.pointer({ keys: "[/MouseLeft]", target: button });
    await new Promise((r) => setTimeout(r, 300));
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(0);
    expect(await screen.findByText("The numbers changed")).toBeVisible();
    expect(screen.getByText(/as you pressed the button\. .* then press it again\.$/)).toBeVisible();
  });

  it("the same read again between pointer-down and release changes nothing: the job goes with the numbers that were shown", async () => {
    const { calls, queryClient } = await openJob();
    const button = await ready();
    const user = userEvent.setup();
    await user.pointer({ keys: "[MouseLeft>]", target: button });
    await act(async () => void (await queryClient.invalidateQueries({ queryKey: ["asn", "preview"] })));
    await user.pointer({ keys: "[/MouseLeft]", target: button });
    await waitFor(() => expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1));
    expect(bodyOf(posts(calls, "/api/v1/asn/jobs")[0]).previewed).toEqual(preview().numbers);
  });

  it("during a read in the background Start stays on and keeps the focus, and the press sends what is shown", async () => {
    let reads = 0;
    let release: (value: unknown) => void = () => {};
    const gate = new Promise((r) => (release = r));
    const { calls, queryClient } = await openJob({
      extra: {
        "POST /api/v1/asn/preview": async () => {
          if (++reads === 1) return preview();
          await gate;
          return changed();
        },
      },
    });
    const button = await ready();
    button.focus();
    expect(button).toHaveFocus();
    act(() => void queryClient.invalidateQueries({ queryKey: ["asn", "preview"] }));
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(2));
    // The read runs: the button neither turns off nor loses the focus, and the numbers on the page are still the ones that were read.
    expect(button).toBeEnabled();
    expect(button).toHaveFocus();
    await userEvent.click(button);
    await waitFor(() => expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1));
    expect(bodyOf(posts(calls, "/api/v1/asn/jobs")[0]).previewed).toEqual(preview().numbers);
    release(null);
    await screen.findByText("Sent to the print queue");
  });
});

describe("the question after a lost answer meets numbers that changed", () => {
  it("numbers that changed while the question stood: 'print another' sends nothing and the page shows the new ones", async () => {
    markUnsettled({ connection: DEFAULT, series: MINE, at: Date.now() - 60_000, count: 50, offset: 0 });
    let reads = 0;
    const { calls, queryClient } = await openJob({
      extra: { "POST /api/v1/asn/preview": () => (++reads === 1 ? preview() : preview({ free: free([[108, 108], [112, 112], [118, 121]], 461), numbers: [108, 112, 118, 119, 120, 121, ...Array.from({ length: 44 }, (_, i) => 461 + i)] })) },
    });
    await userEvent.click(await ready());
    expect(await screen.findByRole("alertdialog")).toHaveTextContent("The last print of this series got no answer, so its job may exist.");
    await act(async () => void (await queryClient.invalidateQueries({ queryKey: ["asn", "preview"] })));
    await waitFor(() => expect(posts(calls, "/api/v1/asn/preview")).toHaveLength(2));
    await userEvent.click(screen.getByRole("button", { name: "Print another sheet" }));
    await new Promise((r) => setTimeout(r, 300));
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(0);
    expect(await screen.findByText("The numbers changed")).toBeVisible();
  });
});

describe("a job that is started and answered still works", () => {
  it("after the answer the job page is as before", async () => {
    const { calls } = await openJob({ job: jobOut() });
    await userEvent.click(await ready());
    expect(await screen.findByText("Sent to the print queue")).toBeVisible();
    expect(posts(calls, "/api/v1/asn/jobs")).toHaveLength(1);
  });
});
