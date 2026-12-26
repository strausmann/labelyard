// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** Kept's database ids: a thing without a short code is its uuid, a place is `place:<uuid>`. */
const DATABASE_ID = /^(place:)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * The id as a page prints it, or `null` where there is none a person knows: a Kept database id is never shown (the id
 * itself stays in links and requests). Another app may tag its items any way it likes, so its ids show as they are.
 */
export const shownId = (app: string, id: string): string | null => (app === "kept" && DATABASE_ID.test(id) ? null : id);
