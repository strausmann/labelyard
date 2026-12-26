// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { mockApi } from "../test-api";
import { asnError, asnRoutes, ASN_INFO, free, preview, summary, MINE, type RouteOptions } from "./testkit";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });
afterEach(() => vi.unstubAllGlobals());

async function openLabel(o: RouteOptions = {}) {
  const mocked = mockApi(asnRoutes(o));
  await renderApp({ path: "/asn/label", info: ASN_INFO });
  return mocked;
}

const main = () => within(screen.getByRole("main"));
/** The label texts the page shows as text (the QR codes carry the same ones). */
const shownNumbers = () => [...new Set(main().getAllByText(/^ASN\d{5}$/).map((el) => el.textContent))];

describe("the label page's example numbers", () => {
  it("are the numbers the preview really gives, not the next numbers after the first free one", async () => {
    // 107 is free, 108 and 109 are taken: the neighbours of the first free number are not examples of anything.
    const { calls } = await openLabel({
      summaries: { default: [summary(MINE, { next_free: 107, gaps: 6, highest: 460 })] },
      preview: preview({ count: 3, ends_at: 118, free: free([[107, 107], [112, 112], [118, 121]], 461), numbers: [107, 112, 118] }),
    });
    await waitFor(() => expect(shownNumbers()).toEqual(["ASN00107", "ASN00112", "ASN00118"]));
    expect(screen.queryByText("ASN00108")).toBeNull();
    expect(screen.queryByText("ASN00109")).toBeNull();
    const asked = calls.find((c) => c.method === "POST" && c.path === "/api/v1/asn/preview");
    expect(JSON.parse(asked!.body!)).toMatchObject({ count: 3, mode: "new", number_mode: "fill_gaps", complete: false });
  });

  it("counter-test: when the preview cannot be had, only the next free number is shown, never its neighbours", async () => {
    await openLabel({
      summaries: { default: [summary(MINE, { next_free: 107, gaps: 6, highest: 460 })] },
      extra: { "POST /api/v1/asn/preview": () => asnError(502, "integration_lookup_failed", "down") },
    });
    await waitFor(() => expect(shownNumbers()).toEqual(["ASN00107"]));
    expect(screen.queryByText("ASN00108")).toBeNull();
  });
});
