// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { cellsTaken, cellsUnconfirmed } from "../../api/errorDetail";
import { useAsnErrorText } from "../asn/errors";

type Forward = { to: "/asn" | "/asn/print"; label: string };

/**
 * The refusals of an ASN retry, in the words of the ASN pages (one table), with the way on: print the labels again from the
 * ASN page, release a held number there, ask again after `Retry-After`, or look at the prefix. `null` for anything else.
 */
function useAsnRefusal() {
  const { t } = useLingui();
  const text = useAsnErrorText();
  return (error: ApiError): { text: string; forward: Forward | null; wait: number | null } | null => {
    const code = error.code ?? "";
    const toPrint: Forward = { to: "/asn/print", label: t`Print new labels from the ASN page` };
    switch (code) {
      case "asn_series_changed":
        // The shared sentence already ends in "Print a new page."; the link is the way there, so nothing more is said.
        return { text: text(error), forward: toPrint, wait: null };
      case "asn_number_taken":
        return {
          text: `${text(error)} ${t`On the numbers page a number that this page held can be released once the old label is destroyed.`}`,
          forward: { to: "/asn", label: t`Open the ASN numbers` },
          wait: null,
        };
      case "asn_prefix_unconfirmed":
      case "asn_prefix_mismatch":
      case "asn_prefix_changed":
        return { text: text(error), forward: { to: "/asn/print", label: t`Check the prefix on the ASN page` }, wait: null };
      case "asn_reading":
      case "asn_busy":
        return { text: text(error), forward: null, wait: error.retryAfterSeconds ?? 5 };
      case "asn_label_qr_too_small":
      case "asn_label_text_too_long":
      case "asn_too_many_documents":
      case "integration_lookup_failed":
      case "integration_not_configured":
        return { text: text(error), forward: null, wait: null };
      case "job_not_retryable": {
        const reason = error.errorDetail?.reason;
        if (reason === "asn_page_reference_missing" || reason === "asn_numbers_unusable") {
          return { text: t`This page cannot be printed again: it no longer holds the numbers it was made with.`, forward: toPrint, wait: null };
        }
        return null;
      }
      default:
        return null;
    }
  };
}

/** Why a retry or a cancel was refused, in words. Anything unknown ends in the plain fallback. */
export function RetryError({ error, sheetCode, onRetry }: { error: unknown; sheetCode: string | null; onRetry?: () => void }) {
  const { t } = useLingui();
  const asnRefusal = useAsnRefusal();
  const asnText = useAsnErrorText();
  if (error instanceof ApiError) {
    if (error.status === 0) return <>{t`The hub could not be reached. Try again.`}</>;
    const unconfirmed = cellsUnconfirmed(error);
    if (unconfirmed) {
      const cells = unconfirmed.cells.join(", ");
      return (
        <>
          {t`Cells ${cells} may or may not have been printed. Resolve them on the sheet first, then retry.`}{" "}
          {sheetCode && (
            <Link to="/sheets/$code" params={{ code: sheetCode }} className="font-bold text-link underline underline-offset-2">
              {t`Open ${sheetCode}`}
            </Link>
          )}
        </>
      );
    }
    const taken = cellsTaken(error);
    if (taken) {
      const cells = taken.cells.join(", ");
      return <>{t`Cells ${cells} are in use by something else now. Print the labels again as a new page.`}</>;
    }
    if (error.code === "job_not_retryable" && error.errorDetail?.reason === "margin_code_only") {
      const code = typeof error.errorDetail.sheet_code === "string" ? error.errorDetail.sheet_code : sheetCode;
      return (
        <>
          {t`This job printed only the sheet code in the margin. Print it again with Reprint margin code on the sheet page.`}{" "}
          {code && (
            <Link to="/sheets/$code" params={{ code }} className="font-bold text-link underline underline-offset-2">
              {t`Open ${code}`}
            </Link>
          )}
        </>
      );
    }
    const asn = asnRefusal(error);
    if (asn) {
      return (
        <>
          {asn.text}{" "}
          {asn.forward && (
            <Link to={asn.forward.to} className="font-bold text-link underline underline-offset-2">
              {asn.forward.label}
            </Link>
          )}
          {asn.wait !== null && onRetry && (
            <>
              {" "}
              <span>{t`Try again in about ${asn.wait} seconds.`}</span>{" "}
              <Button onPress={onRetry} className="font-bold text-link underline underline-offset-2">
                {t`Try again`}
              </Button>
            </>
          )}
        </>
      );
    }
    if (error.code === "hub_stopping") return <>{t`The hub is restarting and takes no new print. Nothing was printed. Try again in a minute.`}</>;
    if (error.code === "job_not_retryable") return <>{t`This job cannot be retried: nothing is left to print.`}</>;
    // The same refusal in the problem shape (hyphen): the stored page can no longer be drawn.
    if (error.code === "job-not-retryable") return <>{t`This job cannot be retried: its stored page can no longer be drawn.`}</>;
    if (error.code === "printer-unavailable") return <>{t`The print queue does not know this printer yet. Try again in a moment.`}</>;
    if (error.code === "printer-identity-mismatch") return <>{t`This printer may be a different device now. An admin has to confirm it on the printer's page first.`}</>;
    if (error.code === "tray_unknown") return <>{t`The tray this job used is not available any more. Print the labels again as a new page.`}</>;
    if (error.code === "printer_disabled") return <>{t`The printer is switched off. Switch it on in the settings, then retry.`}</>;
    if (error.code === "insufficient_scope") return <>{t`Retrying needs a print or admin key.`}</>;
    if (error.code === "printer_not_allowed") return <>{t`This key may not use this printer.`}</>;
    // An ASN code no table knows: the ASN pages show the server's own message with the code, so does this page, or nobody could look it up.
    if (error.code?.startsWith("asn_")) return <>{t`The job could not be retried.`} {asnText(error)}</>;
  }
  return <>{t`The job could not be retried.`}</>;
}

export function CancelError({ error }: { error: unknown }) {
  const { t } = useLingui();
  if (error instanceof ApiError && error.status === 0) return <>{t`The hub could not be reached. Try again.`}</>;
  return <>{t`The job could not be cancelled.`}</>;
}
