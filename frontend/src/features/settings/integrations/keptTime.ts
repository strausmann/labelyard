// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useEffect, useState } from "react";
import { useInfo } from "../../../app/session";

/** The hour of overlap after a rotation, in minutes: the bar of the previous secret is full at this value. */
export const OVERLAP_MINUTES = 60;

/** Whole minutes left until `untilSeconds` (a Unix time), rounded up so "0 min left" never shows while the secret still works; 0 once it has ended. */
export function minutesLeft(untilSeconds: number, nowMs: number): number {
  const left = untilSeconds * 1000 - nowMs;
  return left <= 0 ? 0 : Math.ceil(left / 60_000);
}

/** The clock time of a Unix time ("15:41") in the hub's time zone and the active language. */
export function clockOf(untilSeconds: number, locale: string, timeZone: string): string {
  let zone = timeZone;
  try {
    new Intl.DateTimeFormat("en", { timeZone });
  } catch {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  }
  return new Intl.DateTimeFormat(locale.toLowerCase().startsWith("de") ? "de-DE" : "en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(untilSeconds * 1000));
}

/** Date and time of a Unix time ("Mon 14 Dec 2026, 18:20" / "Mo., 14. Dez. 2026, 18:20") in the hub's zone and the active language. */
export function dateTimeOf(seconds: number, locale: string, timeZone: string): string {
  let zone = timeZone;
  try {
    new Intl.DateTimeFormat("en", { timeZone });
  } catch {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  }
  return new Intl.DateTimeFormat(locale.toLowerCase().startsWith("de") ? "de-DE" : "en-GB", {
    timeZone: zone,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(seconds * 1000));
}

/** The time now, refreshed every minute while `active`: the countdown of the previous secret re-reads it, so it never stands still. */
export function useMinuteClock(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

/** `clockOf` for the active language and the hub's time zone. */
export function useClockOf(): (untilSeconds: number) => string {
  const { i18n } = useLingui();
  const info = useInfo();
  const timeZone = info.data?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (untilSeconds) => clockOf(untilSeconds, i18n.locale, timeZone);
}

/** `dateTimeOf` for the active language and the hub's time zone. */
export function useDateTimeOf(): (seconds: number) => string {
  const { i18n } = useLingui();
  const info = useInfo();
  const timeZone = info.data?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (seconds) => dateTimeOf(seconds, i18n.locale, timeZone);
}
