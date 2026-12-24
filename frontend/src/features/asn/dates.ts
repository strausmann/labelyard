// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useInfo } from "../../app/session";

function format(iso: string, locale: string, zone: string | undefined, options: Intl.DateTimeFormatOptions): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const intl = locale.startsWith("de") ? "de-DE" : "en-GB";
  try {
    return new Intl.DateTimeFormat(intl, { ...options, ...(zone ? { timeZone: zone } : {}) }).format(date);
  } catch {
    // A zone the browser does not know: the browser's own.
    return new Intl.DateTimeFormat(intl, options).format(date);
  }
}

/** A calendar date in the hub's time zone and the language of the person: "2 Nov 2026" / "2. Nov. 2026". */
export function useDateText(): (iso: string) => string {
  const { i18n } = useLingui();
  const zone = useInfo().data?.time_zone;
  return (iso) => format(iso, i18n.locale, zone, { day: "numeric", month: "short", year: "numeric" });
}

/** A day and the time of day, short: "13 Dec, 13:58" / "13. Dez., 13:58". */
export function useShortDateTimeText(): (iso: string) => string {
  const { i18n } = useLingui();
  const zone = useInfo().data?.time_zone;
  return (iso) => format(iso, i18n.locale, zone, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

/** A date and time of day, the way a "last checked" line names it: "Sun, 13 Dec 2026, 13:58". */
export function useDateTimeText(): (iso: string) => string {
  const { i18n } = useLingui();
  const zone = useInfo().data?.time_zone;
  return (iso) => format(iso, i18n.locale, zone, { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}
