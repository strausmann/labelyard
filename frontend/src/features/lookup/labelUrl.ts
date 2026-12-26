// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QR_PATH_APP } from "./apps";
import type { LookupApp } from "./cart";

export interface LookupTarget {
  app: LookupApp;
  id: string;
}

type QrPath = keyof typeof QR_PATH_APP;

/**
 * The last two path segments: `/asset/42`, also behind a sub-path or with a trailing slash. `/l/<code>` (a Kept label),
 * `/t/<id>` (a Kept thing page) and `/p/<id>` (a Kept place page) open the item in Kept from any host: the QR code of a
 * Kept label is Kept's own web address, so the hub has no landing route for these paths (it only reads them).
 */
const LABEL_PATH = /(?:^|\/)(asset|loc|spool|product|l|t|p)\/([^/]+)\/?$/;
const MAX_ID_LENGTH = 200;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SHORT_CODE = /^[0-9A-HJKMNP-TV-Z]{6}$/;

/** Whether `id` is a Kept short code as `backend/app/integrations/kept/codes.py` folds it (case, hyphens, O/I/L). */
const isKeptCode = (id: string): boolean => SHORT_CODE.test(id.toUpperCase().replace(/[\s\u2010-\u2015-]+/g, "").replace(/O/g, "0").replace(/[IL]/g, "1"));

/**
 * The Kept link forms carry no marker of their own, so they are taken only when the id has Kept's shape (like the
 * backend): `/l/` a short code, `/t/` and `/p/` a UUID. Any other site's `/p/<id>` is not a Kept link.
 */
const isKeptId = (kind: QrPath, id: string): boolean => (kind === "l" ? isKeptCode(id) : kind === "t" || kind === "p" ? UUID.test(id) : true);

/** The `/loc` path is the one label whose id the lookup API only understands with a prefix. */
export const lookupIdFromQrPath = (kind: QrPath, id: string): string => (kind === "loc" ? `loc:${id}` : kind === "p" ? `place:${id}` : id);

export interface LabelPath {
  kind: QrPath;
  /** Decoded, as printed on the label (no `loc:` prefix). */
  id: string;
}

/**
 * The one reader of printed label links (the QR payload of this hub): which kind of label
 * and which id. Only the path counts: the host is whatever the label was printed with, and
 * the result is always an in-app route, never something to navigate to.
 */
export function parseLabelPath(raw: string): LabelPath | null {
  const text = raw.trim();
  let pathname: string;
  try {
    if (text.startsWith("/")) {
      pathname = new URL(text, "http://hub.invalid").pathname;
    } else {
      const url = new URL(text);
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      pathname = url.pathname;
    }
  } catch {
    return null;
  }
  const match = LABEL_PATH.exec(pathname);
  if (!match) return null;
  let id: string;
  try {
    id = decodeURIComponent(match[2]!);
  } catch {
    return null;
  }
  if (id === "" || id.length > MAX_ID_LENGTH) return null;
  const kind = match[1] as QrPath;
  return isKeptId(kind, id) ? { kind, id } : null;
}

/** A printed label link read as "which item in which app" (the lookup API's ids). */
export function parseLabelUrl(raw: string): LookupTarget | null {
  const label = parseLabelPath(raw);
  return label ? { app: QR_PATH_APP[label.kind], id: lookupIdFromQrPath(label.kind, label.id) } : null;
}

/**
 * A typed id in the form the apps know it: labels and lists write `#` before an id (`#12` is item 12), and `LOC:17` is
 * `loc:17`, `ID:42` is `id:42`. No app's own id starts with `#`. Anything else stays as typed: an all-digit text may be a barcode, so its
 * zeros are part of it.
 */
export const typedId = (raw: string): string => raw.trim().replace(/^#(?=[^#\s])/, "").replace(/^loc:/i, "loc:").replace(/^id:(?=\d+$)/i, "id:");

/**
 * What the start page's field means: a label link wins and names its own app, anything else
 * is an id in the app of the page. Blank input means nothing.
 */
export function resolveInput(app: LookupApp, raw: string): LookupTarget | null {
  const text = raw.trim();
  if (text === "") return null;
  const label = parseLabelUrl(text);
  if (label) return label;
  return { app, id: typedId(text) };
}
