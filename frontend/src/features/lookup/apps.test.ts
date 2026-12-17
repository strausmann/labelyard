// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { INFO_KEY, type InfoData } from "../../app/session";
import { INFO } from "../../test-utils";
import * as apps from "./apps";
import {
  cartContentTypesFor,
  contentTypesFor,
  defaultContentTypeFor,
  isLookupAppNow,
  isSpoolLabel,
  LOOKUP_CONTENT_TYPES,
  lookupAppsNow,
  spoolLabelOffered,
  useIsLookupApp,
  useLookupApps,
} from "./apps";

const PAPERLESS: InfoData["integrations"][number] = { name: "paperless", configured: true, searchable: false, lookup: false, search: false, details: false, asn: true, label_defaults: false };
/** An integration the build does not know yet: only `/info` names it. */
const FOURTH = { name: "wiki", configured: true, searchable: true, lookup: true, search: true, details: true, asn: false, label_defaults: false } as unknown as InfoData["integrations"][number];

const clientWith = (integrations: InfoData["integrations"]) => {
  const queryClient = new QueryClient();
  queryClient.setQueryData(INFO_KEY, { ...INFO, integrations });
  return queryClient;
};
const hook = <T,>(queryClient: QueryClient, use: () => T) =>
  renderHook(use, { wrapper: ({ children }: { children: ReactNode }) => createElement(QueryClientProvider, { client: queryClient }, children) }).result.current;

describe("the lookup apps come from /info (1.9.0 P4)", () => {
  it("useLookupApps returns the apps with the lookup capability", () => {
    const apps = hook(clientWith([...INFO.integrations, FOURTH]), useLookupApps);
    expect(apps).toEqual(["snipeit", "grocy", "spoolman", "wiki"]);
  });

  it("useLookupApps does not contain paperless", () => {
    const apps = hook(clientWith([...INFO.integrations, PAPERLESS]), useLookupApps);
    expect(apps).toEqual(["snipeit", "grocy", "spoolman"]);
    expect(hook(clientWith([PAPERLESS]), useIsLookupApp)("paperless")).toBe(false);
  });

  it("useIsLookupApp follows the same list", () => {
    const is = hook(clientWith([...INFO.integrations, FOURTH]), useIsLookupApp);
    expect(is("wiki")).toBe(true);
    expect(is("grocy")).toBe(true);
    expect(is("nothing")).toBe(false);
  });

  it("lookupAppsNow reads the cached info outside React", () => {
    const client = clientWith([...INFO.integrations, PAPERLESS, FOURTH]);
    expect(lookupAppsNow(client)).toEqual(["snipeit", "grocy", "spoolman", "wiki"]);
    expect(isLookupAppNow(client, "wiki")).toBe(true);
    expect(isLookupAppNow(client, "paperless")).toBe(false);
    expect(lookupAppsNow(new QueryClient())).toEqual([]); // /info has not answered yet
  });

  it("an app without a translated name shows its product name", () => {
    expect(apps.appNameOf("wiki" as never)).toBe("wiki");
    i18n.loadAndActivate({ locale: "en", messages: {} });
    expect(apps.appNameOf("kept")).toBe("Kept"); // a known integration has its product name
  });
});

