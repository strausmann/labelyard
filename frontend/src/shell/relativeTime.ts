// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useMemo, useSyncExternalStore } from "react";
import { useInfo } from "../app/session";

export interface RelativeTime {
  /** The short phrase for the row: "5 min ago", "Yesterday 14:02", "8 Dec, 17:05". Empty for an invalid time. */
  text: string;
  /** The full local date and time, for `title`. */
  full: string;
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** The phrases of a language; the hook builds them from the Lingui catalog, a test passes its own. */
export interface RelativeWords {
  justNow: string;
  minutesAgo: (n: number) => string;
  hoursAgo: (n: number) => string;
  yesterdayAt: (time: string) => string;
}

/** How a language writes a date: no words, only order and separator ("28 Nov, 09:15" / "28.11. 09:15"). */
interface DateLayout {
  join: string;
  /** The `Intl` locale that orders day, month and year the way the language does. */
  intl: string;
  dateNoYear: Intl.DateTimeFormatOptions;
  dateWithYear: Intl.DateTimeFormatOptions;
}

const EN: DateLayout = {
  join: ", ",
  intl: "en-GB",
  dateNoYear: { day: "numeric", month: "short" },
  dateWithYear: { day: "numeric", month: "short", year: "numeric" },
};

const DE: DateLayout = {
  join: " ",
  intl: "de-DE",
  dateNoYear: { day: "numeric", month: "numeric" },
  dateWithYear: { day: "numeric", month: "numeric", year: "numeric" },
};

const layoutFor = (locale: string): DateLayout => (locale.toLowerCase().startsWith("de") ? DE : EN);

/** The zone as given, or the browser's own when `Intl` does not know it (the info is not loaded yet, or the name is bad). */
function usableZone(timeZone: string): string {
  try {
    new Intl.DateTimeFormat("en", { timeZone });
    return timeZone;
  } catch {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  }
}

/** The calendar day of an instant in a zone, as a day number (comparable, no time of day). */
function localDay(date: Date, timeZone: string): { day: number; year: number } {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric", month: "numeric", day: "numeric" }).formatToParts(date);
  const part = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  return { day: Date.UTC(part("year"), part("month") - 1, part("day")) / DAY, year: part("year") };
}

/**
 * When a job was made, the way the Overview and the Jobs list say it (one helper, so both agree): under a minute
 * "Just now", under an hour minutes, the rest of today hours, yesterday with its time, then the date. Yesterday
 * stays relative across New Year ("Yesterday 23:50" on 1 January); the year appears only for older dates outside
 * the current year. Days are read in `timeZone` (the hub's), not the browser's.
 */
export function formatRelative(iso: string, now: Date, locale: string, timeZone: string, words: RelativeWords): RelativeTime {
  const date = new Date(iso);
  if (iso === "" || Number.isNaN(date.getTime())) return { text: "", full: "" };
  const zone = usableZone(timeZone);
  const layout = layoutFor(locale);
  const time = new Intl.DateTimeFormat(layout.intl, { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(date);
  const full = new Intl.DateTimeFormat(layout.intl, { timeZone: zone, dateStyle: "long", timeStyle: "short", hourCycle: "h23" }).format(date);

  const elapsed = now.getTime() - date.getTime();
  if (elapsed < MINUTE) return { text: words.justNow, full }; // also a clock slightly ahead of ours
  if (elapsed < HOUR) return { text: words.minutesAgo(Math.floor(elapsed / MINUTE)), full };

  const then = localDay(date, zone);
  const today = localDay(now, zone);
  if (then.day === today.day) return { text: words.hoursAgo(Math.floor(elapsed / HOUR)), full };
  if (today.day - then.day === 1) return { text: words.yesterdayAt(time), full }; // also across New Year
  if (then.year !== today.year) {
    return { text: `${new Intl.DateTimeFormat(layout.intl, { ...layout.dateWithYear, timeZone: zone }).format(date)}${layout.join}${time}`, full };
  }
  return { text: `${new Intl.DateTimeFormat(layout.intl, { ...layout.dateNoYear, timeZone: zone }).format(date)}${layout.join}${time}`, full };
}

// One timer for all rows on the screen, alive only while a row is mounted. It fires on the minute
// boundary (the clock `minuteNow` reads), so a row never shows a minute-old phrase for up to a minute.
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;
const minuteNow = () => Math.floor(Date.now() / MINUTE);

function scheduleTick(): void {
  timer = setTimeout(() => {
    timer = undefined;
    listeners.forEach((l) => l());
    // The last listener may have left during the call (its cleanup found no timer to clear): no one is left to wake.
    if (listeners.size > 0 && timer === undefined) scheduleTick();
  }, MINUTE - (Date.now() % MINUTE));
}

/** Exported for the test of the timer's lifetime; rows use `useRelativeTime`. */
export function subscribeMinute(listener: () => void): () => void {
  listeners.add(listener);
  if (timer === undefined) scheduleTick();
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  };
}

/** `formatRelative` in the hub's time zone and the active language; it re-renders on every minute boundary. */
export function useRelativeTime(iso: string): RelativeTime {
  const { t, i18n } = useLingui();
  const words = useMemo<RelativeWords>(
    () => ({
      justNow: t`Just now`,
      minutesAgo: (n) => t`${n} min ago`,
      hoursAgo: (n) => t`${n} h ago`,
      yesterdayAt: (time) => t`Yesterday ${time}`,
    }),
    [t],
  );
  const info = useInfo();
  const minute = useSyncExternalStore(subscribeMinute, minuteNow, minuteNow);
  const timeZone = info.data?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  // `minute` is the clock: it changes the result once a minute, so it is the cache key and the "now" in one.
  return formatRelative(iso, new Date(minute * MINUTE), i18n.locale, timeZone, words);
}
