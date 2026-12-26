// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { Button } from "react-aria-components";
import { StatusBadge } from "../../shell/StatusBadge";
import { useIsAdmin } from "../integrations/api";
import { SECONDARY_BUTTON } from "../ui";
import { usePrefixCheck, type PrefixCheck } from "./api";
import type { SeriesEntry } from "./entries";
import { useAsnErrorText } from "./errors";
import { LINK, useAgo } from "./parts";
import { labelText } from "./text";

/** The prefix check of the chosen connection, and what it asks of the job: nothing, a confirmation, or a stop. */
export function usePrefixState(connection: string | null) {
  const query = usePrefixCheck(connection);
  const check: PrefixCheck | null = query.data ?? null;
  return {
    query,
    check,
    state: check?.state ?? null,
    /** Paperless does not tell its prefix and nobody confirmed the connection's: the first print asks first. */
    needsConfirmation: check?.state === "cannot_be_checked" && !check.confirmed,
  };
}

export type PrefixState = ReturnType<typeof usePrefixState>;

/**
 * "Format" and "Paperless prefix": what a label looks like and whether Paperless will read it. Prefix, marker and padding are
 * read-only here; they are changed in Settings. Every state is a shape and a word.
 */
export function PrefixRows({ entry, state, onConfirm }: { entry: SeriesEntry; state: PrefixState; onConfirm: () => void }) {
  const { t } = useLingui();
  const admin = useIsAdmin();
  const errorText = useAsnErrorText();
  const { check, query } = state;
  const ago = useAgo(check?.checked_at ?? null);
  const { series, head } = entry;
  const example = labelText(head, series.padding, series.range_from);
  const digits = series.padding;

  let badge: React.ReactNode;
  if (check === null) {
    badge = query.isError ? (
      <>
        <StatusBadge state="warn" label={t`The prefix was not checked`} />
        <span className="text-small text-ink-2">{errorText(query.error)}</span>
        <Button className={`${SECONDARY_BUTTON} h-9`} onPress={() => void query.refetch()}>
          {t`Check again`}
        </Button>
      </>
    ) : (
      <StatusBadge state="idle" label={t`Checking the prefix`} />
    );
  } else if (check.state === "match") {
    badge = (
      <>
        <StatusBadge state="ok" label={t`Matches Paperless`} />
        <span className="text-small text-ink-2">{t`checked ${ago}`}</span>
      </>
    );
  } else if (check.state === "mismatch") {
    const expected = check.expected;
    const configured = check.configured;
    badge = (
      <div className="flex flex-col gap-1">
        <StatusBadge state="bad" label={t`Does not match Paperless`} />
        <span className="text-small [overflow-wrap:anywhere]">
          {check.mismatch_kind === "not_writable"
            ? t`Paperless reads a prefix that Labelyard cannot print. Change the prefix in Paperless; it cannot be confirmed here.`
            : t`Paperless expects ${expected}, but the labels of this connection start with ${configured}. Change the prefix in the settings. Nothing can be printed until it matches.`}
        </span>
        <Button className={`${SECONDARY_BUTTON} h-9 self-start`} onPress={() => void query.refetch()}>
          {t`Check again`}
        </Button>
      </div>
    );
  } else if (check.confirmed) {
    badge = <StatusBadge state="ok" label={t`Confirmed`} />;
  } else {
    badge = (
      <>
        <StatusBadge state="warn" label={t`Cannot be checked`} />
        <Button className={`${SECONDARY_BUTTON} h-9`} onPress={onConfirm}>
          {t`Confirm the prefix…`}
        </Button>
      </>
    );
  }

  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-4 gap-y-3 text-small">
      <dt className="text-ink-2">{t`Format`}</dt>
      <dd className="m-0 [overflow-wrap:anywhere]">
        <code className="font-mono">{head}</code> {t`+ number, ${digits} digits`} (<code className="font-mono">{example}</code>){" "}
        {admin ? (
          <Link to="/settings/integrations/$app/$tab" params={{ app: "paperless", tab: "connection" }} className={LINK}>
            {t`Change in Settings`}
          </Link>
        ) : null}
      </dd>
      <dt className="text-ink-2">{t`Paperless prefix`}</dt>
      <dd className="m-0 flex flex-wrap items-center gap-x-3 gap-y-1">{badge}</dd>
    </dl>
  );
}
