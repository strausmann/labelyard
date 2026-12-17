// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Test-only fixtures: a fake `/api/v1/print-rules` that behaves like the server (version check, order, writes). */

import type { components } from "../../../api/schema.gen";
import { ADMIN_PRINTER, apiErrorBody, respond, SHEET_TYPE } from "../../test-api";

type Schemas = components["schemas"];
export type RuleFixture = Schemas["RuleRead"];
export type DecisionFixture = Schemas["Decision"];

export const RULE_IDS = {
  stock: "10000000-0000-4000-8000-000000000001",
  chore: "10000000-0000-4000-8000-000000000002",
  skip: "10000000-0000-4000-8000-000000000003",
  hidden: "10000000-0000-4000-8000-000000000004",
} as const;

export const TAPE_PRINTER = { ...ADMIN_PRINTER };
export const PAGE_ADMIN_PRINTER = { ...ADMIN_PRINTER, id: "33333333-3333-4333-8333-333333333333", name: "Office laser", slug: "office-laser", backend: "ipp" };

const decision = (over: Partial<DecisionFixture> = {}): DecisionFixture => ({ target: "inbox", printer: null, sheet_type: null, layout: { kind: "content_type", content_type: "qr_two_lines" }, cut: "printer_default", copies: 1, ...over });

export const rule = (id: string, position: number, over: Partial<RuleFixture> = {}): RuleFixture => ({
  id,
  position,
  name: null,
  enabled: true,
  conditions: [],
  outcome: { kind: "print", decisions: [decision()] },
  source: "user",
  unreachable: false,
  ...over,
});

export const GROCY_PROPERTIES: Schemas["PropertyRead"][] = [
  {
    name: "label_type",
    type: "enum",
    label: "Label type",
    choices: ["product", "stock_entry", "chore", "battery", "recipe"],
    operators: [
      { name: "is", value: "one" },
      { name: "is_not", value: "one" },
      { name: "is_one_of", value: "list" },
      { name: "is_none_of", value: "list" },
    ],
  },
  {
    name: "name",
    type: "text",
    label: "Name",
    choices: [],
    operators: [
      { name: "is", value: "one" },
      { name: "is_not", value: "one" },
      { name: "is_one_of", value: "list" },
      { name: "is_none_of", value: "list" },
      { name: "contains", value: "one" },
      { name: "starts_with", value: "one" },
      { name: "is_set", value: "none" },
    ],
  },
  {
    name: "entity_id",
    type: "number",
    label: "Grocy ID",
    choices: [],
    operators: [
      { name: "is", value: "one" },
      { name: "is_not", value: "one" },
      { name: "lt", value: "one" },
      { name: "le", value: "one" },
      { name: "gt", value: "one" },
      { name: "ge", value: "one" },
      { name: "is_set", value: "none" },
    ],
  },
  { name: "is_gift", type: "bool", label: "Gift", choices: [], operators: [{ name: "is", value: "one" }] },
];

export const defaultRules = (): RuleFixture[] => [
  rule(RULE_IDS.stock, 0, {
    source: "migration",
    conditions: [{ property: "label_type", op: "is", value: "stock_entry" }],
    outcome: { kind: "print", decisions: [decision({ target: "print_now", printer: "office-laser", sheet_type: SHEET_TYPE.key, layout: { kind: "content_type", content_type: "qr_three_lines" } })] },
  }),
  rule(RULE_IDS.chore, 1, {
    source: "migration",
    conditions: [{ property: "label_type", op: "is_one_of", value: ["chore", "battery"] }],
    outcome: { kind: "print", decisions: [decision()] },
  }),
  rule(RULE_IDS.skip, 2, {
    name: "Skip test labels",
    conditions: [
      { property: "name", op: "contains", value: "test" },
      { property: "label_type", op: "is", value: "product" },
    ],
    outcome: { kind: "skip" },
  }),
  rule(RULE_IDS.hidden, 3, { unreachable: true, conditions: [{ property: "label_type", op: "is", value: "recipe" }] }),
];

export interface FakeRulesState {
  version: number;
  rules: RuleFixture[];
  default: DecisionFixture;
  preset: boolean;
}

/**
 * A fake rules API with the server's contract: every write carries the integration's `version`; a stale one answers
 * `409 rules_changed`; a write bumps the version. Returns the routes for `mockApi` and the live state.
 */
