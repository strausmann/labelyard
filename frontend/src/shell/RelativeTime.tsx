// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useRelativeTime } from "./relativeTime";

/**
 * A time as `<time dateTime title>`: the short relative phrase in the text, the full local time in the tooltip. `inSentence` is for a
 * place where words stand before it ("Last checked just now", "Zuletzt geprüft gerade eben"): the phrase goes on in lower case.
 */
export function RelativeTime({ iso, inSentence }: { iso: string; inSentence?: boolean }) {
  const { text, full } = useRelativeTime(iso);
  if (text === "") return null;
  const shown = inSentence ? text.charAt(0).toLocaleLowerCase() + text.slice(1) : text;
  return <time dateTime={iso} title={full}>{shown}</time>;
}
