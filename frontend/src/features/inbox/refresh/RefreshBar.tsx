// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { SECONDARY_BUTTON } from "../../ui";
import { needsNewRefresh, type RefreshFailure, type RefreshFlow } from "./api";

/** What went wrong with a refresh or an accept, in plain words; an accept always says that nothing was written. */
export function useRefreshErrorText(): (failure: RefreshFailure) => string {
  const { t } = useLingui();
  return ({ error, kind }) => {
    if (error instanceof ApiError) {
      if (error.code === "inbox_item_changed") return t`This item changed since the refresh. Refresh again to see the current difference. Nothing was written.`;
      if (error.code === "refresh_expired" || error.code === "refresh_not_found") return t`This refresh is too old. Refresh again to see the current data. Nothing was written.`;
      if (error.code === "inbox_item_printing") return t`Another device is printing one of these lines. Nothing was written. Try again in a moment.`;
      if (error.code === "refresh_running") return t`Another refresh is running. Try again in a moment.`;
      if (error.status === 403) return t`This key may not refresh the print inbox.`;
      if (error.status === 0) return t`The hub could not be reached. Nothing was changed.`;
    }
    return kind === "refresh" ? t`The data could not be refreshed. The list is unchanged.` : t`The changes could not be accepted. Nothing was written.`;
  };
}

/** The "Refresh data" button; the page puts it beside the selection. */
export function RefreshButton({ flow }: { flow: RefreshFlow }) {
  const { t } = useLingui();
  return (
    <Button className={`${SECONDARY_BUTTON} gap-2`} isDisabled={flow.busy} onPress={() => void flow.refresh()}>
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" className={`fill-none stroke-current stroke-2 [stroke-linecap:round] [stroke-linejoin:round] ${flow.busy ? "motion-safe:animate-spin" : ""}`}>
        <path d="M13.5 8a5.5 5.5 0 1 1-1.7-4M13.5 2.5v3h-3" />
      </svg>
      {flow.busy ? t`Refreshing…` : t`Refresh data`}
    </Button>
  );
}

/** A refusal in the page's words; where the refresh is the cure, the button to do it is next to it. */
export function FailureNotice({ failure, flow, withRefresh }: { failure: RefreshFailure; flow: RefreshFlow; withRefresh: boolean }) {
  const { t } = useLingui();
  const text = useRefreshErrorText()(failure);
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-r2 border border-bad bg-bad/10 p-3 text-ink">
      <p className="m-0 font-bold [overflow-wrap:anywhere]">{text}</p>
      {withRefresh && needsNewRefresh(failure.error) && (
        <Button className={PRIMARY_BUTTON} isDisabled={flow.busy} onPress={() => void flow.refresh()}>
          {t`Refresh data`}
        </Button>
      )}
    </div>
  );
}

/**
 * What a refresh found, above the list (design P3-4): one sentence of counts, what is not counted, and the two
 * decisions for all changed lines at once. With the freshness `snapshot` the explanation is there before any refresh,
 * because refreshing is then the only way a line's data changes.
 */
export function RefreshBar({ flow, freshness, readOnly }: { flow: RefreshFlow; freshness: string; readOnly: boolean }) {
  const { t } = useLingui();
  const snapshot = freshness === "snapshot";
  const { result } = flow;
  const barFailure = flow.failure !== null && flow.failure.where === "bar" ? flow.failure : null;

  const explanation = snapshot
    ? t`Printing uses the data stored when each line was added and never asks the source. Refreshing is the only way data changes.`
    : t`The print uses current data anyway (Settings › Print inbox). The refresh lets you look at the changes first.`;

  return (
    <>
      {result === null && snapshot && (
        <section aria-labelledby="refresh-snapshot-h" className="flex flex-col gap-1 rounded-r3 bg-info-soft p-4">
          <h2 id="refresh-snapshot-h" className="m-0 text-body font-bold">
            {t`Stored data only`}
          </h2>
          <p className="m-0">
            {t`Printing uses the data stored when each line was added, and never asks the source.`}{" "}
            {readOnly ? t`Refreshing is the only way that data changes, and it needs a print key.` : t`Refreshing is the only way data changes: use “Refresh data”, look at the changes, then accept or keep each one.`}
          </p>
        </section>
      )}

      {result !== null && (
        <section aria-labelledby="refresh-summary-h" className="flex flex-col gap-3 rounded-r3 border-2 border-link bg-surface p-4">
          <h2 id="refresh-summary-h" tabIndex={-1} className="m-0 text-section font-bold outline-none [overflow-wrap:anywhere]">
            {summarySentence(result.summary)}
          </h2>
          {result.summary.errors > 0 && (
            <p className="m-0 font-bold text-bad">
              {plural(result.summary.errors, {
                one: "# of the unreachable lines could not be checked because of an error in the hub.",
                other: "# of the unreachable lines could not be checked because of an error in the hub.",
              })}
            </p>
          )}
          <p className="m-0 text-small">
            {t`Refreshed just now. Nothing was changed yet: each line keeps its stored data until you accept the new data.`}{" "}
            {result.summary.no_source > 0 &&
              plural(result.summary.no_source, {
                one: "# line has no source to ask and is not counted as changed.",
                other: "# lines have no source to ask and are not counted as changed.",
              })}
          </p>
          <p className="m-0 text-small">{explanation}</p>
          {barFailure !== null && barFailure.kind === "accept" && <FailureNotice failure={barFailure} flow={flow} withRefresh />}
          <div className="flex flex-wrap gap-2">
            {flow.pending.length > 0 ? (
              <>
                <Button className={PRIMARY_BUTTON} isDisabled={flow.busy} onPress={() => void flow.accept("all", "bar")}>
                  {t`Accept all changes (${flow.pending.length})`}
                </Button>
                <Button className={SECONDARY_BUTTON} isDisabled={flow.busy} onPress={() => flow.keep(flow.pending.map((i) => i.item_id))}>
                  {t`Keep all`}
                </Button>
              </>
            ) : (
              <>
                {result.summary.changed > 0 && <p className="m-0 self-center text-small">{t`Every change is decided. Accepted lines use the new data, the others keep their stored data.`}</p>}
                <Button className={SECONDARY_BUTTON} onPress={flow.dismiss}>
                  {t`Done`}
                </Button>
              </>
            )}
          </div>
        </section>
      )}

      {barFailure !== null && barFailure.kind === "refresh" && <FailureNotice failure={barFailure} flow={flow} withRefresh={false} />}
    </>
  );
}

/** "4 of 12 changed · 1 unreachable · 1 deleted at the source": the counts, each in its own plural. */
function summarySentence(summary: NonNullable<RefreshFlow["result"]>["summary"]): string {
  const total = summary.total;
  // Every `unavailable` line wears the "Source unreachable" badge (the answer does not say which one the hub itself failed
  // on), so the headline counts the same lines; `errors` is told apart in its own sentence.
  // The lines whose code the source could not resolve have their own badge and count, not "unreachable".
  const unreachable = summary.unavailable - summary.refused;
  const parts = [plural(summary.changed, { one: `# of ${total} changed`, other: `# of ${total} changed` })];
  if (unreachable > 0) parts.push(plural(unreachable, { one: "# unreachable", other: "# unreachable" }));
  if (summary.refused > 0) parts.push(plural(summary.refused, { one: "# with a code to fix", other: "# with a code to fix" }));
  if (summary.deleted > 0) parts.push(plural(summary.deleted, { one: "# deleted at the source", other: "# deleted at the source" }));
  return parts.join(" · ");
}
