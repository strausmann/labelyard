// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useEffect, useRef } from "react";

/**
 * When the detail of a line closes because the line was decided (accepted or kept), the badge that opened it is gone and
 * the focus would fall to the page. It goes to the next pending line's "Show changes" (the one after it in the list, else
 * the first), and when none is left to the summary heading. A close that leaves the line pending (Close, Escape, Back)
 * is left to the dialog, which returns the focus to the badge itself.
 */
export function useFocusAfterDecision(openId: string | null, pendingIds: readonly string[], orderedIds: readonly string[]) {
  const was = useRef<string | null>(null);
  useEffect(() => {
    const previous = was.current;
    was.current = openId;
    if (previous === null || openId === previous || pendingIds.includes(previous)) return;
    const from = orderedIds.indexOf(previous);
    const next = pendingIds.slice().sort((a, b) => orderedIds.indexOf(a) - orderedIds.indexOf(b)).find((id) => orderedIds.indexOf(id) > from) ?? pendingIds[0];
    // After the dialog's own focus handling (it returns the focus when it unmounts), so this one is the last word.
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const target = next === undefined ? document.getElementById("refresh-summary-h") : document.querySelector<HTMLElement>(`[data-show-changes="${CSS.escape(next)}"]`);
        target?.focus();
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [openId, pendingIds, orderedIds]);
}
