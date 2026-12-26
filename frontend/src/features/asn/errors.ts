// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { ApiError } from "../../api/client";
import { useSheetErrorText } from "../sheets/errors";

/** The codes of the number routes whose answer carries the state of the number (`error_detail.state`). */
const stateOf = (error: ApiError): string | null => (typeof error.errorDetail?.state === "string" ? error.errorDetail.state : null);

/**
 * The words for a failed ASN request. The job's own codes (a stale preview, a series that is short or used up, a sheet that
 * cannot take the labels) come from the shared sheet table, which is the one place that words them. What this file adds are
 * the codes of the connection, the prefix and the number routes. A code that no table knows is shown with the server's
 * own message and the code, so nobody has to look it up.
 */
export function useAsnErrorText(): (error: unknown, fallback?: string) => string {
  const { t } = useLingui();
  const sheetText = useSheetErrorText();
  return (error, fallback) => {
    if (error instanceof ApiError) {
      switch (error.code) {
        case "network_error":
          return t`The server cannot be reached.`;
        case "integration_lookup_failed":
          return t`Paperless did not answer.`;
        case "integration_not_configured":
          return t`Paperless is not set up. Enter its address and token under Settings › Integrations › Paperless.`;
        case "hub_stopping":
          return t`The hub is restarting and takes no new print. Nothing was printed. Try again in a minute.`;
        case "asn_busy":
          return t`The hub is reading other number ranges right now. Try again in a moment.`;
        case "asn_too_many_documents":
          return t`Paperless holds more numbered documents in this range than the hub can read. Use a smaller range for this series.`;
        case "asn_prefix_unconfirmed":
          return t`Paperless does not tell its barcode prefix. Confirm that the prefix of the connection is the one Paperless uses, then print.`;
        case "asn_prefix_mismatch":
          return t`The prefix of the connection is not the one Paperless expects. Change it under Settings › Integrations › Paperless; it cannot be confirmed.`;
        case "asn_prefix_changed":
          return t`The prefix or the address of the connection changed while it was checked. Check it again.`;
        case "asn_release_needs_confirmation":
          return t`Confirm that the old label is destroyed before the number is released.`;
        case "asn_number_not_found":
          return t`The hub holds no such number.`;
        case "asn_number_state_conflict": {
          switch (stateOf(error)) {
            case "seen":
              return t`Paperless has this number now, so it is assigned and can neither be released nor marked lost.`;
            case "pending":
              return t`A job that is still running holds this number. It is settled when the job ends.`;
            case "lost":
              return t`This number is lost for good. It cannot be released.`;
            case "released":
              return t`This number is free again. It cannot be marked lost.`;
            default:
              return t`The number is in a state that does not allow this.`;
          }
        }
        case "asn_write_conflict":
          return t`Another change got there first. Try again.`;
        case "paperless_connection_not_found":
          return t`That connection does not exist.`;
        case "asn_series_not_found":
          return t`That series does not exist.`;
        case "asn_invalid_value":
          return t`A value of the request is not allowed.`;
        case "media_kind_mismatch":
          return t`That printer cannot print sheets. Choose a page printer.`;
        case "insufficient_cells":
          return t`The sheet has no free cell for this.`;
        case "content_type_data_mismatch":
          return t`This sheet type cannot carry ASN labels: its labels have no QR code or are round.`;
        case "session_unknown":
          return t`Checking your session. Try again in a moment.`;
      }
      // The shared table words the rest; what it does not know it answers with a generic line, which is replaced here.
      const marker = "\u0000";
      const generic = sheetText(new ApiError(error.status, marker, ""));
      const known = sheetText(error);
      if (!generic.includes(marker) || known !== generic.replace(marker, error.code ?? "")) return known;
      const message = error.detail.trim();
      const code = error.code;
      if (code && message && !/^HTTP \d+$/.test(message)) return t`${message} (${code})`;
      if (code) return t`The server did not accept this (${code}).`;
    }
    return fallback ?? t`The request failed.`;
  };
}
