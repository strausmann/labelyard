// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../test-utils";
import { mockApi } from "../test-api";
import { asnError, asnRoutes, ASN_INFO, connection, DEFAULT, INVOICES, SECOND, seriesRow, summary, type RouteOptions } from "./testkit";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });
afterEach(() => vi.unstubAllGlobals());

/** `usable` finds what shows that the page works for the connection whose series were read. */
const PAGES = [
  { name: "the job page", path: "/asn/print", usable: () => screen.findByRole("radio", { name: /Mine/ }) },
  { name: "the numbers page", path: "/asn", usable: () => screen.findByRole("link", { name: "Print ASN labels" }) },
  { name: "the label page", path: "/asn/label", usable: () => screen.findByRole("heading", { name: "ASN label" }) },
] as const;

/** Connections that answer with an error until `fixed()` says otherwise. */
function brokenConnections(status: number, code: string, o: RouteOptions = {}) {
  let fixed = false;
  const routes = asnRoutes({
    ...o,
    extra: { ...o.extra, "GET /api/v1/asn/connections": () => (fixed ? [connection()] : asnError(status, code, "the hub says no")) },
  });
  return { routes, fix: () => (fixed = true) };
}

describe("a failed list of connections", () => {
  for (const page of PAGES) {
    it(`${page.name} says so and asks again on Try again, instead of an empty page`, async () => {
      const { routes, fix } = brokenConnections(500, "internal_error");
      mockApi(routes);
      await renderApp({ path: page.path, info: ASN_INFO });
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent("The Paperless connections could not be read.");
      fix();
      await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
      await waitFor(() => expect(screen.queryByText("The Paperless connections could not be read.")).toBeNull());
      expect(screen.queryByText("Paperless ASN is not available")).toBeNull();
    });
  }

  it("is told in German too", async () => {
    mockApi(brokenConnections(500, "internal_error").routes);
    await renderApp({ path: "/asn/print", info: ASN_INFO, language: "de" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Die Paperless-Verbindungen konnten nicht gelesen werden.");
    expect(screen.getByRole("button", { name: "Erneut versuchen" })).toBeVisible();
  });

  it("a refusal for the key (403) says the key may not use these pages and offers no useless retry", async () => {
    mockApi(brokenConnections(403, "insufficient_scope").routes);
    await renderApp({ path: "/asn/print", info: ASN_INFO });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This key may not use the ASN pages");
    expect(within(alert).queryByRole("button", { name: "Try again" })).toBeNull();
  });
});

describe("a failed list of series", () => {
  const TWO = {
    connections: [connection({ series_count: 1 }), connection({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1 })],
    series: { [DEFAULT]: [seriesRow()], [SECOND]: [seriesRow({ id: INVOICES, name: "Invoices" })] },
    summaries: { [DEFAULT]: [summary("5e1f0000-0000-4000-8000-000000000001")], [SECOND]: [summary(INVOICES)] },
  };

  for (const page of PAGES) {
    it(`${page.name}: the connection whose list failed is named as failed and the other one stays usable`, async () => {
      mockApi(asnRoutes({ ...TWO, extra: { [`GET /api/v1/asn/connections/${SECOND}/series`]: () => asnError(500, "internal_error", "boom") } }));
      await renderApp({ path: page.path, info: ASN_INFO });
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent("The series could not be read.");
      expect(within(alert).getByRole("button", { name: "Try again" })).toBeVisible();
      expect(await page.usable()).toBeVisible();
    });
  }
});

describe("a key without the print scope", () => {
  const READ = { ...SIGNED_IN, scope: "read" as const };

  for (const page of PAGES) {
    it(`${page.name} reads why and what is needed, and asks the hub for nothing`, async () => {
      const { calls } = mockApi(asnRoutes());
      await renderApp({ path: page.path, info: ASN_INFO, session: READ });
      expect(await screen.findByRole("heading", { name: "You need a print key" })).toBeVisible();
      expect(screen.getByText(/need a print or admin key/)).toBeVisible();
      expect(calls.filter((c) => c.path.startsWith("/api/v1/asn"))).toEqual([]);
    });
  }

  it("the sidebar offers the numbers page to a print key, never to a read key", async () => {
    mockApi(asnRoutes());
    const read = await renderApp({ path: "/", info: ASN_INFO, session: READ });
    expect(screen.queryByRole("link", { name: "Paperless ASN" })).toBeNull();
    read.unmount();
    mockApi(asnRoutes());
    await renderApp({ path: "/", info: ASN_INFO, session: { ...SIGNED_IN, scope: "print" } });
    expect((await screen.findAllByRole("link", { name: "Paperless ASN" })).length).toBeGreaterThan(0);
  });
});