describe("content types per app (#346, #493, #503)", () => {
  it("offers exactly Classic, Tower and Swatch for spoolman, and no generic template", () => {
    expect(contentTypesFor("spoolman")).toEqual(["spool_classic", "spool_tower", "spool_swatch"]);
    for (const generic of LOOKUP_CONTENT_TYPES) {
      expect(contentTypesFor("spoolman")).not.toContain(generic);
      expect(contentTypesFor("spoolman", { backend: "brother_ql", tapeMm: 62 })).not.toContain(generic);
    }
  });

  it.each([
    ["QL 29 mm", { backend: "brother_ql", tapeMm: 29 }, ["spool_classic", "spool_swatch"]],
    ["QL 38 mm", { backend: "brother_ql", tapeMm: 38 }, ["spool_classic", "spool_swatch"]],
    ["QL 50 mm", { backend: "brother_ql", tapeMm: 50 }, ["spool_classic", "spool_swatch"]],
    ["QL 54 mm", { backend: "brother_ql", tapeMm: 54 }, ["spool_classic", "spool_swatch"]],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["QL 102 mm", { backend: "brother_ql", tapeMm: 102 }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["P-touch 3.5 mm", { backend: "ptouch", tapeMm: 4 }, ["spool_line"]],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }, ["spool_line"]],
    ["P-touch 9 mm", { backend: "ptouch", tapeMm: 9 }, ["spool_line", "spool_two_lines"]],
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }, ["spool_classic"]],
    ["P-touch 18 mm", { backend: "ptouch", tapeMm: 18 }, ["spool_classic", "spool_tower"]],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }, ["spool_classic", "spool_tower"]],
    ["a sheet printer", { backend: "ipp" }, ["spool_classic", "spool_tower", "spool_swatch"]],
    ["no printer", undefined, ["spool_classic", "spool_tower", "spool_swatch"]],
  ] as const)("a Spoolman item offers %s: %j", (_, ctx, want) => {
    expect(contentTypesFor("spoolman", ctx)).toEqual(want);
  });

  it("a medium none of the layouts fits still offers the spool without data layout, never nothing (#503)", () => {
    expect(contentTypesFor("spoolman", { backend: "brother_ql", tapeMm: 12 })).toEqual(["spool_basic"]);
    expect(contentTypesFor("spoolman", { backend: "ptouch", tapeMm: 3 })).toEqual(["spool_basic"]);
  });

  it.each([
    ["no printer", undefined],
    ["a sheet printer", { backend: "ipp" }],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }],
    ["P-touch 24 mm", { backend: "ptouch", tapeMm: 24 }],
  ] as const)("a spool without spool data offers only Basic: %s", (_, ctx) => {
    expect(contentTypesFor("spoolman", { ...ctx, hasSwatch: false })).toEqual(["spool_basic"]);
    expect(defaultContentTypeFor("spoolman", { ...ctx, hasSwatch: false })).toBe("spool_basic");
  });

  it("the narrow layouts are never offered on a QL or on sheets", () => {
    for (const ctx of [{ backend: "brother_ql", tapeMm: 62 }, { backend: "brother_ql", tapeMm: 29 }, { backend: "ipp" }, undefined]) {
      expect(spoolLabelOffered("spool_line", ctx)).toBe(false);
      expect(spoolLabelOffered("spool_two_lines", ctx)).toBe(false);
    }
  });

  it.each([
    ["P-touch 3.5 mm", { backend: "ptouch", tapeMm: 4 }, "spool_line"],
    ["P-touch 6 mm", { backend: "ptouch", tapeMm: 6 }, "spool_line"],
    ["P-touch 9 mm", { backend: "ptouch", tapeMm: 9 }, "spool_line"],
    ["P-touch 12 mm", { backend: "ptouch", tapeMm: 12 }, "spool_classic"],
    ["QL 62 mm", { backend: "brother_ql", tapeMm: 62 }, "spool_classic"],
    ["no printer", undefined, "spool_classic"],
  ] as const)("a spool starts on %s with %s", (_, ctx, want) => {
    expect(defaultContentTypeFor("spoolman", ctx)).toBe(want);
  });

  it("swatch is never offered on P-touch tape", () => {
    for (const tapeMm of [4, 6, 9, 12, 18, 24]) {
      expect(spoolLabelOffered("spool_swatch", { backend: "ptouch", tapeMm })).toBe(false);
    }
  });

  it("while the tape is unknown every layout is offered", () => {
    expect(spoolLabelOffered("spool_swatch", { backend: "brother_ql" })).toBe(true);
    expect(spoolLabelOffered("spool_tower", { backend: "brother_ql" })).toBe(true);
  });

  it("a cart line offers its medium's layouts, the layout without spool data and always its own layout", () => {
    expect(cartContentTypesFor("spoolman", "spool_line", { backend: "ptouch", tapeMm: 9 })).toEqual(["spool_line", "spool_two_lines", "spool_basic"]);
    expect(cartContentTypesFor("spoolman", "spool_classic", { backend: "brother_ql", tapeMm: 62 })).toEqual(["spool_classic", "spool_tower", "spool_swatch", "spool_basic"]);
    expect(cartContentTypesFor("spoolman", "spool_two_lines", undefined)).toEqual(["spool_two_lines", "spool_classic", "spool_tower", "spool_swatch", "spool_basic"]);
    expect(cartContentTypesFor("snipeit", "qr_two_lines")).toEqual(LOOKUP_CONTENT_TYPES);
  });

  it("a Spoolman spool starts on classic without any context, as the quick add from the recent list asks", () => {
    expect(defaultContentTypeFor("spoolman")).toBe("spool_classic");
  });

  it("spool_swatch is a spool label of its own and is not mapped to classic", () => {
    expect(["spool_swatch", "spool_classic", "spool_tower", "spool_line", "spool_two_lines", "spool_basic"].every(isSpoolLabel)).toBe(true);
    expect(isSpoolLabel("qr_two_lines")).toBe(false);
    expect(apps).not.toHaveProperty("canonicalContentType");
  });

  it("the client holds no start layout for Kept: the hub's per-kind defaults apply, the constant is gone", () => {
    expect(apps).not.toHaveProperty("KEPT_CONTENT_TYPE");
    expect(defaultContentTypeFor("kept")).toBe(defaultContentTypeFor("snipeit"));
    expect(contentTypesFor("kept")).toEqual(LOOKUP_CONTENT_TYPES);
    // Whether the hub decides the layout is read from /info (`label_defaults`), not from an app name.
    const info = { integrations: [{ ...FOURTH, name: "kept", label_defaults: true }, { ...FOURTH, name: "grocy", label_defaults: false }] } as unknown as InfoData;
    expect(apps.usesServerDefaults(info, "kept")).toBe(true);
    expect(apps.usesServerDefaults(info, "grocy")).toBe(false);
    expect(apps.usesServerDefaults(undefined, "kept")).toBe(false);
  });

  it("other apps do not offer the spool label", () => {
    for (const app of ["snipeit", "grocy"] as const) {
      expect(contentTypesFor(app)).toEqual(LOOKUP_CONTENT_TYPES);
      expect(contentTypesFor(app)).not.toContain("spool_classic");
      expect(defaultContentTypeFor(app)).toBe("qr_two_lines");
    }
  });
});

describe("the names of the Kept label", () => {
  it("the Kept label and its styles are named for people, in both languages", async () => {
    const { initI18n } = await import("../../i18n");
    const wrapper = ({ children }: { children: ReactNode }) => createElement(I18nProvider, { i18n }, children);
    await initI18n("en");
    const type = renderHook(() => apps.useContentTypeLabel(), { wrapper }).result.current;
    const style = renderHook(() => apps.useKeptStyleLabel(), { wrapper }).result.current;
    expect(type("kept_label")).toBe("Kept label");
    expect(["kept", "name_first", "headline", "kind_bar", "tower", "classic"].map(style)).toEqual(["Kept style", "Name first", "Headline", "Kind bar", "Tower", "Classic (rc.2)"]);
    await initI18n("de");
    const german = renderHook(() => apps.useContentTypeLabel(), { wrapper }).result.current;
    expect(german("kept_label")).toBe("Kept-Etikett");
  });
});
