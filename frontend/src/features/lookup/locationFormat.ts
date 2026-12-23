// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from "../../api/schema.gen";

type Hit = components["schemas"]["LookupHit"];

const factOf = (hit: Pick<Hit, "facts">, key: string): string | null => (hit.facts ?? []).find((f) => f.key === key)?.value ?? null;

/**
 * A name that starts with `code` as `code - title` (any dash, or only a space) read as its two parts. A name that does not
 * start with the code, or only shares its first characters (`SH-A010` or `SH-A01-D03` for `SH-A01`: the code goes on
 * without a space), is all title.
 */
export function splitByCode(name: string, code: string | null): { code: string | null; title: string | null } {
  if (!code || !name.toLowerCase().startsWith(code.toLowerCase())) return { code: null, title: name };
  const rest = name.slice(code.length);
  if (rest !== "" && !/^\s/.test(rest)) return { code: null, title: name };
  const title = rest.replace(/^\s*[-–—]?\s*/, "").trim();
  return { code: name.slice(0, code.length), title: title === "" ? null : title };
}

/** The code of a location hit (its `code` fact) and what follows it in the name. */
export const splitLocationName = (hit: Pick<Hit, "name" | "facts">) => splitByCode(hit.name, factOf(hit, "code"));

/** The parent's name and the count of assets a location hit carries; each is `null` when the app did not send it. */
export function locationNumbers(hit: Pick<Hit, "facts">): { parent: string | null; assets: number | null } {
  const count = factOf(hit, "asset_count");
  return { parent: factOf(hit, "parent"), assets: count !== null && /^\d+$/.test(count) ? Number(count) : null };
}

/**
 * Where an asset stands, but only when that is not the location the page is about: with the sub-locations on, an asset of
 * a child shows the child's code after its tag and model; the assets of the location itself show nothing.
 */
export function assetPlace(asset: Pick<Hit, "location">, location: Pick<Hit, "name" | "facts">): string | null {
  const place = asset.location?.trim();
  if (!place) return null;
  return place === location.name || place === factOf(location, "code") ? null : place;
}

/** The rows a page shows (1-based, `0` for an empty list) and how many pages the list has. */
export function pageWindow(page: number, pageSize: number, total: number): { from: number; to: number; pages: number } {
  if (total <= 0) return { from: 0, to: 0, pages: 1 };
  return { from: (page - 1) * pageSize + 1, to: Math.min(page * pageSize, total), pages: Math.ceil(total / pageSize) };
}
