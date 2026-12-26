// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { vi } from "vitest";
import type { components } from "../api/schema.gen";

export const PRINTER_A = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "Workshop PT-P750W",
  slug: "workshop-pt",
  model: "PT-P750W",
  backend: "ptouch",
  connection: { host: "192.0.2.10", port: 9100 },
  enabled: true,
  paused: false,
  wiring: "wired" as const,
  created_at: "2026-11-01T08:00:00Z",
  updated_at: "2026-11-01T08:00:00Z",
};
export const PRINTER_B = {
  ...PRINTER_A,
  id: "22222222-2222-4222-8222-222222222222",
  name: "Office QL-820NWB",
  slug: "office-ql",
  model: "QL-820NWB",
  backend: "brother_ql",
  connection: { host: "Printer-B.Example.invalid", port: 9100 },
  paused: true,
};

export const status = (printerId: string, over: Record<string, unknown> = {}) => ({
  printer_id: printerId,
  online: true,
  captured_at: "2026-11-04T10:00:00Z",
  error_state: null,
  error_flags: [],
  last_error: null,
  last_probe_age_s: 4,
  stale: false,
  polled: true,
  identity_mismatch: false,
  roll_prompt: false,
  note: null,
  tape_loaded: "12mm laminated",
  tape_width_mm: 12,
  tape_colour: "blue" as const,
  ...over,
});

export const job = (id: string, printerId: string, state: string, over: Record<string, unknown> = {}) => ({
  id,
  printer_id: printerId,
  template_key: "asset-label",
  state,
  payload: {},
  result: null,
  error: null,
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
  started_at: null,
  finished_at: null,
  ...over,
});

/** A handler gets the request and its URL, so a route can honour the query string the way the server does. */
type Handler = (init: RequestInit, url: URL) => unknown;

/** A non-200 JSON answer for a mocked route (return it from a handler or use it as the route value). */
export const respond = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** A PNG answer (a few bytes are enough: nothing decodes them in jsdom). */
export const pngResponse = () => new Response(new Uint8Array([137, 80, 78, 71]), { status: 200, headers: { "Content-Type": "image/png" } });
export interface Call {
  method: string;
  path: string;
  search: string;
  headers: Headers;
  body: string | undefined;
}

/**
 * Stubs `fetch` for one test. Keys are `"METHOD /path"`; a handler's return value is the JSON
 * body (`null` answers 204). Unlisted routes answer 404, so a forgotten route fails loudly.
 */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init.method ?? "GET").toUpperCase();
    calls.push({ method, path: url.pathname, search: url.search, headers: new Headers(init.headers), body: typeof init.body === "string" ? init.body : undefined });
    // A key ending in `/*` answers every path below its prefix (an exact key wins). A route value of
    // `null` is a real answer (204), so presence is tested with `in`, never with `??`.
    const exact = `${method} ${url.pathname}`;
    const wildcard = Object.keys(routes).find((k) => k.endsWith("/*") && exact.startsWith(k.slice(0, -1)));
    const key = exact in routes ? exact : wildcard;
    // Page tests that do not care how the inbox answers get the shared fake one (see `seedCart`).
    const inboxKey = [exact, `${method} ${url.pathname.replace(/\/[^/]+$/, "/*")}`].find((k) => k in sharedInbox.routes);
    const route: Handler | unknown =
      key !== undefined ? routes[key] : url.pathname.startsWith("/api/v1/inbox") && inboxKey !== undefined ? sharedInbox.routes[inboxKey] : undefined;
    if (route === undefined) {
      return new Response(JSON.stringify({ detail: "not mocked" }), { status: 404, headers: { "Content-Type": "application/json" } });
    }
    const body = typeof route === "function" ? await (route as Handler)(init, url) : route;
    if (body instanceof Response) return body;
    if (body === null) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

type SettingKind = "str" | "int" | "float" | "bool" | "url" | "secret" | "enum";
export interface SettingFixture {
  key: string;
  kind: SettingKind;
  value?: unknown;
  is_set: boolean;
  locked: boolean;
  state: "ok" | "undecryptable" | "env_secret_needs_env_url";
  choices: string[];
}

/** One `SettingView` as `GET /api/v1/settings` answers it. */
export const settingView = (key: string, kind: SettingKind, over: Partial<SettingFixture> = {}): SettingFixture => ({
  key,
  kind,
  value: kind === "secret" ? null : "",
  is_set: false,
  locked: false,
  state: "ok",
  choices: [],
  ...over,
});

