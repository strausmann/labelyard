// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, mockApi, respond } from "../../test-api";
import { CALL_IDS, detail, JOB_ID, LINE_ID, LIST, summary } from "./fixtures";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const LIST_PATH = "GET /api/v1/admin/webhook-calls";
const detailPath = (id: string) => `GET /api/v1/admin/webhook-calls/${id}`;

const lastList = (calls: { path: string; search: string }[]) => calls.filter((c) => c.path === "/api/v1/admin/webhook-calls").at(-1)!.search;

const openList = async (routes: Record<string, unknown> = {}) => {
  const api = mockApi({
    [LIST_PATH]: LIST,
    [detailPath(CALL_IDS.parked)]: detail(CALL_IDS.parked),
    [detailPath(CALL_IDS.printed)]: detail(CALL_IDS.printed, { outcome: "printed", produced: { items: [], jobs: [{ id: JOB_ID, state: "done" }] } }),
    ...routes,
  });
  const app = await renderApp({ path: "/settings/webhook-log" });
  const list = await screen.findByRole("list", { name: "Recorded calls" });
  return { ...api, ...app, list };
};

const openDetail = async (id: string, call: ReturnType<typeof detail>) => {
  const api = mockApi({ [detailPath(id)]: call });
  const app = await renderApp({ path: `/settings/webhook-log/${id}` });
  await screen.findByRole("heading", { level: 2, name: /^Call / });
  return { ...api, ...app };
};

