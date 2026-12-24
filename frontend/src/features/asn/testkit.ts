// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { components } from "../../api/schema.gen";
import { PAGE_PRINTER, SHEET_TYPE, apiErrorBody, respond, sheetRead } from "../test-api";

type Schemas = components["schemas"];

/** Invented identifiers: nothing here is a real host, document or number of a real archive. */
export const DEFAULT = "default";
export const SECOND = "second";
export const MINE = "5e1f0000-0000-4000-8000-000000000001";
export const SHARED = "5e1f0000-0000-4000-8000-000000000002";
export const ARCHIVE = "5e1f0000-0000-4000-8000-000000000003";
export const INVOICES = "5e1f0000-0000-4000-8000-000000000004";
export const STARTED = "5e1f0000-0000-4000-8000-0000000000a1";
export const BATCH = "5e1f0000-0000-4000-8000-0000000000b1";
export const JOB = "5e1f0000-0000-4000-8000-0000000000c1";

export const connection = (over: Partial<Schemas["ConnectionView"]> = {}): Schemas["ConnectionView"] => ({
  id: DEFAULT,
  name: "Family Paperless",
  prefix: "ASN",
  series_count: 1,
  state: "connected",
  address_shared: false,
  visibility: "ok",
  ...over,
});

/** The admin's view of a connection: the address too, never the token. */
export const connectionDetail = (over: Partial<Schemas["ConnectionDetail"]> = {}): Schemas["ConnectionDetail"] => ({
  ...connection(),
  editable: true,
  stale_days: 30,
  timeout: 5,
  token_state: "ok",
  url: "https://business.example.invalid",
  ...over,
});

export const seriesRow = (over: Partial<Schemas["SeriesRow"]> = {}): Schemas["SeriesRow"] => ({
  id: MINE,
  name: "Mine",
  marker: "",
  range_from: 1,
  range_to: 9999,
  padding: 5,
  example: "ASN00107",
  ...over,
});

export const summary = (id: string, over: Partial<Schemas["SeriesSummary"]> = {}): Schemas["SeriesSummary"] => ({
  series_id: id,
  state: "ready",
  next_free: 461,
  exhausted: false,
  continue_exhausted: false,
  free_count: 9539,
  gaps: 6,
  highest: 460,
  ...over,
});

/** The 7 x 27 sheet of the mockups: 189 cells, 25.4 x 10 mm. Its code takes one, so it holds 188 labels. */
export const L4731: Schemas["SheetTypeRead"] = {
  ...SHEET_TYPE,
  key: "L4731REV",
  prefix: "L4731",
  vendor: "Example Labels",
  description: "189 labels, 25.4 x 10 mm",
  product_codes: ["L4731REV"],
  geometry: {
    page_size: "A4",
    page_w: 210,
    page_h: 297,
    cols: 7,
    rows: 27,
    label_w: 25.4,
    label_h: 10,
    pitch_x: 27.9,
    pitch_y: 10,
    margin_left: 8.6,
    margin_top: 13.5,
    shape: "rectangle",
    corner_radius: 1,
  },
  allow_qr: true,
  id_cell: null,
};

/** A type whose labels cannot carry a QR code: the job never offers it. */
export const TAPE_LIKE: Schemas["SheetTypeRead"] = { ...SHEET_TYPE, key: "NOQR", product_codes: ["NOQR"], allow_qr: false };

export const free = (runs: [number, number][], openFrom: number | null): Schemas["FreeNumbers"] => ({
  runs: runs.map(([first, last]) => ({ first, last })),
  open_from: openFrom,
});

/** The preview of the mockup: 107, 112, 118 to 121 are gaps, 461 on is the open end; 50 labels end at 504. */
export const preview = (over: Partial<Schemas["AsnPreview"]> = {}): Schemas["AsnPreview"] => ({
  count: 50,
  ends_at: 504,
  free: free([[107, 107], [112, 112], [118, 121]], 461),
  head: "ASN",
  highest: 460,
  numbers: [107, 112, 118, 119, 120, 121, ...Array.from({ length: 44 }, (_, i) => 461 + i)],
  padding: 5,
  ...over,
});

export const stale = (number: number, cell: number, over: Partial<Schemas["StaleNumber"]> = {}): Schemas["StaleNumber"] => ({
  number,
  cell,
  days: 41,
  printed_at: "2026-11-02T10:00:00Z",
  reason: "not_scanned",
  sheet_code: "L4731REV-0003",
  ...over,
});

