// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { INFO } from "./test-utils";

/** The backend's one capability table (ADR 0077), read as text: the fixture below must not drift from it. */
const TABLE = readFileSync(resolve(process.cwd(), "../backend/app/integrations/capabilities.py"), "utf8");

function backendCapabilities(name: string): Record<string, boolean> {
  const row = new RegExp(`"${name}": Capabilities\\(([^)]*)\\)`).exec(TABLE)?.[1];
  if (row === undefined) throw new Error(`${name} is not in capabilities.py`);
  const caps: Record<string, boolean> = { label_defaults: false };
  for (const [, key, value] of row.matchAll(/(\w+)=(True|False)/g)) caps[key!] = value === "True";
  return caps;
}

describe("the shared /info fixture mirrors the backend capability table", () => {
  it("every fixture integration has the capabilities of capabilities.py", () => {
    expect(INFO.integrations.length).toBeGreaterThan(0);
    for (const entry of INFO.integrations) {
      const caps = backendCapabilities(entry.name);
      expect({ lookup: entry.lookup, search: entry.search, searchable: entry.searchable, details: entry.details, asn: entry.asn, label_defaults: entry.label_defaults }, entry.name).toEqual({
        lookup: caps.lookup,
        search: caps.search,
        searchable: caps.search, // searchable is the same backend fact as search
        details: caps.details,
        asn: caps.asn,
        label_defaults: caps.label_defaults,
      });
    }
  });
});
