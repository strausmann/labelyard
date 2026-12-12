// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useRelativeTime } from "./relativeTime";

/** A time as `<time dateTime title>`: the short relative phrase in the text, the full local time in the tooltip. */
export function RelativeTime({ iso }: { iso: string }) {
  const { text, full } = useRelativeTime(iso);
  if (text === "") return null;
  return <time dateTime={iso} title={full}>{text}</time>;
}