/** The full list the registry produces, with obviously fake values. */
export const settingsList = (over: Record<string, Partial<SettingFixture>> = {}): SettingFixture[] =>
  [
    settingView("general.display_name", "str", { value: "Labelyard", is_set: true }),
    settingView("general.language", "enum", { value: "en", choices: ["en", "de"] }),
    settingView("general.time_zone", "str", { value: "UTC" }),
    settingView("general.public_url", "url", { value: "https://hub.example.invalid", is_set: true, locked: true }),
    settingView("integrations.snipeit.url", "url", { value: "https://assets.example.invalid", is_set: true }),
    settingView("integrations.snipeit.api_key", "secret", { is_set: true }),
    settingView("integrations.snipeit.web_url", "url", { value: "" }),
    settingView("integrations.snipeit.timeout", "float", { value: 5 }),
    settingView("integrations.snipeit.show_person_names", "bool", { value: false }),
    settingView("integrations.grocy.show_person_names", "bool", { value: false }),
    settingView("integrations.grocy.url", "url", { value: "" }),
    settingView("integrations.grocy.api_key", "secret"),
    settingView("integrations.grocy.web_url", "url", { value: "" }),
    settingView("integrations.grocy.timeout", "float", { value: 5 }),
    settingView("integrations.grocy.label.enabled", "bool", { value: false }),
    settingView("integrations.spoolman.url", "url", { value: "" }),
    settingView("integrations.spoolman.web_url", "url", { value: "" }),
    settingView("integrations.spoolman.timeout", "float", { value: 5 }),
    settingView("integrations.spoolman.auth_mode", "enum", { value: "none", choices: ["none", "basic", "header"] }),
    settingView("integrations.spoolman.username", "str", { value: "" }),
    settingView("integrations.spoolman.password", "secret"),
    settingView("integrations.spoolman.header_name", "str", { value: "" }),
    settingView("integrations.spoolman.header_value", "secret"),
    settingView("integrations.spoolman.label.nozzle_field", "str", { value: "nozzle_temperature" }),
    settingView("integrations.spoolman.label.pressure_advance_field", "str", { value: "flowdynamics" }),
    settingView("integrations.spoolman.label.flow_ratio_field", "str", { value: "flowrate" }),
    settingView("integrations.spoolman.label.drying_temp_field", "str", { value: "drying_condiftions_temp" }),
    settingView("integrations.spoolman.label.drying_time_field", "str", { value: "drying_condiftions_time" }),
    settingView("integrations.spoolman.label.title_source", "enum", { value: "material", choices: ["material", "name"] }),
    settingView("integrations.kept.url", "url", { value: "" }),
    settingView("integrations.kept.token", "secret"),
    settingView("integrations.kept.web_url", "url", { value: "" }),
    settingView("integrations.kept.timeout", "float", { value: 5 }),
    settingView("integrations.paperless.url", "url", { value: "" }),
    settingView("integrations.paperless.token", "secret"),
    settingView("integrations.paperless.timeout", "float", { value: 5 }),
    settingView("integrations.paperless.name", "str", { value: "Family Paperless", is_set: true }),
    settingView("integrations.paperless.asn_prefix", "str", { value: "ASN", is_set: true }),
    settingView("integrations.paperless.asn_stale_days", "int", { value: 30, is_set: true }),
    settingView("access.webhook_api_key", "secret"),
    settingView("jobs.retention_days", "int", { value: 30 }),
    settingView("inbox.max_items", "int", { value: 500 }),
    settingView("inbox.expiry_days", "int", { value: 30 }),
    settingView("inbox.expiry_warning_days", "int", { value: 3 }),
    settingView("inbox.idempotency_days", "int", { value: 7 }),
    settingView("inbox.max_image_mib", "int", { value: 64 }),
    settingView("inbox.freshness", "enum", { value: "fresh_with_fallback", choices: ["snapshot", "fresh", "fresh_with_fallback"] }),
  ].map((view) => ({ ...view, ...over[view.key] }));