export function fakeRules(seed: Partial<FakeRulesState> = {}) {
  const state: FakeRulesState = { version: 3, rules: defaultRules(), default: decision(), preset: false, ...seed };
  const integration = (): Schemas["IntegrationRulesRead"] => ({
    integration: "grocy",
    display_name: "Grocy",
    properties: GROCY_PROPERTIES,
    layouts: ["qr_only", "qr_one_line", "qr_two_lines", "qr_three_lines"],
    layout_kind: "content_type",
    copies_from_source: false,
    version: state.version,
    preset: state.preset,
    default: state.default,
    rules: state.rules.map((r, position) => ({ ...r, position })),
  });
  const stale = (version: unknown) => (version === state.version ? null : respond(409, apiErrorBody("rules_changed", "The rules changed since you loaded them.", { version: state.version })));
  const body = (init: RequestInit) => JSON.parse(String(init.body)) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const routes = {
    "GET /api/v1/print-rules": () => ({ integrations: [integration()], layout_kinds: ["content_type"] }),
    "PUT /api/v1/print-rules/grocy/order": (init: RequestInit) => {
      const b = body(init);
      const refused = stale(b.version);
      if (refused) return refused;
      state.rules = (b.ids as string[]).map((id) => state.rules.find((r) => r.id === id)!);
      state.version += 1;
      return integration();
    },
    "POST /api/v1/print-rules/grocy/rules": (init: RequestInit) => {
      const b = body(init);
      const refused = stale(b.version);
      if (refused) return refused;
      state.rules = [...state.rules, rule(`20000000-0000-4000-8000-00000000000${state.rules.length}`, state.rules.length, { ...b.rule, unreachable: false, source: "user" })];
      state.version += 1;
      return respond(201, integration());
    },
    "PATCH /api/v1/print-rules/grocy/rules/*": (init: RequestInit, url: URL) => {
      const b = body(init);
      const refused = stale(b.version);
      if (refused) return refused;
      const id = url.pathname.split("/").pop();
      state.rules = state.rules.map((r) => (r.id === id ? { ...r, ...b.rule } : r));
      state.version += 1;
      return integration();
    },
    "DELETE /api/v1/print-rules/grocy/rules/*": (_init: RequestInit, url: URL) => {
      const refused = stale(Number(url.searchParams.get("version")));
      if (refused) return refused;
      const id = url.pathname.split("/").pop();
      state.rules = state.rules.filter((r) => r.id !== id);
      state.version += 1;
      return integration();
    },
    "PUT /api/v1/print-rules/grocy/default": (init: RequestInit) => {
      const b = body(init);
      const refused = stale(b.version);
      if (refused) return refused;
      state.default = b.decision;
      state.preset = false;
      state.version += 1;
      return integration();
    },
    "GET /api/v1/admin/printers": [TAPE_PRINTER, PAGE_ADMIN_PRINTER],
    "GET /api/v1/sheet-types": [SHEET_TYPE],
  };
  return { state, routes };
}

type TesterResultFixture = Schemas["TesterResultRead"];

/** What the tester answers for a stock entry: rule 1 wins, the others do not fit, the last one is never reached. */
export const testerResult = (over: Partial<TesterResultFixture> = {}): TesterResultFixture => ({
  integration: "grocy",
  properties: { label_type: "stock_entry", name: "Wheat flour 1 kg", entity_id: 5 },
  rules: [
    { id: RULE_IDS.stock, position: 0, name: null, enabled: true, matched: true, first_failing: null, unreachable: false },
    { id: RULE_IDS.chore, position: 1, name: null, enabled: true, matched: false, first_failing: { index: 0, property: "label_type", op: "is_one_of" }, unreachable: false },
    { id: RULE_IDS.skip, position: 2, name: "Skip test labels", enabled: true, matched: false, first_failing: { index: 0, property: "name", op: "contains" }, unreachable: false },
    { id: RULE_IDS.hidden, position: 3, name: null, enabled: true, matched: false, first_failing: { index: 0, property: "label_type", op: "is" }, unreachable: true },
  ],
  winner: { kind: "rule", rule_id: RULE_IDS.stock },
  outcome: "print",
  decisions: [
    {
      target: "print_now",
      printer: "office-laser",
      printer_name: "Office laser",
      sheet_type: SHEET_TYPE.key,
      layout: { kind: "content_type", content_type: "qr_three_lines" },
      cut: "printer_default",
      copies: 1,
      summary: "Print now on Office laser",
    },
  ],
  warnings: [{ code: "rule_unreachable", rule_id: RULE_IDS.hidden }],
  ...over,
});

export const CALL_IDS = { parked: "40000000-0000-4000-8000-000000000001", printed: "40000000-0000-4000-8000-000000000002", rejected: "40000000-0000-4000-8000-000000000003" } as const;

