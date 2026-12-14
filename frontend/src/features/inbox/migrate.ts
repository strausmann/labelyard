// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { QueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "../../api/client";
import { randomUuid } from "../../api/randomId";
import type { components } from "../../api/schema.gen";
import { INBOX_KEY } from "./api";

/** The old browser-side cart, the "already moved" marker, and this browser's stable id (the server's import scope). */
const CART_KEY = "lph.cart";
const MIGRATED_KEY = "lph.cart.migrated";
const DEVICE_KEY = "lph.device";

/** The import takes at most this many lines per request. */
const CHUNK = 500;

type ImportLine = components["schemas"]["InboxImportLine"];
type ImportResult = components["schemas"]["InboxImportResult"];
type ImportResponse = components["schemas"]["InboxImportResponse"];

/** Why a line was refused by the import; `unknown` when the server named no reason (or one this version does not know). */
export type RefusalReason = NonNullable<ImportResult["reason"]> | "unknown";

export interface MigrationNote {
  /** How many lines are still in this browser. */
  count: number;
  /** Lines the server refused, with the reason; they stay in this browser. */
  lines: { name: string; reason: RefusalReason }[];
  /** The error of a request that failed as a whole (network, 5xx, 403, 422), or null. */
  error: unknown;
}

const storage = {
  get(key: string): string | null {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key: string, value: string): void {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* storage is blocked or full: nothing to keep the state in */
    }
  },
  remove(key: string): void {
    try {
      localStorage.removeItem(key);
    } catch {
      /* see set */
    }
  },
};

let memoryDevice: string | null = null;
let started = false;
let running: Promise<"none" | "done" | "failed"> | null = null;
let note: MigrationNote | null = null;
const listeners = new Set<() => void>();

/** This browser's id, made once and stored; one id per page when storage is unavailable. */
export function deviceId(): string {
  if (memoryDevice !== null) return memoryDevice;
  const known = storage.get(DEVICE_KEY);
  memoryDevice = known !== null && known.length > 0 ? known : randomUuid();
  if (known !== memoryDevice) storage.set(DEVICE_KEY, memoryDevice);
  return memoryDevice;
}

export const getMigrationNote = (): MigrationNote | null => note;
export function subscribeMigrationNote(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}
function setNote(next: MigrationNote | null): void {
  note = next;
  listeners.forEach((l) => l());
}

/** Test seam: forget everything this module holds in memory. */
export function resetMigrationForTests(): void {
  memoryDevice = null;
  started = false;
  running = null;
  setNote(null);
}

const isLine = (value: unknown): value is ImportLine => {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.app === "string" &&
    v.app !== "" &&
    typeof v.id === "string" &&
    v.id !== "" &&
    typeof v.name === "string" &&
    typeof v.content_type === "string" &&
    typeof v.copies === "number" &&
    Number.isFinite(v.copies)
  );
};

/** The usable lines of `lph.cart`, in the shape the import takes; junk entries are left out. */
function readLines(): ImportLine[] {
  const raw = storage.get(CART_KEY);
  if (raw === null) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isLine).map(({ app, id, name, content_type, copies }) => ({ app, id, name, content_type, copies }));
  } catch {
    return [];
  }
}

const keyOf = (line: { app: string; id: string }) => `${line.app}\u0000${line.id}`;

/** The answer per line: the 2xx body, or what a 409 `inbox_full` carries (the lines that fitted are kept). */
function resultsOf(error: unknown): ImportResult[] | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const results = error.errorDetail?.results;
  return Array.isArray(results) ? (results as ImportResult[]) : null;
}

async function run(client: QueryClient): Promise<"none" | "done" | "failed"> {
  // Nothing left to move (done, or the cart is gone: another tab moved or cleared it): a note an earlier try left is stale.
  const sent = storage.get(MIGRATED_KEY) !== null ? [] : readLines();
  if (sent.length === 0) {
    setNote(null);
    return "none";
  }

  const accepted = new Set<string>();
  const refused = new Map<string, RefusalReason>();
  let failure: unknown = null;
  for (let from = 0; from < sent.length && failure === null; from += CHUNK) {
    const chunk = sent.slice(from, from + CHUNK);
    let results: ImportResult[] | null;
    try {
      const answer = await apiFetch<ImportResponse>("/api/v1/inbox/import", { method: "POST", json: { device_id: deviceId(), lines: chunk } });
      results = answer.results;
    } catch (error) {
      results = resultsOf(error);
      if (results === null) failure = error;
    }
    for (const r of results ?? []) {
      const line = chunk[r.index];
      if (line === undefined) continue;
      if (r.outcome === "refused") refused.set(keyOf(line), r.reason ?? "unknown");
      else accepted.add(keyOf(line));
    }
  }

  // Take out only what the server took. Re-read first: another tab may have changed the cart while this one waited.
  const left = readLines().filter((l) => !accepted.has(keyOf(l)));
  const current = storage.get(CART_KEY) !== null;
  if (current) {
    if (left.length === 0) {
      storage.remove(CART_KEY);
      storage.set(MIGRATED_KEY, "1");
    } else {
      storage.set(CART_KEY, JSON.stringify(left));
    }
  }
  if (accepted.size > 0) await client.invalidateQueries({ queryKey: INBOX_KEY });

  if (!current || left.length === 0) {
    setNote(null);
    return failure === null ? "done" : "failed";
  }
  setNote({ count: left.length, lines: left.flatMap((l) => (refused.has(keyOf(l)) ? [{ name: l.name, reason: refused.get(keyOf(l))! }] : [])), error: failure });
  return "failed";
}

/**
 * Moves the old browser-side cart (`lph.cart`) into the server's print inbox. Only lines the server accepted leave
 * the browser; a line it refused, or a request that failed, keeps everything it did not take. It never retries
 * itself: the caller runs it again on a page load or on a user's press.
 */
export function migrateLocalCart(client: QueryClient): Promise<"none" | "done" | "failed"> {
  // A run that throws (a storage or cache error) must not end as an unhandled rejection in whoever started it: it is
  // shown as the note's error, and the lines stay where they are.
  running ??= run(client)
    .catch((error: unknown): "failed" => {
      setNote({ count: readLines().length, lines: [], error });
      return "failed";
    })
    .finally(() => {
      running = null;
    });
  return running;
}

/** The automatic attempt: once per page load, from whichever page uses the cart first. */
export function migrateOnFirstLoad(client: QueryClient): void {
  if (started) return;
  started = true;
  void migrateLocalCart(client);
}

/** The user's press on "Try again". */
export const retryMigration = (client: QueryClient): Promise<"none" | "done" | "failed"> => migrateLocalCart(client);

/** The user gave the remaining lines up: they leave the browser and the marker is set. */
export function discardLocalCart(): void {
  storage.remove(CART_KEY);
  storage.set(MIGRATED_KEY, "1");
  setNote(null);
}
