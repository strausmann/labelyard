// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { initI18n } from "../../i18n";
import { INFO_KEY, type InfoData } from "../../app/session";
import { INFO } from "../../test-utils";
import { lookupSource } from "./lookupSource";

const withIntegrations = (integrations: InfoData["integrations"]) => {
  const queryClient = new QueryClient();
  queryClient.setQueryData(INFO_KEY, { ...INFO, integrations });
  return { queryClient };
};
const all = (snipeit: boolean, grocy: boolean, spoolman: boolean): InfoData["integrations"] => [
  { name: "snipeit", configured: snipeit, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "grocy", configured: grocy, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
  { name: "spoolman", configured: spoolman, searchable: false, lookup: true, search: false, details: false, asn: false, label_defaults: false },
];

describe("lookup search source", () => {
  it("a number typed with # leads to the item with that number, not to an unknown one", async () => {
    await initI18n("en");
    const results = await lookupSource.search("#12", withIntegrations(all(true, true, true)));
    expect(results.map((r) => r.href)).toEqual(["/lookup/snipeit/12", "/lookup/grocy/12", "/lookup/spoolman/12"]);
  });

  it("offers one lookup per configured integration that can look an item up, as /info says", async () => {
    await initI18n("en");
    // Paperless is set up but has no item pages (`lookup` false): it is never offered.
    const integrations: InfoData["integrations"] = [
      ...INFO.integrations,
      { name: "paperless", configured: true, searchable: false, lookup: false, search: false, details: false, asn: true, label_defaults: false },
    ];
    const results = await lookupSource.search("HH-1", withIntegrations(integrations));
    const expected = integrations.filter((i) => i.configured && i.lookup).map((i) => i.name);
    expect(expected.length).toBeGreaterThanOrEqual(3);
    expect(results.map((r) => r.href)).toEqual(expected.map((name) => `/lookup/${name}/HH-1`));
  });

  it("offers a lookup in each configured integration, in navigation order", async () => {
    await initI18n("en");
    const results = await lookupSource.search("HH-AK0042", withIntegrations(all(true, true, false)));
    expect(results.map((r) => [r.title, r.href])).toEqual([
      ["Look up HH-AK0042 in Snipe-IT", "/lookup/snipeit/HH-AK0042"],
      ["Look up HH-AK0042 in Grocy", "/lookup/grocy/HH-AK0042"],
    ]);
  });

  it("leaves a name to the search across integrations, for the integrations that can list their items", async () => {
    await initI18n("en");
    const mixed: InfoData["integrations"] = INFO.integrations.map((i) => (i.name === "grocy" ? { ...i, searchable: false } : i));
    // A name: only the integration without a listing keeps its lookup; the others are searched.
    expect((await lookupSource.search("teal", withIntegrations(mixed))).map((r) => r.href)).toEqual(["/lookup/grocy/teal"]);
    // An identifier is still offered everywhere: its item may be one that no search lists.
    expect((await lookupSource.search("AT-0107", withIntegrations(mixed))).map((r) => r.href)).toHaveLength(3);
    // So is a text that may be one: no space and a digit in it, in a format the hub does not know by shape.
    expect((await lookupSource.search("HH-AK0042", withIntegrations(mixed))).map((r) => r.href)).toHaveLength(3);
    // A phrase with a digit in it is a name.
    expect((await lookupSource.search("laptop 14", withIntegrations(mixed))).map((r) => r.href)).toEqual(["/lookup/grocy/laptop%2014"]);
    // Too short to search: the lookups stay.
    expect((await lookupSource.search("t", withIntegrations(mixed))).map((r) => r.href)).toHaveLength(3);
  });

  it("offers nothing for an integration that is not set up", async () => {
    await initI18n("en");
    expect(await lookupSource.search("42", withIntegrations(all(false, false, false)))).toEqual([]);
    const only = await lookupSource.search("42", withIntegrations(all(false, false, true)));
    expect(only.map((r) => r.href)).toEqual(["/lookup/spoolman/42"]);
  });

  it("encodes the value in the link", async () => {
    await initI18n("en");
    const [first] = await lookupSource.search("loc:17 a/b", withIntegrations(all(true, false, false)));
    expect(first?.href).toBe("/lookup/snipeit/loc%3A17%20a%2Fb");
  });

  it("a pasted label link goes straight to the item it names", async () => {
    await initI18n("en");
    const results = await lookupSource.search("https://hub.example.invalid/spool/5", withIntegrations(all(true, true, true)));
    expect(results).toHaveLength(1);
    expect(results[0]?.href).toBe("/lookup/spoolman/5");
    expect(results[0]?.title).toBe("Open 5 in Spoolman");
  });

  it("a label link into an app that is not set up offers nothing", async () => {
    await initI18n("en");
    expect(await lookupSource.search("https://hub.example.invalid/spool/5", withIntegrations(all(true, true, false)))).toEqual([]);
  });

  it("sorts first, so the lookups stay above printers and jobs", () => {
    expect(lookupSource.order).toBeLessThan(10);
  });
});
