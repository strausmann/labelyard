// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { LookupCandidate } from "../../api/errorDetail";

/**
 * The entries of an app that share one code (a refused lookup, 409 `app-lookup-ambiguous`): name and ID of the first
 * few, and how many more there are. Names come from the app, so they wrap instead of overflowing.
 */
export function CandidateList({ candidates, total }: { candidates: readonly LookupCandidate[]; total: number }) {
  const { t } = useLingui();
  const more = total - candidates.length;
  return (
    <>
      {candidates.length > 0 ? (
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {candidates.map((c) => (
            <li key={c.id}>
              <span className="break-words">{c.name}</span> <span className="text-ink-2">#{c.id}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {more > 0 ? <p className="m-0 text-ink-2">{t`and ${more} more`}</p> : null}
    </>
  );
}