export const webhookCall = (id: string, over: Partial<Schemas["WebhookCallSummary"]> = {}): Schemas["WebhookCallSummary"] => ({
  id,
  received_at: "2026-12-12T17:41:00Z",
  route: "grocy/label",
  integration: "grocy",
  authenticated: true,
  http_status: 202,
  outcome: "parked",
  reason: null,
  duration_ms: 20,
  inbox_item_count: 1,
  job_count: 0,
  key_id: null,
  key_name: null,
  replay_of: null,
  final_status: { items: [], jobs: [] },
  ...over,
});

/* ---- Kept (1.9.0 P5a, #489): the seven properties, the invented samples and a fake rules API for the Kept source ---- */

const TEXT_OPS = [
  { name: "is", value: "one" },
  { name: "is_not", value: "one" },
  { name: "is_one_of", value: "list" },
  { name: "is_none_of", value: "list" },
  { name: "contains", value: "one" },
  { name: "starts_with", value: "one" },
  { name: "is_set", value: "none" },
  { name: "is_not_set", value: "none" },
] as const;

/** The seven properties of a Kept delivery, in the order the server lists them. */
export const KEPT_RULE_PROPERTIES: Schemas["PropertyRead"][] = [
  { name: "kind", type: "enum", label: "Kind", choices: ["thing", "container", "place"], operators: [{ name: "is", value: "one" }, { name: "is_not", value: "one" }, { name: "is_one_of", value: "list" }, { name: "is_none_of", value: "list" }] },
  { name: "type", type: "text", label: "Type", choices: [], operators: [...TEXT_OPS] },
  { name: "place_kind", type: "text", label: "Place kind", choices: [], operators: [...TEXT_OPS] },
  { name: "location", type: "text", label: "Location", choices: [], operators: [...TEXT_OPS] },
  { name: "tags", type: "text", label: "Tags", choices: [], operators: [...TEXT_OPS] },
  {
    name: "copies",
    type: "number",
    label: "Copies",
    choices: [],
    operators: [{ name: "is", value: "one" }, { name: "is_not", value: "one" }, { name: "lt", value: "one" }, { name: "le", value: "one" }, { name: "gt", value: "one" }, { name: "ge", value: "one" }],
  },
  { name: "params", type: "text", label: "Params", choices: [], operators: [...TEXT_OPS] },
];

const keptBody = (kind: string, code: string, over: Record<string, unknown>) => ({
  event: "label.print",
  kind,
  id: "0190f3a2-5b7c-7d10-9e21-3c4d5e6f7a8b",
  short_code: code,
  label_url: `https://kept.example.invalid/l/${code}`,
  location: { id: "0190f3a2-0000-7000-8000-000000000001", name: "Home" },
  copies: 1,
  params: {},
  test: true,
  ...over,
});

/** The invented samples `GET /api/v1/print-rules` lists for Kept (one per kind). */
export const KEPT_SAMPLES: Schemas["SampleRead"][] = [
  { key: "thing", payload: keptBody("thing", "K7D2QX", { name: "Cordless drill", path: ["Home", "Garage", "Shelf 2"], details: { type: "Power tool", tags: ["tools"] } }) },
  { key: "container", payload: keptBody("container", "C4F8WM", { name: "Storage box", copies: 2, path: ["Home", "Garage", "Shelf 2"], details: { type: "Box", tags: ["outdoor", "camping"] } }) },
  { key: "place", payload: keptBody("place", "P3H9ZT", { name: "Shelf 2", path: ["Home", "Garage", "Shelf 2"], details: { place_kind: "shelf", tags: [] } }) },
];

export const KEPT_RULE_IDS = { things: "50000000-0000-4000-8000-000000000001", boxes: "50000000-0000-4000-8000-000000000002" } as const;

/** What a Kept decision stores for the Kept style, and what the migration stores for an rc.2 `qr_two_lines` rule. */
export const KEPT_STYLE_LAYOUT = { kind: "kept_style", style: "kept", orientation: "auto" };
export const KEPT_MIGRATED_LAYOUT = { kind: "kept_style", style: "classic", classic: { content_type: "qr_two_lines" } };

export interface FakeKeptState {
  version: number;
  rules: RuleFixture[];
  default: DecisionFixture;
}

/**
 * A fake rules API with Kept as the only integration: the seven properties, three samples, copies set by the sender.
 * Writes check the version like the server; the created rule is stored as the request sent it.
 */
