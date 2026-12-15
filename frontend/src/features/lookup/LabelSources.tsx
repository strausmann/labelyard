// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { PANEL } from "../ui";
import type { LabelKind } from "./api";

/**
 * Where each line of an integration's label comes from (mockup P4-6), so a person can check a label without opening
 * the app. Only the explanation lives here: what a line holds is drawn by the server (the preview), and the values
 * shown are the ones the lookup answered.
 */
export function LabelSources({ kind, appName, name, address, code }: { kind: LabelKind; appName: string; name: string; address: string | null; code: string | null }) {
  const { t } = useLingui();
  const second =
    kind === "container"
      ? t`Brand and model. A leading “Box ” and a size in brackets are dropped.`
      : kind === "place"
        ? t`The path of the place.`
        : t`Where it is: “In ” and the place or box it sits in.`;
  const rows: { term: string; what: string; value: string | null }[] = [
    { term: t`QR code`, what: t`The address ${appName} prints itself: the web address, /l/ and the short code.`, value: address },
    { term: t`Line 1 (large)`, what: kind === "place" ? t`Name of the place.` : t`Name of the thing.`, value: name },
    { term: t`Line 2 (medium)`, what: second, value: null },
    { term: t`Line 3 (small)`, what: t`“${appName} ” and the printed short code.`, value: code },
  ];
  return (
    <section aria-labelledby="sources-h" className={`${PANEL} flex flex-col gap-3 lg:col-span-2`}>
      <h2 id="sources-h" className="text-section font-bold">{t`Where each line comes from`}</h2>
      <dl className="m-0 grid gap-x-4 gap-y-3 sm:grid-cols-[9rem_minmax(0,1fr)]">
        {rows.map((row) => (
          <div key={row.term} className="contents">
            <dt className="font-bold">{row.term}</dt>
            <dd className="m-0 flex min-w-0 flex-col gap-0.5">
              <span>{row.what}</span>
              {row.value ? <code className="text-small text-ink-2 [overflow-wrap:anywhere]">{row.value}</code> : null}
            </dd>
          </div>
        ))}
      </dl>
      <p role="note" className="m-0 rounded-r2 bg-sunken p-3 text-small">
        {kind === "container" ? (
          <>
            <strong>{t`The place is left off on purpose.`}</strong> {t`Boxes move. The QR code always opens the current place in ${appName}.`}
          </>
        ) : (
          <>
            <strong>{t`${appName} is read-only.`}</strong> {t`The hub reads ${appName}'s data and prints the label. It changes nothing in ${appName}.`}
          </>
        )}
      </p>
    </section>
  );
}