describe("the webhook log list", () => {
  it("rejected call is highlighted and keeps its status text", async () => {
    const { list } = await openList();
    const rows = within(list).getAllByRole("listitem");
    const rejected = rows.find((r) => r.textContent?.includes("Key not valid"))!;
    expect(rejected).toHaveAttribute("data-tone", "bad");
    expect(within(rejected).getByText("401")).toBeVisible();
    expect(within(rejected).getByText("Rejected")).toBeVisible();
    expect(within(rejected).getByText("no key")).toBeVisible();
    const unavailable = rows.find((r) => r.textContent?.includes("switched off"))!;
    expect(unavailable).toHaveAttribute("data-tone", "warn");
  });

  it("final status comes from the live join and falls back to the settlement", async () => {
    const live = CALL_IDS.parked;
    const gone = CALL_IDS.printed;
    const { list } = await openList({
      // Live line says parked although a settlement exists: the live join wins.
      [detailPath(live)]: detail(live, { settlements: [{ item_id: LINE_ID, state: "printed", job_ids: [], at: new Date().toISOString() }] }),
      // The line left the inbox: the noted settlement answers.
      [detailPath(gone)]: detail(gone, { produced: { items: [{ id: LINE_ID, state: "gone" }], jobs: [] }, settlements: [{ item_id: LINE_ID, state: "printed", job_ids: [], at: new Date().toISOString() }] }),
    });
    const rows = within(list).getAllByRole("listitem");
    await waitFor(() => expect(within(rows[0]!).getByText("Waiting in the inbox")).toBeVisible());
    // The badge says "Printed" too; the settlement text must be the second one, and the gone state must not show.
    await waitFor(() => expect(within(rows[1]!).getAllByText("Printed")).toHaveLength(2));
    expect(within(rows[1]!).queryByText("No longer in the inbox")).toBeNull();
    expect(within(rows[1]!).queryByText("Waiting in the inbox")).toBeNull();
  });

  it("filters build the query and page by the Link header", async () => {
    const seen: string[] = [];
    const { calls } = await openList({
      [LIST_PATH]: (_init: RequestInit, url: URL) => {
        seen.push(url.search);
        const next = url.searchParams.get("offset") === "25";
        return new Response(JSON.stringify(next ? [summary("c0000000-0000-4000-8000-000000000009", { route: "inbox/items", integration: null, inbox_item_count: 0 })] : LIST), {
          status: 200,
          headers: { "Content-Type": "application/json", ...(next ? {} : { Link: '</api/v1/admin/webhook-calls?limit=25&offset=25>; rel="next"' }) },
        });
      },
    });
    await userEvent.click(screen.getByRole("button", { name: "Older calls" }));
    await screen.findByText("inbox/items");
    expect(screen.queryByRole("button", { name: "Older calls" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Newer calls" }));
    await waitFor(() => expect(screen.getAllByText("grocy/label").length).toBeGreaterThan(0));

    await userEvent.click(screen.getByRole("button", { name: /Outcome/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Rejected" }));
    await waitFor(() => expect(lastList(calls)).toContain("outcome=rejected"));
    await userEvent.click(screen.getByRole("button", { name: /Integration/ }));
    await userEvent.click(await screen.findByRole("option", { name: "Grocy" }));
    await waitFor(() => expect(lastList(calls)).toMatch(/integration=grocy/));
    expect(seen[0]).toContain("limit=25");
    await userEvent.click(screen.getByRole("button", { name: "Reset" }));
    // The unfiltered first page may come from the cache, so the screen is what is asserted.
    await waitFor(() => expect(screen.getByRole("button", { name: /Outcome/ })).toHaveTextContent("All"));
    expect(screen.getByRole("button", { name: /Integration/ })).toHaveTextContent("All");
  });

  it("shows an empty state and a failed-load state", async () => {
    await openListEmpty();
  });

  it("non-admin sees the admin message", async () => {
    mockApi({});
    await renderApp({ path: "/settings/webhook-log", session: { ...SIGNED_IN, scope: "read" } });
    expect(await screen.findByRole("heading", { name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Webhook log" })).toBeNull();
  });

  it("a refusal by the server shows the admin message instead of the list", async () => {
    mockApi({ [LIST_PATH]: () => respond(403, apiErrorBody("forbidden", "Admin only")) });
    await renderApp({ path: "/settings/webhook-log" });
    expect(await screen.findByText("The webhook log is for admins only.")).toBeVisible();
  });
});

async function openListEmpty() {
  mockApi({ [LIST_PATH]: [] });
  const first = await renderApp({ path: "/settings/webhook-log" });
  expect(await screen.findByText("No calls recorded yet.")).toBeVisible();
  first.unmount();
  vi.unstubAllGlobals();
  mockApi({ [LIST_PATH]: () => respond(500, apiErrorBody("boom", "Boom")) });
  await renderApp({ path: "/settings/webhook-log" });
  expect(await screen.findByRole("alert")).toHaveTextContent("The webhook log could not be loaded.");
}

describe("the webhook call detail", () => {
  it("payload with markup renders as text", async () => {
    const markup = '<img src=x onerror="alert(1)"><b>bold</b>';
    const { container } = await openDetail(CALL_IDS.parked, detail(CALL_IDS.parked, { payload: { product: markup }, response_body: markup }));
    const carried = screen.getByRole("region", { name: "What the call carried" });
    expect(carried.querySelector("img")).toBeNull();
    expect(carried.querySelector("b")).toBeNull();
    expect(container.querySelectorAll("pre img, pre b")).toHaveLength(0);
    expect(screen.getAllByText(/<img src=x onerror=/).length).toBeGreaterThan(0);
  });

  it("redacted paths are listed and dropped fields explained", async () => {
    await openDetail(CALL_IDS.parked, detail(CALL_IDS.parked, { redacted_paths: ["query.token", "payload.secret"], dropped_fields: 3 }));
    const note = screen.getByText("Replaced:").parentElement!;
    expect(note).toHaveTextContent("query.token");
    expect(note).toHaveTextContent("payload.secret");
    expect(screen.getByText("3 fields not recorded")).toBeVisible();
  });

  it("long payload is shown cut with its flag", async () => {
    const { container } = await openDetail(CALL_IDS.parked, detail(CALL_IDS.parked, { payload: "x".repeat(2000), payload_truncated: true }));
    expect(screen.getByText("Only the start of the payload was stored.")).toBeVisible();
    const pre = container.querySelector("pre")!;
    expect(pre.className).toMatch(/overflow/);
  });

  it("says what became of the call: live job state and links", async () => {
    await openDetail(CALL_IDS.printed, detail(CALL_IDS.printed, { outcome: "printed", produced: { items: [{ id: LINE_ID, state: "gone" }], jobs: [{ id: JOB_ID, state: "done" }] }, settlements: [{ item_id: LINE_ID, state: "printed", job_ids: [JOB_ID], at: new Date().toISOString() }] }));
    const section = screen.getByRole("region", { name: "What became of it" });
    expect(within(section).getByText("Printed")).toBeVisible();
    expect(within(section).getByRole("link", { name: /Job 7c1e/ })).toHaveAttribute("href", `/jobs/${JOB_ID}`);
    expect(within(section).getByText(/Done/)).toBeVisible();
  });

  it("explains a call without a payload and a refused one", async () => {
    await openDetail(CALL_IDS.rejected, detail(CALL_IDS.rejected, { authenticated: false, key_name: null, key_id: null, http_status: 401, outcome: "rejected", reason: "Key not valid", payload: null, response_body: null, produced: { items: [], jobs: [] } }));
    expect(screen.getByText("No payload was recorded for this call.")).toBeVisible();
    expect(screen.getByText("No job and no inbox line: the call was refused before anything was made.")).toBeVisible();
    expect(screen.getByText("Key not valid")).toBeVisible();
  });

  it("a call that is not known says so", async () => {
    mockApi({ [detailPath(CALL_IDS.parked)]: () => respond(404, apiErrorBody("webhook_call_not_found", "The webhook call is not known.")) });
    await renderApp({ path: `/settings/webhook-log/${CALL_IDS.parked}` });
    expect(await screen.findByRole("alert")).toHaveTextContent("This call is not in the log (any more).");
  });
});
