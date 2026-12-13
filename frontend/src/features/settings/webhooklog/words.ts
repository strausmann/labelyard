// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { BadgeState } from "../../../shell/StatusBadge";
import type { CallDetail, CallSummary, LineStatus } from "./api";
import { lineState } from "./api";

export const outcomeBadge = (outcome: string | null): BadgeState => {
  switch (outcome) {
    case "printed":
      return "ok";
    case "rejected":
    case "refused":
      return "bad";
    default:
      return "idle";
  }
};

/** Row tone: a refused call is highlighted (4xx red, 5xx amber); the status text stays beside it. */
export const callTone = (status: number): "bad" | "warn" | "none" => (status >= 500 ? "warn" : status >= 400 ? "bad" : "none");

export function useLogWords() {
  const { t } = useLingui();
  const outcome = (value: string | null): string => {
    switch (value) {
      case "parked":
        return t`Parked`;
      case "printed":
        return t`Printed`;
      case "mixed":
        return t`Printed and parked`;
      case "skipped":
        return t`Skipped`;
      case "duplicate":
        return t`Duplicate`;
      case "rejected":
        return t`Rejected`;
      case "refused":
        return t`Refused`;
      case "accepted":
        return t`Accepted`;
      default:
        return value ?? t`Unknown`;
    }
  };
  const line = (state: LineStatus): string => {
    switch (state) {
      case "parked":
        return t`Waiting in the inbox`;
      case "claimed":
        return t`Being printed from the inbox`;
      case "printed":
        return t`Printed`;
      case "removed":
        return t`Removed from the inbox`;
      case "expired":
        return t`Expired and removed`;
      default:
        return t`No longer in the inbox`;
    }
  };
  const job = (state: string): string => {
    switch (state) {
      case "queued":
        return t`Queued`;
      case "printing":
        return t`Printing`;
      case "done":
        return t`Done`;
      case "failed":
        return t`Failed`;
      case "cancelled":
        return t`Cancelled`;
      case "gone":
        return t`No longer known`;
      default:
        return state;
    }
  };
  /** "Label now": what became of the lines, else of the jobs, else why nothing was made. */
  const labelNow = (summary: CallSummary, call: CallDetail | undefined): string => {
    if (call !== undefined && call.produced.items.length > 0) {
      const counts = new Map<LineStatus, number>();
      for (const item of call.produced.items) {
        const state = lineState(call, item);
        counts.set(state, (counts.get(state) ?? 0) + 1);
      }
      return [...counts.entries()].map(([state, n]) => (n > 1 ? `${n}× ${line(state)}` : line(state))).join(", ");
    }
    if (call !== undefined && call.produced.jobs.length > 0) return call.produced.jobs.map((j) => job(j.state)).join(", ");
    if (summary.reason) return summary.reason;
    return summary.inbox_item_count + summary.job_count > 0 ? t`Loading…` : t`Nothing was made`;
  };
  return { outcome, line, job, labelNow };
}
