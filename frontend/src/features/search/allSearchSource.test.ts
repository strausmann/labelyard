// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { INFO_KEY, type InfoData } from "../../app/session";
import { initI18n } from "../../i18n";
import { INFO } from "../../test-utils";
import { allSearchSource } from "./allSearchSource";

const context = (integrations: InfoData["integrations"] = INFO.integrations) => {
  const queryClient = new QueryClient();
  queryClient.setQueryData(INFO_KEY, { ...INFO, integrations });
  return { queryClient };
};

describe("search across integrations as a suggestion", () => {
  it("offers one entry that opens the dialog with the text", async () => {
    await initI18n("en");
    const [entry, ...rest] = await allSearchSource.search("  teal ", context());
    expect(rest).toEqual([]);
    expect(entry).toMatchObject({ title: "Search all integrations for teal", code: "teal", action: "search-all", href: "" });
  });

  it("is offered for an identifier too, after its lookups", async () => {
    await initI18n("en");
    expect(await allSearchSource.search("AT-0107", context())).toHaveLength(1);
    expect(allSearchSource.order).toBeGreaterThan(0);
  });

  it("is not offered for a pasted label link, which names its item", async () => {
    await initI18n("en");
    expect(await allSearchSource.search("https://hub.example.invalid/asset/AT-0042", context())).toEqual([]);
  });

  it("is not offered for one character, inside the dialog, or when nothing can list its items", async () => {
    await initI18n("en");
    expect(await allSearchSource.search("t", context())).toEqual([]);
    expect(await allSearchSource.search("teal", { ...context(), inDialog: true })).toEqual([]);
    const none = INFO.integrations.map((i) => ({ ...i, searchable: false }));
    expect(await allSearchSource.search("teal", context(none))).toEqual([]);
    const unset = INFO.integrations.map((i) => ({ ...i, configured: false }));
    expect(await allSearchSource.search("teal", context(unset))).toEqual([]);
  });
});
