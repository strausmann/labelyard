// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { BadgeState } from "../../../shell/StatusBadge";
import type { CallSummary, LineStatus } from "./api";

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
      case "test":
        return t`Test`;
      default:
        return value ?? t`Unknown`;
    }
  };
  /** The refusals of the Kept label webhook as a sentence; any other reason (Grocy's own words, an unknown code) stays as the hub wrote it. */
  const reason = (value: string): string => {
    switch (value) {
      case "signature_missing":
        return t`The call carries no signature. Check that Kept has the secret.`;
      case "signature_malformed":
        return t`The signature cannot be read. Leave Header name empty in Kept.`;
      case "signature_mismatch":
        return t`The signature does not match. Check the secret in Kept.`;
      case "timestamp_stale":
        return t`The signature is too old or too new. Check that both clocks are right.`;
      case "secret_not_set":
        return t`No secret is set in Labelyard, so every call is refused. Set a secret first.`;
      case "delivery_id_invalid":
        return t`Kept sent no usable delivery ID.`;
      case "payload_invalid":
        return t`The label data from Kept could not be read.`;
      case "rules_changed_partial":
        return t`The rules changed while this label was being handled, so only a part of it was done. Send it again from Kept.`;
      case "delivery_incomplete":
        return t`Not every part of this label could be handled, and a part may already have printed. Check the printer first. Try again in Kept sends the label again as a new print: set the copies to what is missing.`;
      case "copies_too_many":
        return t`The label asks for more than 10 copies, so nothing was done.`;
      case "admission_busy":
        return t`Too many labels arrived at once, so this one was not handled and nothing was printed. Use Try again in Kept.`;
      case "rate_limited":
        return t`Kept sent more than 120 labels in a minute. Try again in a moment.`;
      case "storage_failed":
        return t`Labelyard could not record the delivery. Send it again from Kept.`;
      case "inbox_full":
        return t`The print inbox is full. Make room and send the label again from Kept.`;
      case "web_address_required":
        return t`The label needs the public web address of Kept for its QR code. Set it under Settings > Integrations > Kept.`;
      case "kept_label_printer_unavailable":
        return t`The printer for this label is off, unknown or has no default. Check the Kept rules and the printers.`;
      case "kept_label_sheet_type_unavailable":
        return t`The sheet type for this label is not set, unknown or archived.`;
      case "kept_label_disabled":
        return t`The Kept label webhook is switched off, so the label was refused. Switch it on first.`;
      case "invalid_signature":
        return t`The signature is missing or not valid. Check the secret in Kept.`;
      case "json_required":
        return t`Kept must send the label as JSON.`;
      case "body_too_large":
        return t`The label from Kept is too large, so nothing was done.`;
      case "kept_label_invalid":
        return t`The label data from Kept could not be read.`;
      case "kept_copies_too_many":
        return t`The label asks for more than 10 copies, so nothing was done.`;
      case "kept_rules_changed":
        return t`The rules changed while this label was being handled, so only a part of it was done. Send it again from Kept.`;
      case "kept_delivery_incomplete":
        return t`Not every part of this label could be handled, and a part may already have printed. Check the printer first.`;
      case "rate_limit_exceeded":
        return t`Too many labels arrived at once. Try again in a moment.`;
      case "kept_label_failed":
        return t`Labelyard could not handle this label. Send it again from Kept.`;
      default:
        return value;
    }
  };
  /** A reason of a Kept delivery, always as words: an unknown code gets a generic sentence, never the raw code. */
  const keptReason = (value: string): string => {
    const words = reason(value);
    return words === value && /^[a-z0-9_]+$/.test(value) ? t`This label was not handled. Open the call log for details.` : words;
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
  /** The state of a job as the list's "Label now" words it: a finished job is a printed label. */
  const jobNow = (state: string): string => (state === "done" ? t`Printed` : job(state));
  /** "Label now": what became of the lines, else of the jobs, else why nothing was made. The server joins it live. */
  const labelNow = (summary: CallSummary): string => {
    const { items, jobs } = summary.final_status;
    if (items.length > 0) {
      const counts = new Map<LineStatus, number>();
      for (const state of items) counts.set(state, (counts.get(state) ?? 0) + 1);
      return [...counts.entries()].map(([state, n]) => (n > 1 ? `${n}× ${line(state)}` : line(state))).join(", ");
    }
    if (jobs.length > 0) return jobs.map(jobNow).join(", ");
    return summary.reason ? reason(summary.reason) : t`Nothing was made`;
  };
  /** The cells of a sheet job: "cell 25" or "cells 25, 26". */
  const cellsText = (cells: readonly number[]): string => (cells.length === 1 ? t`cell ${cells[0]}` : t`cells ${cells.join(", ")}`);
  return { outcome, reason, keptReason, line, job, labelNow, cellsText };
}
