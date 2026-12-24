// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * A start whose answer never came: the hub may have taken the job. The job page keeps a marker of it in this tab's session storage,
 * so a reload does not enable Start again (the next preview would give the next numbers, and a second sheet would print). The marker
 * names the connection and the series and the time of the press, never a number. It goes when the person says they checked, or when
 * the Jobs page lists a job created since.
 */
export interface Unsettled {
  connection: string;
  series: string;
  /** When Start was pressed, in milliseconds. */
  at: number;
}

const KEY = "lph.asn.unsettled";
/** The clocks of browser and hub differ by a little: a job this much older than the press still counts as created after it. */
const SKEW_MS = 2 * 60_000;

function read(): Unsettled[] {
  try {
    const raw = sessionStorage.getItem(KEY);
    const parsed: unknown = raw === null ? [] : JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (m): m is Unsettled => typeof m === "object" && m !== null && typeof (m as Unsettled).connection === "string" && typeof (m as Unsettled).series === "string" && typeof (m as Unsettled).at === "number",
    );
  } catch {
    return [];
  }
}

function write(markers: Unsettled[]): void {
  try {
    if (markers.length === 0) sessionStorage.removeItem(KEY);
    else sessionStorage.setItem(KEY, JSON.stringify(markers));
  } catch {
    /* storage is blocked: the page still holds the state in memory */
  }
}

export const unsettledStarts = (): Unsettled[] => read();

export function markUnsettled(connection: string, series: string): void {
  write([...read(), { connection, series, at: Date.now() }]);
}

/** The person looked and says the start can be forgotten. */
export function clearUnsettled(): void {
  write([]);
}

/** An ASN page job: its cells carry the source `paperless-asn`. */
const isAsnJob = (payload: unknown): boolean => JSON.stringify(payload ?? null).includes('"paperless-asn"');

/** The Jobs page listed these jobs: a marker with an ASN page job created since its press is settled, the job is seen. */
export function settleSeenJobs(jobs: readonly { created_at: string; payload: unknown }[]): void {
  const markers = read();
  if (markers.length === 0) return;
  const times = jobs.filter((j) => isAsnJob(j.payload)).map((j) => Date.parse(j.created_at)).filter((n) => !Number.isNaN(n));
  const open = markers.filter((m) => !times.some((t) => t >= m.at - SKEW_MS));
  if (open.length !== markers.length) write(open);
}