export function fakeKeptRules(seed: Partial<FakeKeptState> = {}) {
  const state: FakeKeptState = {
    version: 1,
    // The preset of a source of styles names no layout: the kind's own style prints.
    default: decision({ layout: null }),
    rules: [
      rule(KEPT_RULE_IDS.things, 0, {
        name: "Things on the roll",
        conditions: [{ property: "kind", op: "is", value: "thing" }],
        outcome: { kind: "print", decisions: [decision({ target: "print_now", printer: TAPE_PRINTER.slug, layout: KEPT_STYLE_LAYOUT })] },
      }),
      // A rule the 1.9.0 migration wrote from an rc.2 layout: the style Classic with the stored content type, no preset.
      rule(KEPT_RULE_IDS.boxes, 1, {
        name: "Boxes wait for a sheet",
        source: "migration",
        conditions: [{ property: "kind", op: "is", value: "container" }],
        outcome: { kind: "print", decisions: [decision({ layout: KEPT_MIGRATED_LAYOUT })] },
      }),
    ],
    ...seed,
  };
  const integration = (): Schemas["IntegrationRulesRead"] => ({
    integration: "kept",
    display_name: "Kept",
    properties: KEPT_RULE_PROPERTIES,
    // A source of styles (Kept): the six styles, the directions and Classic's two choices, no generic layouts.
    layouts: [],
    layout_kind: "kept_style",
    styles: ["kept", "name_first", "headline", "kind_bar", "tower", "classic"],
    directions: ["auto", "across", "along"],
    classic_content_types: ["qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only"],
    classic_presets: ["compact", "small_qr", "standard"],
    copies_from_source: true,
    samples: KEPT_SAMPLES,
    version: state.version,
    preset: false,
    default: state.default,
    rules: state.rules.map((r, position) => ({ ...r, position })),
  });
  const body = (init: RequestInit) => JSON.parse(String(init.body)) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const routes = {
    "GET /api/v1/print-rules": () => ({ integrations: [integration()], layout_kinds: ["content_type"] }),
    "POST /api/v1/print-rules/kept/rules": (init: RequestInit) => {
      const b = body(init);
      if (b.version !== state.version) return respond(409, apiErrorBody("rules_changed", "The rules changed since you loaded them.", { version: state.version }));
      state.rules = [...state.rules, rule(`50000000-0000-4000-8000-0000000000${10 + state.rules.length}`, state.rules.length, { ...b.rule, unreachable: false, source: "user" })];
      state.version += 1;
      return respond(201, integration());
    },
    "PATCH /api/v1/print-rules/kept/rules/*": (init: RequestInit, url: URL) => {
      const b = body(init);
      if (b.version !== state.version) return respond(409, apiErrorBody("rules_changed", "The rules changed since you loaded them.", { version: state.version }));
      const id = url.pathname.split("/").pop();
      state.rules = state.rules.map((r) => (r.id === id ? { ...r, ...b.rule } : r));
      state.version += 1;
      return integration();
    },
    "GET /api/v1/admin/printers": [TAPE_PRINTER, PAGE_ADMIN_PRINTER],
    "GET /api/v1/sheet-types": [SHEET_TYPE],
  };
  return { state, routes };
}

/** What the tester answers for a Kept container: the box rule wins, the label is drawn from the first decision. */
export const keptTesterResult = (over: Partial<TesterResultFixture> = {}): TesterResultFixture => ({
  integration: "kept",
  properties: { kind: "container", type: "Box", location: "Home", tags: "outdoor, camping", copies: 2, params: "" },
  rules: [
    { id: KEPT_RULE_IDS.things, position: 0, name: "Things on the roll", enabled: true, matched: false, first_failing: { index: 0, property: "kind", op: "is" }, unreachable: false },
    { id: KEPT_RULE_IDS.boxes, position: 1, name: "Boxes wait for a sheet", enabled: true, matched: true, first_failing: null, unreachable: false },
  ],
  winner: { kind: "rule", rule_id: KEPT_RULE_IDS.boxes },
  outcome: "print",
  decisions: [
    { target: "inbox", printer: null, printer_name: null, sheet_type: null, layout: KEPT_STYLE_LAYOUT, cut: "printer_default", copies: 1, summary: "Print in the inbox", content_type: "qr_three_lines" },
  ],
  warnings: [],
  label: { items: [], secondary: ["Stackbox 22 l", "Kept C4F-8WM"], primary_id: "Camping gear box", title: "Stackbox 22 l", qr_payload: "https://kept.example.invalid/t/C4F8WM" },
  label_content_type: "qr_three_lines",
  label_blocked: null,
  ...over,
});

export const KEPT_CALL_IDS = { test: "60000000-0000-4000-8000-000000000001", delivery: "60000000-0000-4000-8000-000000000002" } as const;
export const KEPT_TEST_PAYLOAD = { ...keptBody("thing", "K7D2QX", { name: "Cordless drill", path: ["Home"], details: { type: "Power tool", tags: [] } }) };