export const KEY_ADMIN: Record<string, unknown> & { id: string; name: string } = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  name: "First admin key",
  key_prefix: "lph_adm1",
  scopes: ["admin"],
  allowed_printer_ids: [],
  enabled: true,
  rate_limit_per_minute: 60,
  created_at: "2026-11-01T08:00:00Z",
  expires_at: null,
  last_used_at: "2026-11-04T09:00:00Z",
  last_used_ip: null,
  notes: null,
};
export const KEY_KEPT: typeof KEY_ADMIN = { ...KEY_ADMIN, id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", name: "Kept", key_prefix: "lph_kept", scopes: ["print"], last_used_at: null };

export const ADMIN_PRINTER = {
  id: PRINTER_A.id,
  name: PRINTER_A.name,
  slug: PRINTER_A.slug,
  model: PRINTER_A.model,
  backend: "ptouch",
  connection: { host: "192.0.2.10", port: 9100, snmp: { discover: false, community_set: true } },
  queue: { timeout_s: 30 },
  cut_defaults: { half_cut: false },
  enabled: true,
  created_at: "2026-11-01T08:00:00Z",
  updated_at: "2026-11-01T08:00:00Z",
};

/* Page-printer and sheet fixtures shared by the sheet screens (Plan 4). Typed against the API schema, so a drifting field fails the typecheck. */
type Schemas = components["schemas"];

const PT_TAPES = { backend: "ptouch", family: "pt", tape_widths_mm: [4, 6, 9, 12, 18, 24], max_tape_mm: 24, has_cutter: true, half_cut_supported: true, two_color: false } satisfies Partial<Schemas["PrinterModelRead"]>;
/** `GET /api/v1/printer-models` (#413): the drivers the hub has, sorted by model id. */
export const PRINTER_MODELS: Schemas["PrinterModelRead"][] = [
  { ...PT_TAPES, model_id: "PT-E550W", untested: true, dpi: { x: 180, y: 180 } },
  { ...PT_TAPES, model_id: "PT-P750W", untested: false, dpi: { x: 180, y: 180 } },
  { ...PT_TAPES, model_id: "PT-P900W", untested: true, dpi: { x: 360, y: 360 } },
  {
    model_id: "QL-1110NWB",
    backend: "brother_ql",
    family: "ql",
    tape_widths_mm: [12, 29, 38, 50, 54, 62, 102],
    max_tape_mm: 102,
    has_cutter: true,
    half_cut_supported: false,
    two_color: false,
    untested: true,
    dpi: { x: 300, y: 300 },
  },
  {
    model_id: "QL-820NWB",
    backend: "brother_ql",
    family: "ql",
    tape_widths_mm: [12, 29, 38, 50, 54, 62],
    max_tape_mm: 62,
    has_cutter: true,
    half_cut_supported: false,
    two_color: true,
    untested: false,
    dpi: { x: 300, y: 300 },
  },
];

/** The PT-D600 (USB through a bridge): a full cutter only. Not in PRINTER_MODELS, which would make it the default model. */
export const PT_D600_MODEL: Schemas["PrinterModelRead"] = { ...PT_TAPES, model_id: "PT-D600", half_cut_supported: false, untested: false, dpi: { x: 180, y: 180 } };

/** An IPP page printer: the other backend kind next to the tape printers above. */
export const PAGE_PRINTER = {
  ...PRINTER_A,
  id: "33333333-3333-4333-8333-333333333333",
  name: "Office laser",
  slug: "office-laser",
  model: "Example LaserJet",
  backend: "ipp",
  connection: { uri: "ipp://printer.example.invalid/ipp/print", tls_verify: true },
};

export const PAGE_TRAYS: Schemas["TrayStatusRead"][] = [
  { key: "main", label: "Main tray", enabled: true, is_default: true, load_hint: "Print side up", media: "A4" },
  { key: "bypass", label: "Bypass", enabled: true, is_default: false, load_hint: null, media: null },
];

/** `GET /api/v1/printers/{id}/status` of a page printer. */
export const pageStatus = (printerId: string, over: Partial<Schemas["PrinterStatus"]> = {}): Schemas["PrinterStatus"] => ({
  printer_id: printerId,
  online: true,
  kind: "page",
  captured_at: "2026-11-04T10:00:00Z",
  printer_state: "idle",
  state_reasons: [],
  markers: [{ name: "Black toner", color: "#000000", level_percent: 80, low: false, empty: false, some_remaining: true, type: "toner" }],
  trays: PAGE_TRAYS,
  jobs_ahead: 0,
  last_sheet_tray: null,
  last_calibration_print: null,
  error_state: null,
  error_flags: [],
  last_error: null,
  last_probe_age_s: 3,
  stale: false,
  polled: true,
  identity_mismatch: false,
  roll_prompt: false,
  note: null,
  tape_loaded: null,
  ...over,
});

export const PAGE_CAPABILITIES: Schemas["Capabilities"] = {
  kind: "page",
  stale: false,
  captured_at: "2026-11-04T10:00:00Z",
  document_formats: ["application/pdf", "image/png"],
  media: {
    hardware_margins_mm: { top: 4, bottom: 4, left: 4, right: 4 },
    media_type_settable: true,
    media_types: ["labels"],
    page_sizes: [{ name: "A4", width_mm: 210, height_mm: 297 }],
  },
  resolution_dpi: { supported: [300, 600], max: 600 },
  trays: [
    { key: "main", label: "Main tray", enabled: true, is_default: true, load_hint: "Print side up", media: "A4", calibration: null },
    { key: "bypass", label: "Bypass", enabled: true, is_default: false, load_hint: null, media: null, calibration: null },
  ],
};

/** A 4 x 12 sheet of 45.7 x 21.2 mm labels on A4 (the shape of the seeded L4736REV type). */
export const GEOMETRY_L4736: Schemas["GeometryMm"] = {
  page_size: "A4",
  page_w: 210,
  page_h: 297,
  cols: 4,
  rows: 12,
  label_w: 45.7,
  label_h: 21.2,
  pitch_x: 48.5,
  pitch_y: 21.2,
  margin_left: 8.4,
  margin_top: 21.5,
  shape: "rectangle",
  corner_radius: 2,
};

export const SHEET_TYPE: Schemas["SheetTypeRead"] = {
  key: "L4736REV",
  prefix: "L4736",
  vendor: "Example Labels",
  description: "48 labels, 45.7 x 21.2 mm",
  geometry: GEOMETRY_L4736,
  current_version: 1,
  origin: "seed",
  verified: true,
  allow_qr: true,
  archived_at: null,
  created_at: "2026-11-01T08:00:00Z",
  updated_at: "2026-11-01T08:00:00Z",
  hints: [],
  notes: null,
  product_codes: ["L4736REV-25"],
  sheets_in_use: 1,
  catalog_key: null,
  catalog_revision: null,
  update_available: false,
  catalog_newer: false,
  catalog_missing: false,
  sheets_with_free_cells: 1,
  free_labels: 48,
  sheets_total: 1,
  last_used_at: null,
  usage_state: "in_use",
  source_name: null,
  source_url: null,
  source_url_shipped: false,
  id_placement: "auto",
  id_cell: null,
  id_placement_resolved: "margin",
  id_placement_auto: "margin",
  backing_design: null,
  id_margin_band: "auto",
  id_margin_align: "start",
  id_margin_offset_mm: 0,
  preprint_zones: [],
  preprint_preset: null,
};

/** A sheet with the given cells in the given state; everything else is free. */
export function sheetRead(
  code = "L4736-0001",
  cells: Partial<Record<Schemas["CellRead"]["state"], number[]>> = { used: [1, 2, 3] },
  over: Partial<Schemas["SheetRead"]> = {},
): Schemas["SheetRead"] {
  const total = GEOMETRY_L4736.cols * GEOMETRY_L4736.rows;
  const rows: Schemas["CellRead"][] = [];
  for (const state of ["used", "reserved", "unconfirmed"] as const) {
    for (const cell of cells[state] ?? []) {
      rows.push({ cell, state, source: "hub", ref: null, purpose: null, marked_by_hand: false, is_id_cell: false, job_id: null, updated_at: "2026-11-04T09:00:00Z" });
    }
  }
  rows.sort((a, b) => a.cell - b.cell);
  const count = (state: Schemas["CellRead"]["state"]) => rows.filter((r) => r.state === state).length;
  return {
    code,
    type_key: SHEET_TYPE.key,
    type_label: "L4736REV",
    version: 1,
    state: "active",
    discarded_at: null,
    total,
    used: count("used"),
    reserved: count("reserved"),
    unconfirmed: count("unconfirmed"),
    free: total - rows.length,
    label_w: GEOMETRY_L4736.label_w,
    label_h: GEOMETRY_L4736.label_h,
    geometry: GEOMETRY_L4736,
    id_placement: "cell",
    id_printed: true,
    feed_mark_printed: false,
    last_used_at: "2026-11-04T09:00:00Z",
    note: null,
    cells: rows,
    back_side_missing: false,
    back_side_state: null,
    asn: false,
    ...over,
  };
}

export function sheetSummary(code = "L4736-0001", over: Partial<Schemas["SheetSummary"]> = {}): Schemas["SheetSummary"] {
  const sheet = sheetRead(code);
  return {
    code: sheet.code,
    type_key: sheet.type_key,
    type_label: sheet.type_label,
    version: sheet.version,
    state: sheet.state,
    total: sheet.total,
    used: sheet.used,
    reserved: sheet.reserved,
    unconfirmed: sheet.unconfirmed,
    free: sheet.free,
    label_w: sheet.label_w,
    label_h: sheet.label_h,
    last_used_at: sheet.last_used_at,
    back_side_missing: sheet.back_side_missing,
    asn: sheet.asn,
    ...over,
  };
}

/** `POST /api/v1/print/{printer}/sheet/preview`: one page with three new labels. */
export const sheetPreview = (over: Partial<Schemas["SheetPreview"]> = {}): Schemas["SheetPreview"] => ({
  pages: [
    {
      type_key: SHEET_TYPE.key,
      version: 1,
      sheet_code: "L4736-0001",
      new_code_hint: null,
      geometry: GEOMETRY_L4736,
      cells: [4, 5, 6].map((cell, i) => ({
        cell,
        state: "new" as const,
        item_index: i,
        purpose: null,
        is_id: false,
        hw_margin: false,
        qr_withheld: false,
        mapped: true,
        truncated: false,
      })),
      png_base64: "iVBORw0KGgo=",
      margin_band: null,
      margin_id: false,
      id_not_printed: false,
      id_pending: false,
      feed_mark: false,
      feed_mark_pending: false,
      load_hint: "Print side up",
    },
  ],
  free_after: [7, 8, 9],
  reprint_hints: [],
  reprint_totals: [],
  expected_cells: [{ sheet: "L4736-0001", cells: [4, 5, 6], id_cell: null }],
  placed: 3,
  remaining: 0,
  ...over,
});

export const PRINTED_PAGE: Schemas["PrintedPage"] = {
  job_id: "44444444-4444-4444-8444-444444444444",
  sheet_code: "L4736-0001",
  cells: [4, 5, 6],
  id_cell: null,
  id_not_printed: false,
  margin_band: null,
  margin_id: false,
  feed_mark: false,
  feed_mark_pending: false,
  id_pending: false,
  back_side_pending: false,
};

/** The envelope the API answers errors with; `detail` carries the structured data of the code. */
export const apiErrorBody = (code: string, message: string, detail?: Record<string, unknown>) => ({
  detail: { error_code: code, error_message: message, ...(detail ? { error_detail: detail } : {}) },
});

type InboxItemFixture = components["schemas"]["InboxItemRead"];
type InboxReadFixture = components["schemas"]["InboxRead"];

/** One label line of the print inbox as `GET /api/v1/inbox` answers it (fake data only). */
export const inboxLine = (id: string, over: Partial<InboxItemFixture> = {}): InboxItemFixture => ({
  id: `00000000-0000-4000-8000-${id.padStart(12, "0")}`,
  kind: "label",
  source_app: "grocy",
  item_ref: id,
  title: `Item ${id}`,
  snapshot: { title: `Item ${id}`, primary_id: id },
  copies: 1,
  layout: { kind: "content_type", content_type: "qr_two_lines" },
  version: 1,
  refreshable: true,
  snapshot_complete: true,
  // A Kept line of the tests carries its facts unless the test says otherwise.
  has_kept_facts: over.source_app === "kept",
  snapshot_at: "2026-12-13T10:00:00Z",
  created_at: "2026-12-13T10:00:00Z",
  expires_at: "2027-01-12T10:00:00Z",
  expires_in_days: 30,
  origin: "manual",
  origin_detail: null,
  intended_printer_id: null,
  image: null,
  ...over,
});

/** The whole inbox answer around some lines. */
export const inboxRead = (items: InboxItemFixture[] = [], over: Partial<InboxReadFixture> = {}): InboxReadFixture => ({
  freshness: "snapshot",
  items,
  limits: { expiry_days: 30, max_items: 500, warning_days: 3 },
  revision: 1,
  summary: {
    lines: items.length,
    labels: items.reduce((n, i) => n + i.copies, 0),
    waiting: 0,
    expiring_soon: { count: 0, labels: 0 },
  },
  ...over,
});

/** What a test seeds the inbox with: the shape the old local cart held. */
export interface SeedItem {
  app: string;
  id: string;
  name: string;
  content_type: string;
  copies: number;
}

/**
 * A small stateful print inbox for page tests: reading, adding (merging by app and id), changing, removing and
 * clearing behave like the server's, so a page test can click through without hand-written answers.
 */
export function fakeInbox(seed: SeedItem[] = []) {
  let serial = 0;
  let revision = 1;
  const make = (i: SeedItem) => {
    serial += 1;
    return inboxLine(String(serial), {
      source_app: i.app,
      item_ref: i.id,
      title: i.name,
      snapshot: { title: i.name, primary_id: i.id },
      copies: i.copies,
      layout: { kind: "content_type", content_type: i.content_type },
    });
  };
  let lines = seed.map(make);
  const body = (init: RequestInit) => JSON.parse(String(init.body ?? "{}")) as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  const idOf = (url: URL) => url.pathname.split("/").pop() ?? "";
  const routes: Record<string, Handler> = {
    "GET /api/v1/inbox": () => inboxRead(lines, { revision }),
    "GET /api/v1/inbox/summary": () => {
      const { revision: current, limits, summary } = inboxRead(lines, { revision });
      return { revision: current, limits, summary };
    },
    "POST /api/v1/inbox/items": (init) => {
      const results = (body(init).items as Record<string, any>[]).map((entry, index) => { // eslint-disable-line @typescript-eslint/no-explicit-any
        const app = String(entry.lookup?.app ?? "manual");
        const id = String(entry.lookup?.identifier ?? "");
        const found = lines.find((l) => l.source_app === app && l.item_ref === id);
        if (found) {
          found.copies += Number(entry.copies ?? 1);
          found.version += 1;
          return { index, item_id: found.id, outcome: "merged", duplicate: false };
        }
        const added = make({ app, id, name: String(entry.data?.title ?? id), content_type: String(entry.layout?.content_type ?? "qr_two_lines"), copies: Number(entry.copies ?? 1) });
        lines.push(added);
        return { index, item_id: added.id, outcome: "parked", duplicate: false };
      });
      revision += 1;
      return { results, revision };
    },
    "PATCH /api/v1/inbox/items/*": (init, url) => {
      const line = lines.find((l) => l.id === idOf(url));
      if (!line) return respond(404, { detail: { code: "inbox_item_not_found" } });
      const b = body(init);
      if (b.version !== line.version) return respond(409, { detail: { code: "inbox_item_changed" } });
      if (typeof b.copies === "number") line.copies = b.copies;
      if (b.layout) line.layout = b.layout;
      line.version += 1;
      revision += 1;
      return line;
    },
    "DELETE /api/v1/inbox/items/*": (_init, url) => {
      const id = idOf(url);
      lines = lines.filter((l) => l.id !== id);
      revision += 1;
      return { removed: [id], revision };
    },
    "POST /api/v1/inbox/remove": (init) => {
      const ids = (body(init).items as { id: string }[]).map((i) => i.id);
      lines = lines.filter((l) => !ids.includes(l.id));
      revision += 1;
      return { removed: ids, revision };
    },
    "DELETE /api/v1/inbox": () => {
      const removed = lines.map((l) => l.id);
      lines = [];
      revision += 1;
      return { removed, revision };
    },
  };
  return { routes, lines: () => lines };
}

let sharedInbox = fakeInbox();
/** Puts these items into the shared fake inbox that `mockApi` falls back to (a fresh server-side cart). */
export function seedCart(items: SeedItem[] = []): void {
  sharedInbox = fakeInbox(items);
}
/** What the shared fake inbox holds now, in the old cart's shape. */
export function storedCart(): SeedItem[] {
  return sharedInbox.lines().map((l) => ({
    app: l.source_app,
    id: l.item_ref ?? "",
    name: l.title ?? "",
    content_type: String((l.layout as { content_type?: string } | null)?.content_type ?? ""),
    copies: l.copies,
  }));
}
