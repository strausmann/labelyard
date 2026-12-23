// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { parseGrocycode } from "./grocycode";
import { parseLabelPath, parseLabelUrl } from "../lookup/labelUrl";
import { sheetResolver } from "../sheets/resolver";
import type { ScanHit } from "./decoder";

export interface ScanResolver {
  id: string;
  match(hit: ScanHit): boolean;
  /** The in-app route the code leads to. */
  resolve(hit: ScanHit): string;
}

export interface ScanResolution {
  resolverId: string;
  route: string;
}

const resolvers = new Map<string, ScanResolver>();

/**
 * Adds a resolver (the same id replaces the earlier one); the returned function removes it.
 * Modules register theirs (a sheet, an ASN, a label code) and decide where a scan leads.
 */
export function registerScanResolver(resolver: ScanResolver): () => void {
  resolvers.set(resolver.id, resolver);
  return () => {
    if (resolvers.get(resolver.id) === resolver) resolvers.delete(resolver.id);
  };
}

/** The first resolver that claims the code; foundation ones are asked first. */
export function resolveScan(hit: ScanHit): ScanResolution | null {
  for (const resolver of resolvers.values()) {
    if (resolver.match(hit)) return { resolverId: resolver.id, route: resolver.resolve(hit) };
  }
  return null;
}

const JOB_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// A label link is read by the parser the integration start page uses, so a printed label and a
// pasted one always mean the same item. Its host is ignored.
registerScanResolver({
  id: "label-link",
  match: (hit) => parseLabelPath(hit.text) !== null,
  resolve: (hit) => {
    const label = parseLabelPath(hit.text)!;
    // Kept's link forms have no landing page in the hub: they open the lookup page of the item.
    if (label.kind === "l" || label.kind === "t" || label.kind === "p") {
      const target = parseLabelUrl(hit.text)!;
      return `/lookup/${target.app}/${encodeURIComponent(target.id)}`;
    }
    return `/${label.kind}/${encodeURIComponent(label.id)}`;
  },
});

registerScanResolver({
  id: "job-id",
  match: (hit) => JOB_ID.test(hit.text.trim()),
  resolve: (hit) => `/jobs/${hit.text.trim().toLowerCase()}`,
});

// After the foundation ones. The resolver comes from a module that does not import this one, so
// nothing runs before the registry above exists.
registerScanResolver(sheetResolver);

// A Snipe-IT location code as plain text (`loc:<code or id>`, the lookup API's own form): the location page (#236). A
// printed location label carries a link instead, which the label-link resolver above sends to the same page.
const LOCATION_TEXT = /^loc:\s*(\S.*)$/i;
registerScanResolver({
  id: "snipeit-location",
  match: (hit) => LOCATION_TEXT.test(hit.text.trim()),
  resolve: (hit) => `/loc/${encodeURIComponent(LOCATION_TEXT.exec(hit.text.trim())![1]!.trim())}`,
});

registerScanResolver({
  id: "grocycode",
  match: (hit) => parseGrocycode(hit.text) !== null,
  resolve: (hit) => {
    const code = parseGrocycode(hit.text)!;
    return code.entity === "p" ? `/product/${code.id}` : `/grocycode/${code.entity}/${code.id}`;
  },
});
