// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../../api/schema.gen";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import { routes } from "../../sheets/print/testkit";
import type * as Ql from "../../layout/ql";
import { apiErrorBody, inboxLine, inboxRead, mockApi, PAGE_PRINTER, pngResponse, PRINTER_A, respond, seedCart, status } from "../../test-api";

vi.mock("../../layout/ql", async (importOriginal) => {
  const real = await importOriginal<typeof Ql>();
  return { ...real, useDebounced: <T,>(value: T, ms: number) => real.useDebounced(value, Math.min(ms, 20)) };
});

vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

type Refresh = components["schemas"]["InboxRefreshRead"];
type RefreshItem = components["schemas"]["RefreshItemRead"];
type Line = ReturnType<typeof inboxLine>;

const REFRESH_ID = "dddddddd-0000-4000-8000-000000000001";

const router = () => inboxLine("1", { title: "Router, rack 2", source_app: "snipeit", item_ref: "AT-0042" });
const spool = () => inboxLine("2", { title: "Spool #38", source_app: "spoolman", item_ref: "38" });
const petg = () => inboxLine("3", { title: "PETG Orange", source_app: "spoolman", item_ref: "44" });
const flour = () => inboxLine("4", { title: "Wheat flour", source_app: "grocy", item_ref: "s:5f" });
const laptop = () => inboxLine("5", { title: "Laptop, 14 in", source_app: "snipeit", item_ref: "AT-0107" });

const item = (line: Line, over: Partial<RefreshItem>): RefreshItem => ({ item_id: line.id, item_version: line.version, status: "unchanged", changes: [], link_changed: false, ...over });
const TITLE_CHANGE = { field: "title", label: "Title", before: "Router, rack 2", after: "Router, rack 3 (core)" };
const LOCATION_CHANGE = { field: "secondary[0]", label: "Location", before: "Rack 2", after: "Rack 3" };

/** A refresh answer: summary counts follow the items unless `over` sets them. */
function refreshOf(items: RefreshItem[], over: Partial<Refresh["summary"]> = {}): Refresh {
  const count = (s: RefreshItem["status"]) => items.filter((i) => i.status === s).length;
  return {
    refresh_id: REFRESH_ID,
    expires_at: "2026-12-13T12:00:00Z",
    items,
    summary: { total: items.length, changed: count("changed"), unchanged: count("unchanged"), unavailable: count("unavailable"), deleted: count("deleted"), no_source: count("no_source"), refused: items.filter((i) => i.reason != null).length, errors: 0, ...over },
  };
}

/** The standard result: the router and the laptop changed, one spool is unreachable, one is deleted, the flour is the same. */
const standard = (lines: Line[]) =>
  refreshOf([
    item(lines[0]!, { status: "changed", changes: [TITLE_CHANGE, LOCATION_CHANGE] }),
    item(lines[1]!, { status: "unavailable" }),
    item(lines[2]!, { status: "deleted" }),
    item(lines[3]!, {}),
    item(lines[4]!, { status: "changed", changes: [{ field: "title", label: "Title", before: "Laptop, 14 in", after: "Laptop, 15 in" }] }),
  ]);

beforeEach(() => {
  localStorage.clear();
  seedCart();
});

