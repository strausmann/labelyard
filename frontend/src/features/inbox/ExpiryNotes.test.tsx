// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { inboxLine, inboxRead, mockApi, seedCart } from "../test-api";

vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

beforeEach(() => {
  localStorage.clear();
  seedCart();
});

const EXPIRED = { id: "inbox-expired:2026-12-11T03:10:00+00:00", kind: "inbox_expired", key: "", code: "", count: 2, at: "2026-12-11T03:10:00Z" };

const expiring = (labels: number, warning = 3) => ({
  ...inboxRead([inboxLine("1")]),
  limits: { expiry_days: 30, max_items: 500, warning_days: warning },
  summary: { lines: 1, labels: 1, waiting: 0, expiring_soon: { count: labels, labels } },
});

describe("the inbox page's expiry notes (M14, P3-10)", () => {
  it("warns before lines expire, with the stored warning days", async () => {
    mockApi({ "GET /api/v1/inbox": expiring(2, 5), "GET /api/v1/notices": [] });
    await renderApp({ path: "/inbox" });
    const note = await screen.findByRole("status", { name: "2 labels expire in 5 days or less." });
    expect(note).toHaveTextContent("Lines are removed from the print inbox 30 days after they were added.");
  });

  it("says that lines expired and were removed, and stays until it is dismissed", async () => {
    mockApi({ "GET /api/v1/inbox": inboxRead([inboxLine("1")]), "GET /api/v1/notices": [EXPIRED] });
    await renderApp({ path: "/inbox" });
    const note = await screen.findByRole("status", { name: "2 labels expired and were removed." });
    expect(note).toHaveTextContent("From the print inbox");
    await userEvent.click(within(note).getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status", { name: /expired and were removed/ })).toBeNull();
  });

  it("a dismissed removal note stays away after a reload, a newer removal shows again", async () => {
    mockApi({ "GET /api/v1/inbox": inboxRead([inboxLine("1")]), "GET /api/v1/notices": [EXPIRED] });
    const first = await renderApp({ path: "/inbox" });
    await userEvent.click(await within(await screen.findByRole("status", { name: /expired and were removed/ })).findByRole("button", { name: "Dismiss" }));
    first.unmount?.();
    mockApi({ "GET /api/v1/inbox": inboxRead([inboxLine("1")]), "GET /api/v1/notices": [EXPIRED] });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("heading", { name: "Print inbox" });
    expect(screen.queryByRole("status", { name: /expired and were removed/ })).toBeNull();
    mockApi({
      "GET /api/v1/inbox": inboxRead([inboxLine("1")]),
      "GET /api/v1/notices": [EXPIRED, { ...EXPIRED, id: "inbox-expired:2026-12-12T03:10:00+00:00", count: 1, at: "2026-12-12T03:10:00Z" }],
    });
    await renderApp({ path: "/inbox" });
    expect(await screen.findByRole("status", { name: "1 label expired and was removed." })).toBeVisible();
  });

  it("shows no note when nothing expires and nothing was removed", async () => {
    mockApi({ "GET /api/v1/inbox": inboxRead([inboxLine("1")]), "GET /api/v1/notices": [] });
    await renderApp({ path: "/inbox" });
    await screen.findByRole("heading", { name: "Print inbox" });
    expect(screen.queryByRole("status", { name: /expire/ })).toBeNull();
  });
});
