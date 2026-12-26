// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { parseLabelUrl, typedId } from "../lookup/labelUrl";

/**
 * Text that is an identifier rather than a search: a printed label link, a `loc:` code, `id:42`, a number, an asset tag such as
 * `AT-0042` or `ASN00107`, a Kept short ID (`7KQ-4MZ`) or a thing ID. Enter opens it directly and no search is asked for;
 * everything else, a name like `Dell`, searches.
 */
const ID_SHAPES = [/^loc:\S+$/i, /^id:\d+$/i, /^\d+$/, /^[A-Za-z]{1,6}-\d+$/, /^[A-Z]{2,6}\d+$/, /^[0-9A-Za-z]{3}-[0-9A-Za-z]{3}$/, /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i];
export const looksLikeId = (text: string): boolean => {
  const trimmed = text.trim();
  return trimmed !== "" && (parseLabelUrl(trimmed) !== null || ID_SHAPES.some((shape) => shape.test(typedId(trimmed))));
};

/**
 * Text that may be an identifier even though its shape is not one the hub knows (an asset tag in a house format such as
 * `HH-AK0042`): no space and a digit in it. A phrase with a digit (`laptop 14`) is a name.
 */
export const mayBeId = (text: string): boolean => looksLikeId(text) || /^\S*\d\S*$/.test(text.trim());
