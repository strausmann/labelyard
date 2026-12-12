// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react";
import { useSyncExternalStore } from "react";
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

/** The words of a language. English is the fallback for every other one. */
interface Words {
  justNow: string;
  minutes: (n: number) => string;
  hours: (n: number) => string;
  yesterday: (time: string) => string;
  /** Joins the date and the time ("28 Nov, 09:15" / "28.11. 09:15"). */
  join: string;
  /** The `Intl` locale that orders day, month and year the way the language does. */
  intl: string;
  dateNoYear: Intl.DateTimeFormatOptions;
  dateWithYear: Intl.DateTimeFormatOptions;
}

const EN: Words = {
  justNow: "Just now",
  minutes: (n) => `${n} min ago`,
  hours: (n) => `${n} h ago`,
  yesterday: (time) => `Yesterday ${time}`,
  join: ", ",
  intl: "en-GB",
  dateNoYear: { day: "numeric", month: "short" },
  dateWithYear: { day: "numeric", month: "short", year: "numeric" },
};

const DE: Words = {
  justNow: "Gerade eben",
  minutes: (n) => `vor ${n} Min.`,
  hours: (n) => `vor ${n} Std.`,
  yesterday: (time) => `Gestern ${time}`,
  join: " ",
  intl: "de-DE",
  dateNoYear: { day: "numeric", month: "numeric" },
  dateWithYear: { day: "numeric", month: "numeric", year: "numeric" },
};

const wordsFor = (locale: string): Words => (locale.toLowerCase().startsWith("de") ? DE : EN);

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
 * "Just now", under an hour minutes, the rest of today hours, yesterday with its time, then the date, with the
 * year when it is not this year. The year wins over "yesterday", so New Year's Eve seen on 1 January carries its
 * year. Days are read in `timeZone` (the hub's), not the browser's.
 */
export function formatRelative(iso: string, now: Date, locale: string, timeZone: string): RelativeTime {
  const date = new Date(iso);
  if (iso === "" || Number.isNaN(date.getTime())) return { text: "", full: "" };
  const zone = usableZone(timeZone);
  const words = wordsFor(locale);
  const time = new Intl.DateTimeFormat(words.intl, { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(date);
  const full = new Intl.DateTimeFormat(words.intl, { timeZone: zone, dateStyle: "long", timeStyle: "short", hourCycle: "h23" }).format(date);

  const elapsed = now.getTime() - date.getTime();
  if (elapsed < MINUTE) return { text: words.justNow, full }; // also a clock slightly ahead of ours
  if (elapsed < HOUR) return { text: words.minutes(Math.floor(elapsed / MINUTE)), full };

  const then = localDay(date, zone);
  const today = localDay(now, zone);
  if (then.day === today.day) return { text: words.hours(Math.floor(elapsed / HOUR)), full };
  if (today.day - then.day === 1) return { text: words.yesterday(time), full }; // also across New Year
  if (then.year !== today.year) {
    return { text: `${new Intl.DateTimeFormat(words.intl, { ...words.dateWithYear, timeZone: zone }).format(date)}${words.join}${time}`, full };
  }
  return { text: `${new Intl.DateTimeFormat(words.intl, { ...words.dateNoYear, timeZone: zone }).format(date)}${words.join}${time}`, full };
}

// One timer for all rows on the screen, alive only while a row is mounted.
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setInterval> | undefined;
const minuteNow = () => Math.floor(Date.now() / MINUTE);

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  timer ??= setInterval(() => listeners.forEach((l) => l()), MINUTE);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
  };
}

/** `formatRelative` in the hub's time zone and the active language; it re-renders once a minute. */
export function useRelativeTime(iso: string): RelativeTime {
  const { i18n } = useLingui();
  const info = useInfo();
  const minute = useSyncExternalStore(subscribe, minuteNow, minuteNow);
  const timeZone = info.data?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  // `minute` is the clock: it changes the result once a minute, so it is the cache key and the "now" in one.
  return formatRelative(iso, new Date(minute * MINUTE), i18n.locale, timeZone);
}
