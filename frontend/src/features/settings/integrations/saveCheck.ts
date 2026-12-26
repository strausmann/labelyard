// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { ApiError, apiFetch } from "../../../api/client";
import type { SeriesRow } from "../../asn/api";
import type { ConnectionDetail, SettingView } from "../api";

/**
 * Two things a form of the connections must know that its own answer cannot tell it:
 *
 *  - a save whose answer was lost: was it saved? The list is read again and the entry compared with what was typed.
 *  - a save over an entry that someone else changed meanwhile: the routes carry no version and no time, so the entry is read
 *    again and the fields about to be sent are compared with what the form was opened with.
 *
 * These reads go around the query cache on purpose: the open form must not receive a second answer that replaces what is typed.
 */

/**
 * Did the answer of a write say anything of what the hub did? It did not when the network ended the call, and when a gateway in
 * front of the hub answered for it: a 504, or a 502 or 503 with no code of the hub's own (the hub may have committed before the
 * gateway gave up). An answer with the hub's error envelope is a refusal, and so is a call that never left the page (the session
 * is not known yet).
 */
export function answerLost(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  if (error.code === "session_unknown") return false;
  if (error.status === 0 || error.status === 504) return true;
  return (error.status === 502 || error.status === 503) && error.code === null;
}

/** What a read of one entry found: the entry, no such entry any more, or an answer that is not known (the read failed too). */
export type Found<T> = { kind: "found"; value: T } | { kind: "gone" } | { kind: "unknown" };

const encode = encodeURIComponent;

async function read<T>(path: string): Promise<Found<T>> {
  try {
    return { kind: "found", value: await apiFetch<T>(path) };
  } catch (error) {
    return error instanceof ApiError && error.status === 404 ? { kind: "gone" } : { kind: "unknown" };
  }
}

export const readConnectionNow = (id: string) => read<ConnectionDetail>(`/api/v1/asn/connections/${encode(id)}`);

export async function readSeriesNow(connection: string): Promise<Found<SeriesRow[]>> {
  return read<SeriesRow[]>(`/api/v1/asn/connections/${encode(connection)}/series`);
}

/** One field that another admin changed: what it was when the form opened, what it is now, what this form is about to send. */
export interface Meanwhile {
  field: string;
  was: string;
  now: string;
  typed: string;
}

/** The fields about to be sent whose saved value is no longer the one the form was opened with, and is not what is typed either. */
export function changedMeanwhile(fields: readonly { field: string; was: string; now: string; typed: string }[]): Meanwhile[] {
  return fields.filter((f) => f.now !== f.was && f.now !== f.typed);
}

/** A stable text of what was found, so a second press on Save over the same conflict is recognised as "I have seen it". */
export const conflictKey = (found: readonly Meanwhile[]): string => JSON.stringify(found.map((f) => [f.field, f.now]));

/*
 * A secret and its address. The hub binds a secret to the address of the integration, so a typed secret must go with the
 * address the person saw: the page sends it in the same request (the settings API refuses a secret alone) and compares it with
 * a fresh read before. An address the container sets cannot be sent, and the comparison is all there is.
 */

/** An address without the space and the closing slash a person may type: two spellings of one place compare equal. */
export const bareAddress = (address: string): string => address.trim().replace(/\/+$/, "");

/** The settings as the hub holds them now, beside the query cache: the open form keeps what it shows. */
export const readSettingsNow = () => apiFetch<SettingView[]>("/api/v1/settings");

export const settingText = (views: readonly SettingView[], key: string): string => String(views.find((v) => v.key === key)?.value ?? "");

/** Whether `values` carries a typed secret; an empty one clears the saved secret and goes nowhere. */
export const typesSecret = (values: Record<string, unknown>, secretKey: string | null): boolean => {
  const value = secretKey === null ? undefined : values[secretKey];
  return typeof value === "string" && value !== "";
};

/** What a request with a typed secret sends: the values and the address shown with them, unless the container sets it. */
export function withShownAddress(values: Record<string, unknown>, secretTyped: boolean, urlView: SettingView | undefined, shown: string): Record<string, unknown> {
  return secretTyped && urlView !== undefined && !urlView.locked && shown.trim() !== "" ? { ...values, [urlView.key]: shown.trim() } : values;
}

/** The row of the comparison for the address a secret goes with: compared also when the person did not move it. */
export const addressRow = (field: string, opened: unknown, now: string, shown: string) => ({
  field,
  was: bareAddress(String(opened ?? "")),
  now: bareAddress(now),
  typed: bareAddress(shown),
});
