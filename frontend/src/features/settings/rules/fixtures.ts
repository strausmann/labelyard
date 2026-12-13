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
    "GET /api/v1/admin/printers": [TAPE_PRINTER, PAGE_ADMIN_PRINTER],
    "GET /api/v1/sheet-types": [SHEET_TYPE],
  };
  return { state, routes };
}
