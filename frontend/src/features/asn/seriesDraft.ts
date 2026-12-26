// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { SeriesRow } from "./api";
import type { components } from "../../api/schema.gen";

type Schemas = components["schemas"];

/**
 * The form of a series as text. The hub owns every rule of a series (overlap, range, padding, the label format, the limit of
 * the marker); this file holds only what a form needs to show instantly and to send: the one rule that can be said before
 * the request, that a marker is letters (so a digit is named at once), and the reading of the number fields.
 */
export interface SeriesDraft {
  name: string;
  marker: string;
  rangeFrom: string;
  rangeTo: string;
  padding: string;
}

/** What "Add series" starts with: nothing typed, five digits as the mockup shows. */
export const NEW_SERIES: SeriesDraft = { name: "", marker: "", rangeFrom: "", rangeTo: "", padding: "5" };

export const seriesDraftOf = (row: SeriesRow): SeriesDraft => ({
  name: row.name,
  marker: row.marker,
  rangeFrom: String(row.range_from),
  rangeTo: String(row.range_to),
  padding: String(row.padding),
});

export type MarkerProblem = "digit" | "not_letter";

/**
 * The letters-only rule of a marker, for instant feedback. A digit is named first: Paperless would read it as part of the
 * number. The hub still decides (any case is taken and stored in upper case, the length is its business), so a marker this
 * lets through can still be refused, and the refusal is shown on the same field.
 */
export function validateMarker(value: string): MarkerProblem | null {
  if (/[0-9]/.test(value)) return "digit";
  return /^[A-Za-z]*$/.test(value) ? null : "not_letter";
}

/** A whole number written with digits only; anything else (a comma, a sign, a decimal, a number too large to be exact) is not one. */
export function parseWhole(text: string): number | null {
  const trimmed = text.trim();
  if (!/^[0-9]+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isSafeInteger(value) ? value : null;
}

export const seriesChanged = (draft: SeriesDraft, initial: SeriesDraft): boolean =>
  draft.name !== initial.name || draft.marker !== initial.marker || draft.rangeFrom !== initial.rangeFrom || draft.rangeTo !== initial.rangeTo || draft.padding !== initial.padding;

/** Whether the text of a label would change: its marker or its digits. A name and a range leave printed labels as they are. */
export const shapeChanged = (draft: SeriesDraft, initial: SeriesDraft): boolean => draft.marker.toUpperCase() !== initial.marker.toUpperCase() || draft.padding !== initial.padding;

/** The body that creates a series; null while the name is empty or a number field is not a whole number. */
export function seriesBody(draft: SeriesDraft): Schemas["SeriesIn"] | null {
  const name = draft.name.trim();
  const from = parseWhole(draft.rangeFrom);
  const to = parseWhole(draft.rangeTo);
  const padding = parseWhole(draft.padding);
  if (name === "" || from === null || to === null || padding === null) return null;
  return { name, marker: draft.marker, range_from: from, range_to: to, padding };
}

/** The body that changes a series: only the fields that differ from the saved one. Call it when `seriesBody` is not null. */
export function seriesPatch(draft: SeriesDraft, initial: SeriesDraft): Schemas["SeriesPatch"] {
  const body = seriesBody(draft);
  const was = seriesBody(initial);
  if (!body || !was) return {};
  const patch: Schemas["SeriesPatch"] = {};
  if (body.name !== was.name) patch.name = body.name;
  if (body.marker !== was.marker) patch.marker = body.marker;
  if (body.range_from !== was.range_from) patch.range_from = body.range_from;
  if (body.range_to !== was.range_to) patch.range_to = body.range_to;
  if (body.padding !== was.padding) patch.padding = body.padding;
  return patch;
}
