// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * A start whose answer never came: the hub may have taken the job. A marker of it stands in this tab's session storage from before
 * the request goes out until its answer is known, so a reload or a change of page does not forget it (the next preview would give the next numbers, and a second sheet would print). The marker names
 * the connection and the series, the time of the PRESS (not of the failure), how many labels it was for and how far the hub's
 * clock was from the browser's then, never a number of the archive.
 *
 * Once the answer is lost the marker never goes away by itself. Only the person ends it, by saying what happened. The jobs created since the press are
 * named on the page as a help (`jobsSince`) and settle nothing: a list cannot say that THIS press made one of them.
 */
export interface Unsettled {
  connection: string;
  series: string;
  /** When Start was pressed, on the browser's clock, in milliseconds. */
  at: number;
  /** How many labels the press was for; `null` when it is not known. */
  count: number | null;
  /** The hub's clock minus the browser's at the press, in milliseconds (0 when no answer had named the hub's time yet). */
  offset: number;
}

const KEY = "lph.asn.unsettled";

/** The markers of this page load when the storage cannot be written; `null` while the storage holds them. */
let memory: Unsettled[] | null = null;
const listeners = new Set<() => void>();

/** Calls `listener` whenever a marker is set or ends; returns how to stop. */
export function onUnsettledChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

function read(): Unsettled[] {
  if (memory !== null) return memory;
  try {
    const raw = sessionStorage.getItem(KEY);
    const parsed: unknown = raw === null ? [] : JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((m): m is Record<string, unknown> => typeof m === "object" && m !== null && typeof (m as Unsettled).connection === "string" && typeof (m as Unsettled).series === "string" && typeof (m as Unsettled).at === "number")
      .map((m) => ({
        connection: m.connection as string,
        series: m.series as string,
        at: m.at as number,
        count: typeof m.count === "number" ? m.count : null,
        offset: typeof m.offset === "number" ? m.offset : 0,
      }));
  } catch {
    return [];
  }
}

function write(markers: Unsettled[]): void {
  try {
    if (markers.length === 0) sessionStorage.removeItem(KEY);
    else sessionStorage.setItem(KEY, JSON.stringify(markers));
    memory = null;
  } catch {
    memory = markers.length === 0 ? null : markers;
  }
  for (const listener of listeners) listener();
}

export const unsettledStarts = (): Unsettled[] => read();

export function markUnsettled(marker: { connection: string; series: string; at: number; count?: number | null; offset?: number }): void {
  write([...read(), { connection: marker.connection, series: marker.series, at: marker.at, count: marker.count ?? null, offset: marker.offset ?? 0 }]);
}

/** Whether two markers are of the same press. */
export const samePress = (a: Unsettled, b: Unsettled): boolean => a.connection === b.connection && a.series === b.series && a.at === b.at;

/** What happened to these starts is known: their markers are forgotten, the ones of other starts stay. */
export function settleStarts(known: readonly Unsettled[]): void {
  write(read().filter((m) => !known.some((k) => samePress(k, m))));
}

/** A job of the Jobs list that may be the one of a lost answer. */
export interface JobSince {
  id: string;
  createdAt: string;
  /** How many labels the page held; `null` when the job does not say. */
  count: number | null;
  connection: string;
  series: string;
}

interface JobLike {
  id: string;
  created_at: string;
  payload: unknown;
}

const asObject = (value: unknown): Record<string, unknown> | null => (typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null);

/** The connection and series an ASN page job was printed for (`detail.asn` of its payload), or `null` when it is no ASN page job. */
function asnPage(payload: unknown): { connection: string; series: string; count: number | null } | null {
  const detail = asObject(asObject(payload)?.detail);
  const asn = asObject(detail?.asn);
  if (typeof asn?.connection !== "string" || typeof asn.series !== "string") return null;
  const summary = asObject(detail?.job_summary);
  const cells = Array.isArray(detail?.cells) ? detail.cells.length : null;
  return { connection: asn.connection, series: asn.series, count: typeof summary?.cell_count === "number" ? summary.cell_count : cells };
}

/**
 * The ASN page jobs of the same connection and series that were created at or after the press, by the hub's clock (the press
 * time of the marker plus the offset of the clocks it noted). Oldest first. Jobs of other series and earlier jobs of the same
 * person are never named.
 */
export function jobsSince(markers: readonly Unsettled[], jobs: readonly JobLike[]): JobSince[] {
  const found: JobSince[] = [];
  for (const job of jobs) {
    const page = asnPage(job.payload);
    const created = Date.parse(job.created_at);
    if (page === null || Number.isNaN(created)) continue;
    if (!markers.some((m) => m.connection === page.connection && m.series === page.series && created >= m.at + m.offset)) continue;
    found.push({ id: job.id, createdAt: job.created_at, count: page.count, connection: page.connection, series: page.series });
  }
  return found.sort((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt));
}
