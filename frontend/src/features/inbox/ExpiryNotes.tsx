// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Button } from "react-aria-components";
import { apiFetch } from "../../api/client";
import { NOTICES_KEY, type SheetTypeNotice } from "../notifications/derive";
import { SeverityShape } from "../notifications/NotificationCentre";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import type { InboxRead } from "./api";

const DISMISSED_KEY = "lph.inbox.expired.dismissed";
const KEEP = 20;

function readDismissed(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(DISMISSED_KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function writeDismissed(ids: string[]): void {
  try {
    localStorage.setItem(DISMISSED_KEY, JSON.stringify(ids.slice(-KEEP)));
  } catch {
    // Private mode or a full store: the note then comes back on the next visit, which is the safe side.
  }
}

/**
 * What the expiry did and will do, on the page the lines are on (M14): a warning while lines are close to their
 * removal, and a note after a removal. Neither is silent. The removal note stays until this browser dismisses that
 * very removal; a later one shows again.
 */
export function ExpiryNotes({ summary, limits }: Pick<InboxRead, "summary" | "limits">) {
  const { t, i18n } = useLingui();
  const warnId = useId();
  const doneId = useId();
  const notices = useQuery({ queryKey: NOTICES_KEY, queryFn: () => apiFetch<SheetTypeNotice[]>("/api/v1/notices") });
  const [dismissed, setDismissed] = useState(readDismissed);

  const removed = (notices.data ?? [])
    .filter((n) => n.kind === "inbox_expired" && !dismissed.includes(n.id))
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))[0];
  const soon = summary.expiring_soon.labels;
  const warning = limits.warning_days;
  const expiry = limits.expiry_days;

  const when = removed ? new Date(removed.at).toLocaleString(i18n.locale, { dateStyle: "medium", timeStyle: "short" }) : "";
  const count = removed?.count ?? 0;
  const removedTitle =
    count > 0
      ? plural(count, { one: "# label expired and was removed.", other: "# labels expired and were removed." })
      : t`Labels expired and were removed.`;

  return (
    <>
      {soon > 0 && (
        <section role="status" aria-labelledby={warnId} className={`${PANEL} flex items-start gap-3`}>
          <span className="mt-1.5">
            <SeverityShape severity="warning" />
          </span>
          <div className="flex min-w-0 flex-col gap-1">
            <strong id={warnId}>
              {plural(soon, {
                one: `# label expires in ${plural(warning, { one: "# day", other: "# days" })} or less.`,
                other: `# labels expire in ${plural(warning, { one: "# day", other: "# days" })} or less.`,
              })}
            </strong>
            <span className="text-ink-2">
              {plural(expiry, {
                one: "Lines are removed from the print inbox # day after they were added. Print them, or add them again later.",
                other: "Lines are removed from the print inbox # days after they were added. Print them, or add them again later.",
              })}
            </span>
          </div>
        </section>
      )}
      {removed && (
        <section role="status" aria-labelledby={doneId} className={`${PANEL} flex flex-wrap items-start gap-3`}>
          <span className="mt-1.5">
            <SeverityShape severity="info" />
          </span>
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <strong id={doneId}>{removedTitle}</strong>
            <span className="text-ink-2">{t`From the print inbox, ${when}.`}</span>
          </div>
          <Button
            className={SECONDARY_BUTTON}
            onPress={() => {
              const next = [...dismissed, removed.id];
              writeDismissed(next);
              setDismissed(next);
            }}
          >
            {t`Dismiss`}
          </Button>
        </section>
      )}
    </>
  );
}