/** A server around five lines; `extra` overrides any route. Accepting a line raises its version, like the hub does. */
function server(extra: Record<string, unknown> = {}, over: { freshness?: string; lines?: Line[] } = {}) {
  const lines = over.lines ?? [router(), spool(), petg(), flour(), laptop()];
  const routes: Record<string, unknown> = {
    "GET /api/v1/inbox": () => inboxRead(lines, { freshness: over.freshness ?? "auto" }),
    "GET /api/v1/printers": [PRINTER_A],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id, { tape_loaded: "24mm", tape_width_mm: 24 }),
    "POST /api/v1/inbox/preview": () => pngResponse(),
    "POST /api/v1/inbox/check": (init: RequestInit) => ({ results: (JSON.parse(String(init.body)) as { items: { id: string }[] }).items.map((i) => ({ item_id: i.id, ok: true })) }),
    "POST /api/v1/inbox/refresh": () => standard(lines),
    [`POST /api/v1/inbox/refresh/${REFRESH_ID}/accept`]: (init: RequestInit) => {
      const body = JSON.parse(String(init.body)) as { items?: { item_id: string }[]; all?: boolean };
      const ids = body.all ? [lines[0]!.id, lines[4]!.id] : (body.items ?? []).map((i) => i.item_id);
      for (const l of lines) if (ids.includes(l.id)) l.version += 1;
      return { items: lines.filter((l) => ids.includes(l.id)), revision: 2 };
    },
    [`GET /api/v1/inbox/refresh/${REFRESH_ID}/items/*`]: () => pngResponse(),
    ...extra,
  };
  return { ...mockApi(routes), lines };
}
const posts = (calls: { method: string; path: string; body?: string }[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path);
const acceptPath = `/api/v1/inbox/refresh/${REFRESH_ID}/accept`;

async function refreshed() {
  const app = await renderApp({ path: "/inbox" });
  await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
  await screen.findByRole("heading", { name: /of 5 changed/ });
  return app;
}
const diffParam = (app: { router: { state: { location: { search: unknown } } } }) => (app.router.state.location.search as { diff?: string }).diff;
const openRouter = async () => {
  const list = screen.getByRole("list", { name: "Print inbox" });
  await userEvent.click(within(list).getAllByRole("button", { name: /Show changes/ })[0]!);
  return screen.findByRole("dialog", { name: "Router, rack 2" });
};

describe("refresh and diff", () => {
  it("never shows a Kept database id in the comparison of a line without a title", async () => {
    const id = "place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31";
    const bare = inboxLine("1", { title: null, snapshot: null, source_app: "kept", item_ref: id });
    server({}, { lines: [bare, spool(), petg(), flour(), laptop()] });
    await refreshed();
    const list = screen.getByRole("list", { name: "Print inbox" });
    await userEvent.click(within(list).getAllByRole("button", { name: /Show changes/ })[0]!);
    const dialog = await screen.findByRole("dialog", { name: "Untitled" });
    expect(dialog).not.toHaveTextContent("place:");
    expect(dialog).not.toHaveTextContent("0199b0a2");
  });

  it("summary sentence uses plural for each count", async () => {
    let n = 0;
    server({
      "POST /api/v1/inbox/refresh": () => {
        n += 1;
        const lines = [router(), spool(), petg(), flour(), laptop()];
        return n === 1
          ? refreshOf([item(lines[0]!, { status: "changed", changes: [TITLE_CHANGE] }), item(lines[1]!, { status: "unavailable" }), item(lines[2]!, { status: "deleted" }), item(lines[3]!, {}), item(lines[4]!, {})])
          : refreshOf([item(lines[0]!, { status: "changed", changes: [TITLE_CHANGE] }), item(lines[1]!, { status: "changed", changes: [TITLE_CHANGE] }), item(lines[2]!, { status: "unavailable" }), item(lines[3]!, { status: "unavailable" }), item(lines[4]!, { status: "deleted" })], { errors: 2 });
      },
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    expect(await screen.findByRole("heading", { name: "1 of 5 changed · 1 unreachable · 1 deleted at the source" })).toBeVisible();
    expect(screen.queryByText(/could not be checked/)).toBeNull();
    expect(within(screen.getByRole("list", { name: "Print inbox" })).getAllByText("Source unreachable")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    // Two unreachable lines are both errors of the hub here: they are told apart, not counted twice.
    // The badges cannot tell a hub error from an unreachable source, so the headline counts both the same way and the
    // errors are named as a part of them.
    expect(await screen.findByRole("heading", { name: "2 of 5 changed · 2 unreachable · 1 deleted at the source" })).toBeVisible();
    expect(screen.getByText("2 of the unreachable lines could not be checked because of an error in the hub.")).toBeVisible();
    expect(within(screen.getByRole("list", { name: "Print inbox" })).getAllByText("Source unreachable")).toHaveLength(2);
  });

  it("an ambiguous or too broad code has its own badge and count, and is no hub error", async () => {
    server({
      "POST /api/v1/inbox/refresh": () => {
        const lines = [router(), spool(), petg(), flour(), laptop()];
        return refreshOf([
          item(lines[0]!, { status: "unavailable" }),
          item(lines[1]!, { status: "unavailable", reason: "app-lookup-ambiguous" }),
          item(lines[2]!, { status: "unavailable", reason: "app-lookup-too-broad" }),
          item(lines[3]!, {}),
          item(lines[4]!, {}),
        ]);
      },
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    expect(await screen.findByRole("heading", { name: "0 of 5 changed · 1 unreachable · 2 with a code to fix" })).toBeVisible();
    const list = within(screen.getByRole("list", { name: "Print inbox" }));
    expect(list.getAllByText("Source unreachable")).toHaveLength(1);
    expect(list.getAllByText("Several matches")).toHaveLength(1);
    expect(list.getAllByText("Code too short")).toHaveLength(1);
    expect(screen.queryByText(/could not be checked/)).toBeNull(); // not an error of the hub
  });

  it("badges mark changed, unreachable and deleted lines", async () => {
    server();
    await refreshed();
    const list = screen.getByRole("list", { name: "Print inbox" });
    expect(within(list).getAllByRole("button", { name: /Show changes/ })).toHaveLength(2);
    expect(within(list).getByText("Source unreachable")).toBeVisible();
    expect(within(list).getByText("Deleted at source")).toBeVisible();
  });

  it("diff shows only changed fields with old struck and new marked", async () => {
    server();
    await refreshed();
    const dialog = await openRouter();
    const rows = within(dialog).getAllByRole("row");
    // Header row plus one row per changed field: the tag and the code are not listed.
    expect(rows).toHaveLength(3);
    const title = within(dialog).getByRole("row", { name: /Title/ });
    expect(title.querySelector("del")?.textContent).toBe("Router, rack 2");
    expect(title.querySelector("ins")?.textContent).toBe("Router, rack 3 (core)");
    expect(within(dialog).getByRole("row", { name: /Location/ }).querySelector("ins")?.textContent).toBe("Rack 3");
    expect(within(dialog).getByText(/Only changed fields are listed\./)).toBeVisible();
    // Before and after are two pictures of the label, drawn by the hub.
    expect(within(dialog).getByRole("img", { name: "Label as stored" })).toBeVisible();
    expect(within(dialog).getByRole("img", { name: "Label after accepting" })).toBeVisible();
  });

  it("accept sends ids and versions", async () => {
    const { calls, lines } = server();
    await refreshed();
    const dialog = await openRouter();
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(posts(calls, acceptPath)).toHaveLength(1));
    expect(JSON.parse(posts(calls, acceptPath)[0]!.body!)).toEqual({ items: [{ item_id: lines[0]!.id, item_version: 1 }] });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The accepted line is decided: its badge is gone, one change is left.
    expect(await screen.findByRole("button", { name: /^Accept all changes \(1\)/ })).toBeVisible();
  });

  it("accept all sends all:true", async () => {
    const { calls } = server();
    await refreshed();
    await userEvent.click(screen.getByRole("button", { name: /^Accept all changes \(2\)/ }));
    await waitFor(() => expect(posts(calls, acceptPath)).toHaveLength(1));
    expect(JSON.parse(posts(calls, acceptPath)[0]!.body!)).toEqual({ all: true });
  });

  it("accept all names the lines left when one was kept, so a kept line is not accepted", async () => {
    const { calls, lines } = server();
    await refreshed();
    const dialog = await openRouter();
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep stored data" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Accept all changes \(1\)/ }));
    await waitFor(() => expect(posts(calls, acceptPath)).toHaveLength(1));
    expect(JSON.parse(posts(calls, acceptPath)[0]!.body!)).toEqual({ items: [{ item_id: lines[4]!.id, item_version: 1 }] });
  });

  it("keep sends nothing", async () => {
    const { calls } = server();
    await refreshed();
    const before = calls.length;
    const dialog = await openRouter();
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep stored data" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Keep all" }));
    expect(posts(calls, acceptPath)).toHaveLength(0);
    // Nothing but reads followed the refresh: no write of any kind.
    expect(calls.slice(before).filter((c) => c.method !== "GET" && c.method !== "POST")).toEqual([]);
    expect(calls.slice(before).filter((c) => c.method === "POST" && !/\/(preview|check)$/.test(c.path))).toEqual([]);
    expect(screen.queryByRole("button", { name: /^Accept all changes/ })).toBeNull();
  });

  it("a 409 shows the refresh-again message and offers the button, and the diff stays open", async () => {
    const { calls } = server({ [`POST ${acceptPath}`]: () => respond(409, apiErrorBody("inbox_item_changed", "changed", {})) });
    await refreshed();
    const dialog = await openRouter();
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    expect(await within(dialog).findByText(/This item changed since the refresh\./)).toBeVisible();
    const again = within(dialog).getByRole("button", { name: "Refresh data" });
    const before = posts(calls, "/api/v1/inbox/refresh").length;
    await userEvent.click(again);
    await waitFor(() => expect(posts(calls, "/api/v1/inbox/refresh")).toHaveLength(before + 1));
  });

  it("accept all is all or nothing: the refusal is shown and nothing is marked as done", async () => {
    server({ [`POST ${acceptPath}`]: () => respond(409, apiErrorBody("inbox_item_printing", "printing", {})) });
    await refreshed();
    await userEvent.click(screen.getByRole("button", { name: /^Accept all changes \(2\)/ }));
    expect(await screen.findByText("Another device is printing one of these lines. Nothing was written. Try again in a moment.")).toBeVisible();
    expect(screen.getByRole("button", { name: /^Accept all changes \(2\)/ })).toBeEnabled();
    expect(within(screen.getByRole("list", { name: "Print inbox" })).getAllByRole("button", { name: /Show changes/ })).toHaveLength(2);
  });

  it("the preview request is repeated after an accept", async () => {
    const { calls } = server();
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Router, rack 2" }));
    await waitFor(() => expect(posts(calls, "/api/v1/inbox/preview").length).toBeGreaterThan(0));
    await userEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    await screen.findByRole("heading", { name: /of 5 changed/ });
    const dialog = await openRouter();
    const before = posts(calls, "/api/v1/inbox/preview").length;
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(posts(calls, "/api/v1/inbox/preview").length).toBeGreaterThan(before));
  });

  it("before and after values with markup render as text", async () => {
    const hostile = `<img src=x onerror=alert(1)>`;
    server({
      "POST /api/v1/inbox/refresh": () => refreshOf([item(router(), { status: "changed", changes: [{ field: "title", label: "Title", before: hostile, after: `${"y".repeat(300)}<b>bold</b>` }] })]),
    });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    await userEvent.click(await screen.findByRole("button", { name: /Show changes/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(hostile)).toBeVisible();
    expect(dialog.querySelector("img[src='x']")).toBeNull();
    expect(dialog.querySelector("b")).toBeNull();
    expect(within(dialog).getByText(/<b>bold<\/b>/).className).toContain("[overflow-wrap:anywhere]");
  });

  it("snapshot mode explains that refreshing is the only way data changes", async () => {
    server({}, { freshness: "snapshot" });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByText(/Refreshing is the only way data changes/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Refresh data" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    await screen.findByRole("heading", { name: /of 5 changed/ });
    expect(screen.getAllByText(/Refreshing is the only way data changes/).length).toBeGreaterThan(0);
  });

  it("with another freshness the summary says the print uses current data anyway", async () => {
    server();
    await refreshed();
    expect(screen.getByText(/The print uses current data anyway/)).toBeVisible();
    expect(screen.queryByText(/Refreshing is the only way data changes/)).toBeNull();
  });

  it("read-only sessions have no refresh button", async () => {
    server();
    await renderApp({ path: "/inbox", session: { ...SIGNED_IN, scope: "read" } });
    await screen.findByRole("list", { name: "Print inbox" });
    expect(screen.queryByRole("button", { name: "Refresh data" })).toBeNull();
  });

  it("a failed refresh shows the error state and keeps the list", async () => {
    server({ "POST /api/v1/inbox/refresh": () => respond(500, apiErrorBody("internal", "boom")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The data could not be refreshed. The list is unchanged.");
    expect(within(screen.getByRole("list", { name: "Print inbox" })).getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByRole("button", { name: "Refresh data" })).toBeEnabled();
  });

  it("a refresh that is already running says so", async () => {
    server({ "POST /api/v1/inbox/refresh": () => respond(409, apiErrorBody("refresh_running", "running")) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    expect(await screen.findByText("Another refresh is running. Try again in a moment.")).toBeVisible();
  });

  it("an expired refresh is told as such and offers a new one", async () => {
    server({ [`POST ${acceptPath}`]: () => respond(409, apiErrorBody("refresh_expired", "expired")) });
    await refreshed();
    await userEvent.click(screen.getByRole("button", { name: /^Accept all changes/ }));
    expect(await screen.findByText(/This refresh is too old\./)).toBeVisible();
  });

  it("Show changes opens the detail, and the badge says so", async () => {
    server();
    await refreshed();
    const list = screen.getByRole("list", { name: "Print inbox" });
    expect(within(list).getAllByRole("button", { name: /^Show changes: / })).toHaveLength(2);
  });

  it("the open detail is in the URL, and the Back button closes it as a navigation", async () => {
    const { lines } = server();
    const app = await refreshed();
    expect(diffParam(app)).toBeUndefined();
    await openRouter();
    expect(diffParam(app)).toBe(lines[0]!.id);
    await act(async () => app.router.history.back());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(diffParam(app)).toBeUndefined();
    expect(screen.getByRole("list", { name: "Print inbox" })).toBeVisible();
  });

  it("Escape and Accept take the entry that opening pushed, so Back does not show the inbox twice", async () => {
    server();
    const app = await refreshed();
    expect(app.router.history.canGoBack()).toBe(false);
    await openRouter();
    expect(app.router.history.canGoBack()).toBe(true);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(diffParam(app)).toBeUndefined();
    expect(app.router.history.canGoBack()).toBe(false);
    const dialog = await openRouter();
    expect(app.router.history.canGoBack()).toBe(true);
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(diffParam(app)).toBeUndefined();
    expect(app.router.history.canGoBack()).toBe(false);
  });

  it("a detail opened by a link has no entry of ours to take, so closing replaces it", async () => {
    const { lines } = server();
    const app = await refreshed();
    await act(async () => app.router.navigate({ to: "/inbox", search: { diff: lines[0]!.id } }));
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(diffParam(app)).toBeUndefined();
    // Not ours to take off the history (it may belong to another page): the entry was replaced, so the Back below the
    // detail is still there.
    expect(app.router.history.canGoBack()).toBe(true);
  });

  it("navigating away while the detail is open leaves nothing open behind", async () => {
    server();
    const app = await refreshed();
    await openRouter();
    await act(async () => app.router.navigate({ to: "/printers" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await act(async () => app.router.history.back());
    // Back lands on the inbox: the page is new, so there is no refresh and no sheet.
    expect(await screen.findByRole("list", { name: "Print inbox" })).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("a diff value that names no pending line shows no sheet", async () => {
    server();
    await renderApp({ path: "/inbox?diff=unknown" });
    await screen.findByRole("list", { name: "Print inbox" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("the old /cart link keeps its search parameters on the way to /inbox", async () => {
    server();
    const app = await renderApp({ path: "/cart?sheet=L4736-0001" });
    await screen.findByRole("list", { name: "Print inbox" });
    expect(app.router.state.location.pathname).toBe("/inbox");
    expect((app.router.state.location.search as { sheet?: string }).sheet).toBe("L4736-0001");
  });

  it("after Accept the focus moves to the next line's Show changes", async () => {
    server();
    await refreshed();
    const dialog = await openRouter();
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept" }));
    const next = await screen.findByRole("button", { name: "Show changes: Laptop, 14 in" });
    await waitFor(() => expect(next).toHaveFocus());
  });

  it("after Keep of the last pending line the focus moves to the summary heading", async () => {
    server({ "POST /api/v1/inbox/refresh": () => refreshOf([item(router(), { status: "changed", changes: [TITLE_CHANGE] })]) });
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    await userEvent.click(await screen.findByRole("button", { name: /Show changes/ }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Keep stored data" }));
    const heading = await screen.findByRole("heading", { name: /of 1 changed/ });
    await waitFor(() => expect(heading).toHaveFocus());
  });
});

describe("before and after pictures with only a page printer", () => {
  const pageServer = (types?: unknown[]) => {
    const lines = [router(), spool(), petg(), flour(), laptop()];
    return mockApi(
      routes({
        printers: [PAGE_PRINTER],
        types,
        extra: {
          "GET /api/v1/inbox": () => inboxRead(lines, { freshness: "auto" }),
          "POST /api/v1/inbox/refresh": () => standard(lines),
          [`GET /api/v1/inbox/refresh/${REFRESH_ID}/items/*`]: () => pngResponse(),
        },
      }),
    );
  };

  it("draws one cell of the chosen sheet type", async () => {
    const { calls } = pageServer();
    await renderApp({ path: "/inbox?sheet=L4736-0001" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    await screen.findByRole("heading", { name: /of 5 changed/ });
    const dialog = await openRouter();
    expect(await within(dialog).findByRole("img", { name: "Label as stored" })).toBeVisible();
    expect(within(dialog).getByRole("img", { name: "Label after accepting" })).toBeVisible();
    const renders = calls.filter((c) => c.path.endsWith("/render"));
    expect(renders.length).toBe(2);
    for (const r of renders) {
      const q = new URLSearchParams(r.search);
      expect(q.get("printer")).toBe(PAGE_PRINTER.id);
      expect(q.get("sheet_type")).toBe("L4736REV");
    }
  });

  it("says so when no sheet type is known", async () => {
    pageServer([]);
    await renderApp({ path: "/inbox" });
    await userEvent.click(await screen.findByRole("button", { name: "Refresh data" }));
    await screen.findByRole("heading", { name: /of 5 changed/ });
    const dialog = await openRouter();
    expect(within(dialog).getByText("Choose a sheet type to see the label before and after.")).toBeVisible();
    expect(within(dialog).queryByRole("img")).toBeNull();
  });
});
