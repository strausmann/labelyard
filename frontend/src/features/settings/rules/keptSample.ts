// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The tester's Kept sample form: a sample delivery shown as fields, and the fields put back into the delivery.
 *
 * This only fills the form and builds the body that is sent. What the hub reads from that body, and what the rules make
 * of it, is the server's answer (the result panel shows it); nothing here decides anything.
 */

import { MAX_COPIES } from "./ruleDraft";

/** The text fields of the form, by property name (the others are the copies and the name on the label). */
export const KEPT_TEXT_FIELDS = ["kind", "type", "place_kind", "location", "tags", "params"] as const;

export interface KeptForm {
  /** `kind`, `type`, `place_kind`, `location`, `tags`, `params`: `""` is not set. */
  values: Record<string, string>;
  copies: number;
  /** The name on the label: only the preview needs it, no rule can test it. */
  name: string;
}

type Doc = Record<string, unknown>;
const isDoc = (value: unknown): value is Doc => typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown): string => (typeof value === "string" ? value : "");

/** The form of a sample delivery. */
export function formOfSample(payload: Doc): KeptForm {
  const details = isDoc(payload.details) ? payload.details : {};
  const location = isDoc(payload.location) ? payload.location : {};
  const tags = Array.isArray(details.tags) ? details.tags.filter((t): t is string => typeof t === "string") : [];
  const params = isDoc(payload.params) ? Object.entries(payload.params).filter((e): e is [string, string] => typeof e[1] === "string") : [];
  const copies = typeof payload.copies === "number" && Number.isInteger(payload.copies) ? Math.min(Math.max(payload.copies, 1), MAX_COPIES) : 1;
  return {
    values: {
      kind: text(payload.kind),
      type: text(details.type),
      place_kind: text(details.place_kind),
      location: text(location.name),
      tags: tags.join(", "),
      params: params.map(([name, value]) => `${name}=${value}`).join("; "),
    },
    copies,
    name: text(payload.name),
  };
}

/** `a=b; c=d` as the pairs Kept sends; an entry without `=` or with an empty name is left out. */
function paramsOf(value: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of value.split(";")) {
    const at = part.indexOf("=");
    const name = at > 0 ? part.slice(0, at).trim() : "";
    if (name !== "") out[name] = part.slice(at + 1).trim();
  }
  return out;
}

/** The delivery the form describes: the sample with the form's values in it. An empty field leaves its property out. */
export function payloadOfForm(sample: Doc, form: KeptForm): Doc {
  const out = structuredClone(sample);
  const details: Doc = isDoc(out.details) ? out.details : {};
  const location: Doc = isDoc(out.location) ? out.location : {};
  const put = (target: Doc, key: string, value: string) => {
    if (value.trim() === "") delete target[key];
    else target[key] = value.trim();
  };
  put(out, "kind", form.values.kind ?? "");
  put(details, "type", form.values.type ?? "");
  put(details, "place_kind", form.values.place_kind ?? "");
  put(location, "name", form.values.location ?? "");
  details.tags = (form.values.tags ?? "").split(",").map((t) => t.trim()).filter((t) => t !== "");
  out.params = paramsOf(form.values.params ?? "");
  out.copies = form.copies;
  put(out, "name", form.name);
  out.details = details;
  if (Object.keys(location).length > 0) out.location = location;
  else delete out.location;
  return out;
}
