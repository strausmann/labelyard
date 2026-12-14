// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { integrationChoices } from "./api";

describe("integrationChoices", () => {
  it("offers the integrations that call a webhook, with their product names", () => {
    expect(integrationChoices([], "")).toEqual([
      { id: "grocy", label: "Grocy" },
      { id: "spoolman", label: "Spoolman" },
    ]);
  });

  it("adds an integration that only the loaded calls name, once, and ignores calls without one", () => {
    const rows = [{ integration: "snipeit" }, { integration: null }, { integration: "snipeit" }, { integration: "grocy" }, { integration: "mystery" }];
    expect(integrationChoices(rows, "").map((c) => c.id)).toEqual(["grocy", "spoolman", "snipeit", "mystery"]);
    expect(integrationChoices(rows, "").find((c) => c.id === "snipeit")?.label).toBe("Snipe-IT");
    expect(integrationChoices(rows, "").find((c) => c.id === "mystery")?.label).toBe("mystery");
  });

  it("keeps the chosen integration in the list while its page is empty", () => {
    expect(integrationChoices([], "paperless").map((c) => c.id)).toEqual(["grocy", "spoolman", "paperless"]);
  });
});
