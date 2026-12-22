// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg } from "@lingui/core/macro";
import { i18n } from "@lingui/core";
import { INFO_KEY, type InfoData } from "../../app/session";
import { parseLabelUrl } from "../lookup/labelUrl";
import { searchTextOf } from "./api";
import type { SearchSource } from "./registry";

/**
 * "Search all integrations for <text>": one suggestion that opens the search dialog with the text (the dialog lists every
 * integration's hits, exact matches first). Offered when an integration can list its items; the dialog itself shows the
 * results, so it is not offered there.
 */
export const allSearchSource: SearchSource = {
  id: "integration-search-all",
  // After the lookups of an identifier (order 0), before everything else.
  order: 1,
  async search(query, { queryClient, inDialog }) {
    // A pasted label link names its item: it is opened, not searched for.
    if (inDialog || searchTextOf(query) === null || parseLabelUrl(query) !== null) return [];
    const info = queryClient.getQueryData<InfoData>(INFO_KEY);
    if (!info?.integrations.some((i) => i.configured && i.searchable)) return [];
    const text = query.trim();
    return [
      {
        id: "search-all",
        group: i18n._(msg`Search across integrations`),
        title: i18n._(msg`Search all integrations for ${text}`),
        code: text,
        href: "",
        action: "search-all",
      },
    ];
  },
};
