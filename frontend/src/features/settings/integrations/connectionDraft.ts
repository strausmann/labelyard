// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** The longest identifier the hub takes. */
const SLUG_MAX = 32;

/** The identifier is reserved for the connection of the settings. */
const RESERVED = "default";

const ascii = (text: string): string =>
  text
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

const cut = (slug: string, room: number): string => slug.slice(0, room).replace(/-+$/, "");

/**
 * The identifier of a connection (lower case letters, digits and hyphens, a letter first, at most 32 characters, never
 * `default`, never one that is taken). A person never types it: it is made from the name and never changes afterwards.
 */
export function slugOf(name: string, taken: readonly string[]): string {
  let base = ascii(name);
  if (base === "") base = "paperless";
  else if (!/^[a-z]/.test(base)) base = `paperless-${base}`;
  base = cut(base, SLUG_MAX);
  const used = new Set([RESERVED, ...taken]);
  if (!used.has(base) && base !== RESERVED) return base;
  for (let n = 2; ; n += 1) {
    const suffix = `-${n}`;
    const candidate = `${cut(base, SLUG_MAX - suffix.length)}${suffix}`;
    if (!used.has(candidate)) return candidate;
  }
}

const bare = (address: string): string => address.trim().replace(/\/+$/, "");

/**
 * Whether the address typed is another place than the saved one. Only a space and a closing slash are let through: every other
 * difference (scheme, host, port, path) demands the token again, as the hub does. The hub may be more lenient about spellings
 * of one place; the form does not guess at them.
 */
export const addressMoved = (typed: string, saved: string): boolean => bare(typed) !== bare(saved);
