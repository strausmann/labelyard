// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import type { Fact } from "./details";
import { formatFact, groupRows, lowerFirst, visibleFacts } from "./detailsFormat";

const fact = (kind: Fact["kind"], value: string | null, over: Partial<Fact> = {}): Fact => ({ key: "k", label: "L", kind, person: false, value, ...over });
const flat = (s: string) => s.replace(/\s/g, " ");

describe("formatFact (1.9.0 P4)", () => {
  it("formats money from value and currency in each language", () => {
    expect(flat(formatFact(fact("money", "1249.00", { currency: "EUR" }), "en"))).toBe("EUR 1,249.00");
    expect(flat(formatFact(fact("money", "1249.00", { currency: "EUR" }), "de"))).toBe("1.249,00 EUR");
  });

  it("formats money without a currency as a plain amount, and keeps text that is no number", () => {
    expect(formatFact(fact("money", "1249.5"), "en")).toBe("1,249.50");
    expect(formatFact(fact("money", "on request"), "en")).toBe("on request");
  });

  it("falls back to a plain amount for a currency code Intl does not know", () => {
    expect(formatFact(fact("money", "5", { currency: "??" }), "en")).toBe("5.00");
  });

  it("formats a date-only value without a day shift, and a date-time in the viewer's zone", () => {
    expect(formatFact(fact("date", "2025-03-14"), "en")).toBe("14 Mar 2025");
    expect(formatFact(fact("date", "2025-03-14"), "de")).toBe("14.03.2025");
    expect(formatFact(fact("date", "2025-03-14T00:30:00Z"), "en")).toMatch(/1[345] Mar 2025/);
  });

  describe("in a time zone west of UTC", () => {
    // A calendar day read as midnight UTC is the evening before in New York: a naive `new Date("2025-03-14")` shown in
    // the local zone reads 13 Mar. The runner's own zone (UTC or Berlin) cannot show that, so the zone is set here.
    beforeAll(() => vi.stubEnv("TZ", "America/New_York"));
    afterAll(() => vi.unstubAllEnvs());

    it("the zone is really west of UTC (control: a naive read shifts the day)", () => {
      expect(new Date("2025-03-14").getDate()).toBe(13);
    });

    it("a date-only value keeps its day", () => {
      expect(formatFact(fact("date", "2025-03-14"), "en")).toBe("14 Mar 2025");
      expect(formatFact(fact("date", "2025-03-14"), "de")).toBe("14.03.2025");
      expect(formatFact(fact("date", "2025-01-01"), "en")).toBe("1 Jan 2025");
    });
  });

  it("keeps a date it cannot read as it came", () => {
    expect(formatFact(fact("date", "soon"), "en")).toBe("soon");
  });

  it("formats a bare number as a quantity and leaves a number with a unit alone", () => {
    expect(formatFact(fact("quantity", "1234"), "en")).toBe("1,234");
    expect(formatFact(fact("quantity", "1234"), "de")).toBe("1.234");
    expect(formatFact(fact("quantity", "750 g"), "en")).toBe("750 g");
  });

  it("returns text and badges unchanged", () => {
    expect(formatFact(fact("text", "Dell"), "en")).toBe("Dell");
    expect(formatFact(fact("badge", "Deployed"), "en")).toBe("Deployed");
  });
});

describe("visibleFacts (1.9.0 P4)", () => {
  it("drops facts without a value but keeps a person fact, which is the masked row", () => {
    const rows = visibleFacts([fact("text", "a"), fact("text", null), fact("text", "  "), fact("text", null, { key: "p", person: true })], []);
    expect(rows.map((r) => r.fact.key)).toEqual(["k", "p"]);
    expect(rows.map((r) => r.masked)).toEqual([false, true]);
  });

  it("masks every fact whose key is restricted, even one that carries a value", () => {
    const [row] = visibleFacts([fact("text", "Canary Person", { key: "assigned_to", person: true })], ["assigned_to"]);
    expect(row?.masked).toBe(true);
  });
});

describe("lowerFirst (1.9.0 P4)", () => {
  it("lowers the first letter of a phrase and leaves dates alone", () => {
    expect(lowerFirst("Just now", "en")).toBe("just now");
    expect(lowerFirst("Gerade eben", "de")).toBe("gerade eben");
    expect(lowerFirst("8 Dec, 17:05", "en")).toBe("8 Dec, 17:05");
    expect(lowerFirst("", "en")).toBe("");
  });
});

describe("groupRows (1.9.0 P4)", () => {
  const row = (key: string, value: string | null, over: Partial<Fact> = {}, masked = false) => ({ fact: fact("text", value, { key, ...over }), masked });
  const kinds = (rows: ReturnType<typeof groupRows>) => rows.map((r) => `${r.kind}:${r.main.key}${r.extra ? `+${r.extra.key}` : ""}`);

  it("joins the place with the default place, the person with the checkout day and the purchase date with the cost", () => {
    const rows = groupRows([
      row("assigned_to", "Sam Example", { person: true }),
      row("checked_out", "2026-11-03"),
      row("location", "Office"),
      row("default_location", "Store"),
      row("purchase_date", "2025-03-14"),
      row("purchase_cost", "1249.00"),
    ]);
    expect(kinds(rows)).toEqual(["assigned:assigned_to+checked_out", "location:location+default_location", "purchase:purchase_date+purchase_cost"]);
  });

  it("keeps one fact of a pair as its own row with its own label", () => {
    expect(kinds(groupRows([row("default_location", "Store")]))).toEqual(["single:default_location"]);
    expect(kinds(groupRows([row("purchase_cost", "5")]))).toEqual(["single:purchase_cost"]);
    expect(kinds(groupRows([row("purchase_date", "2025-03-14")]))).toEqual(["single:purchase_date"]);
    expect(kinds(groupRows([row("location", "Office")]))).toEqual(["single:location"]);
    expect(kinds(groupRows([row("checked_out", "2026-11-03")]))).toEqual(["single:checked_out"]);
  });

  it("leaves the order of the other rows alone and never shows a checkout day beside a masked person", () => {
    const rows = groupRows([row("model", "Dell"), row("assigned_to", null, { person: true }, true), row("checked_out", "2031-07-19"), row("status", "Deployed")]);
    expect(kinds(rows)).toEqual(["single:model", "single:assigned_to", "single:status"]);
    expect(rows[1]?.masked).toBe(true);
    expect(JSON.stringify(rows)).not.toContain("2031-07-19");
  });

  it("joins a pair whatever order the facts arrive in, and shows each fact once", () => {
    const reversed = groupRows([row("default_location", "Store"), row("purchase_cost", "1249.00"), row("checked_out", "2026-11-03"), row("location", "Office"), row("purchase_date", "2025-03-14"), row("assigned_to", "Sam Example", { person: true })]);
    // the joined row sits where its first fact is; the second fact is not drawn again
    expect(kinds(reversed)).toEqual(["location:location+default_location", "purchase:purchase_date+purchase_cost", "assigned:assigned_to+checked_out"]);
  });

  it("drops the checkout day when it comes before a masked person", () => {
    const rows = groupRows([row("checked_out", "2031-07-19"), row("assigned_to", null, { person: true }, true)]);
    expect(kinds(rows)).toEqual(["single:assigned_to"]);
    expect(JSON.stringify(rows)).not.toContain("2031-07-19");
  });
});
