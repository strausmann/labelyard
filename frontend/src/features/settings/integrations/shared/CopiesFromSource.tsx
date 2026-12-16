// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { HINT, LABEL } from "../../controls";

/**
 * The Copies field of a source that sets the copies itself (Kept): a read-only box that says so, with the reason under
 * it. Used by the default decision and by the rule editor, so the two read the same.
 */
export function CopiesFromSource({ id, value, hint }: { id: string; value: string; hint: string }) {
  const { t } = useLingui();
  return (
    <div role="group" aria-labelledby={`${id}-copies-label`} aria-describedby={`${id}-copies-hint`} className="flex flex-col gap-1.5">
      <span id={`${id}-copies-label`} className={LABEL}>
        {t`Copies`}
      </span>
      <span className="flex min-h-11 items-center rounded-r2 border border-line bg-sunken px-3 text-ink-2">
        {value}
      </span>
      <p id={`${id}-copies-hint`} className={HINT}>
        {hint}
      </p>
    </div>
  );
}