export const numbers = (over: Partial<Schemas["AsnNumbers"]> = {}): Schemas["AsnNumbers"] => ({
  checked_at: new Date().toISOString(),
  counts: { assigned: 237, printed: 215, printed_sheets: 2, lost: 2, free: 9546, gaps: 6 },
  exhausted: false,
  free: free([[107, 107], [112, 112], [118, 121]], 461),
  head: "ASN",
  highest: 460,
  lost_numbers: [56, 90],
  mode: "fill_gaps",
  padding: 5,
  reconciled: true,
  stale: [246, 247, 248, 249, 250, 251].map((n, i) => stale(n, i + 1)),
  stale_days: 14,
  stale_total: 6,
  state: "ready",
  ...over,
});

export const startedSheet = (over: Partial<Schemas["AsnSheetRow"]> = {}): Schemas["AsnSheetRow"] => ({
  id: STARTED,
  code: "L4731REV-0004",
  free_cells: 40,
  total_cells: 189,
  last_printed_at: "2026-12-11T10:00:00Z",
  ...over,
});

export const match = (over: Partial<Schemas["PrefixCheck"]> = {}): Schemas["PrefixCheck"] => ({
  checked_at: new Date().toISOString(),
  configured: "ASN",
  confirmed: false,
  expected: "ASN",
  mismatch_kind: null,
  state: "match",
  ...over,
});

export const printedPage = (over: Partial<Schemas["PrintedPage"]> = {}): Schemas["PrintedPage"] =>
  ({
    cells: [2, 3, 4],
    feed_mark: false,
    id_cell: 1,
    id_not_printed: false,
    job_id: JOB,
    margin_band: null,
    margin_id: false,
    sheet_code: "L4731REV-0005",
    ...over,
  }) as Schemas["PrintedPage"];

export const jobOut = (over: Partial<Schemas["AsnJobOut"]> = {}): Schemas["AsnJobOut"] => ({
  batch_id: BATCH,
  numbers: preview().numbers,
  pages: [printedPage()],
  ...over,
});

export const asnError = (status: number, code: string, message: string, detail?: Record<string, unknown>) => respond(status, apiErrorBody(code, message, detail));

export interface RouteOptions {
  connections?: Schemas["ConnectionView"][];
  series?: Record<string, Schemas["SeriesRow"][]>;
  summaries?: Record<string, unknown>;
  prefix?: unknown;
  preview?: unknown;
  job?: unknown;
  numbers?: unknown;
  sheets?: Schemas["AsnSheetRow"][];
  types?: Schemas["SheetTypeRead"][];
  extra?: Record<string, unknown>;
}

/** The routes both ASN pages ask for; the mock answers every other route with 404, so a forgotten one fails loudly. */
export function asnRoutes(o: RouteOptions = {}): Record<string, unknown> {
  const connections = o.connections ?? [connection()];
  const series = o.series ?? { [DEFAULT]: [seriesRow()] };
  return {
    "GET /api/v1/asn/connections": connections,
    ...Object.fromEntries(connections.map((c) => [`GET /api/v1/asn/connections/${c.id}/series`, series[c.id] ?? []])),
    ...Object.fromEntries(
      connections.map((c) => [
        `GET /api/v1/asn/connections/${c.id}/series/summary`,
        o.summaries?.[c.id] ?? (series[c.id] ?? []).map((s) => summary(s.id)),
      ]),
    ),
    ...Object.fromEntries(connections.map((c) => [`GET /api/v1/asn/connections/${c.id}/prefix-check`, o.prefix ?? match({ configured: c.prefix, expected: c.prefix })])),
    "GET /api/v1/asn/sheets": o.sheets ?? [],
    "GET /api/v1/sheets": [],
    "GET /api/v1/printers": [PAGE_PRINTER],
    "GET /api/v1/sheet-types": o.types ?? [L4731, TAPE_LIKE],
    "POST /api/v1/asn/preview": o.preview ?? preview(),
    "POST /api/v1/asn/jobs": o.job ?? jobOut(),
    "GET /api/v1/asn/numbers": o.numbers ?? numbers(),
    [`GET /api/v1/sheets/${startedSheet().code}`]: sheetRead(startedSheet().code, { used: Array.from({ length: 149 }, (_, i) => i + 1) }),
    ...o.extra,
  };
}

export const ASN_INFO = { features: { asn: true } };
