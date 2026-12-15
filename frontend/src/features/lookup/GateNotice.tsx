// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { SECONDARY_BUTTON } from "../ui";

/** What a page shows while `/info` (which says which apps have pages) is not known: loading, or a calm error. */
export function GateNotice({ status, retry }: { status: "pending" | "error"; retry: () => void }) {
  const { t } = useLingui();
  if (status === "pending") return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  return (
    <div className="flex flex-col items-start gap-3">
      <p role="alert" className="text-ink-2">{t`This page could not be loaded.`}</p>
      <button type="button" className={SECONDARY_BUTTON} onClick={retry}>
        {t`Try again`}
      </button>
    </div>
  );
}
