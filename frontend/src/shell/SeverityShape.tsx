// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Severity } from "../features/notifications/derive";

const SHAPE_COLOUR: Record<Severity, string> = { error: "text-bad", warning: "text-warn", success: "text-ok", info: "text-ok" };

/** A severity is a shape plus a word, never colour alone (spec 5.2): the warning is the diamond, the rest are dots. */
export function SeverityShape({ severity, size = 10 }: { severity: Severity; size?: number }) {
  const diamond = severity === "warning";
  return (
    <svg
      viewBox="0 0 10 10"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      data-shape={diamond ? "diamond" : "dot"}
      data-severity={severity}
      className={`shrink-0 fill-current ${SHAPE_COLOUR[severity]}`}
    >
      {diamond ? <polygon points="5,0 10,5 5,10 0,5" /> : <circle cx="5" cy="5" r="5" />}
    </svg>
  );
}
