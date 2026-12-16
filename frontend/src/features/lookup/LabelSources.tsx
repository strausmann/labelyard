// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { PANEL } from "../ui";
import type { LabelSource } from "./api";

/**
 * Where each part of an integration's label comes from, and what it holds for this item (mockup P4-6), so a person can
 * check a label without opening the app. The hub names the parts and gives the values (`extra.label_defaults.sources`);
 * this only gives each a translated name. It holds no rule of what a line contains.
 */
export function LabelSources({ sources, note, appName }: { sources: LabelSource[]; note: string | null; appName: string }) {
  const { t } = useLingui();
  const part = (line: string): string => {
    switch (line) {
      case "qr":
        return t`QR code`;
      case "line_1":
        return t`Line 1 (large)`;
      case "line_2":
        return t`Line 2 (medium)`;
      case "line_3":
        return t`Line 3 (small)`;
      default:
        return line;
    }
  };
  const origin = (source: string): string => {
    switch (source) {
      case "address":
        return t`The link ${appName} opens`;
      case "name":
        return t`Name`;
      case "brand_model":
        return t`Brand and model`;
      case "place_path":
        return t`Path of the place`;
      case "in_place":
        return t`Where it is`;
      case "code":
        return t`Short ID`;
      default:
        return source;
    }
  };
  return (
    <section aria-labelledby="sources-h" className={`${PANEL} flex flex-col gap-3 lg:col-span-2`}>
      <h2 id="sources-h" className="text-section font-bold">{t`Where each line comes from`}</h2>
      <dl className="m-0 grid gap-x-4 gap-y-3 sm:grid-cols-[9rem_minmax(0,1fr)]">
        {sources.map((row) => (
          <div key={row.line} className="contents">
            <dt className="font-bold">{part(row.line)}</dt>
            <dd className="m-0 flex min-w-0 flex-col gap-0.5">
              <span>{origin(row.source)}</span>
              {row.value ? <code className="text-small text-ink-2 [overflow-wrap:anywhere]">{row.value}</code> : null}
            </dd>
          </div>
        ))}
      </dl>
      {note === "place_left_off" && (
        <p role="note" className="m-0 rounded-r2 bg-sunken p-3 text-small">
          <strong>{t`The place is left off on purpose.`}</strong> {t`Boxes move. The QR code always opens the current place in ${appName}.`}
        </p>
      )}
      <p role="note" className="m-0 rounded-r2 bg-sunken p-3 text-small">
        <strong>{t`${appName} is read-only.`}</strong> {t`The hub reads ${appName}'s data and prints the label. It changes nothing in ${appName}.`}
      </p>
    </section>
  );
}
