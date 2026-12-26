// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import type { LookupCandidate } from "../../api/errorDetail";

/**
 * The entries of an app that share one code (a refused lookup, 409 `app-lookup-ambiguous`): name and ID of the first
 * few, and how many more there are. Names come from the app, so they wrap instead of overflowing.
 *
 * `renderRow` draws each entry as a row of its own (the location page asks which one was meant and gives each an Open
 * link); without it the entries are plain lines.
 */
export function CandidateList({
  candidates,
  total,
  renderRow,
}: {
  candidates: readonly LookupCandidate[];
  total: number;
  renderRow?: (candidate: LookupCandidate) => ReactNode;
}) {
  const { t } = useLingui();
  const more = total - candidates.length;
  return (
    <>
      {candidates.length > 0 ? (
        <ul className={renderRow ? "m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0" : "m-0 flex list-none flex-col gap-1 p-0"}>
          {candidates.map((c) => (
            <li key={c.id} className={renderRow ? "border-b border-line last:border-b-0" : undefined}>
              {renderRow ? (
                renderRow(c)
              ) : (
                <>
                  <span className="break-words">{c.name}</span> <span className="text-ink-2">#{c.id}</span>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      {more > 0 ? <p className="m-0 text-ink-2">{t`and ${more} more`}</p> : null}
    </>
  );
}
