// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { useRelativeTime } from "../../shell/relativeTime";
import { LockIcon } from "../../shell/icons";
import { HINT } from "../settings/controls";
import { PANEL } from "../ui";
import { isDetailsUnsupported, type Fact, type ItemDetails } from "./details";
import { formatFact, lowerFirst, visibleFacts } from "./detailsFormat";

/** Values that are identifiers: set in the mono face so a 0 and an O, a 1 and an l tell apart. */
const MONO_KEYS: ReadonlySet<string> = new Set(["tag", "serial", "code", "barcode"]);

const TERM = "m-0 min-w-0 border-b border-line pt-[11px] pb-[9px] text-small text-ink-2 [overflow-wrap:anywhere] last-of-type:border-b-0";
const VALUE = "m-0 min-w-0 border-b border-line py-[9px] [overflow-wrap:anywhere] last-of-type:border-b-0";

/** The value of a row that is masked: dots, a "Hidden" pill and the one sentence on where an admin changes it. */
function MaskedValue({ appName }: { appName: string }) {
  const { t } = useLingui();
  return (
    <>
      <span className="inline-flex flex-wrap items-center gap-2">
        <span aria-hidden="true" className="tracking-[0.15em] text-ink-3">
          ••••••
        </span>
        <span className="inline-flex min-h-6 items-center gap-1.5 rounded-full border border-line-strong py-0.5 pr-2.5 pl-2 text-small font-bold text-ink-2">
          <LockIcon width={14} height={14} />
          {t`Hidden`}
        </span>
      </span>
      <br />
      <span className="text-small text-ink-2">{t`Person names are hidden for ${appName}. An admin can show them under Settings › Integrations › ${appName}.`}</span>
    </>
  );
}

function FactValue({ fact, locale }: { fact: Fact; locale: string }) {
  const text = formatFact(fact, locale);
  if (fact.kind === "badge") {
    return <span className="inline-flex min-h-6 items-center rounded-full bg-info-soft px-2.5 text-small font-bold text-link">{text}</span>;
  }
  if (MONO_KEYS.has(fact.key)) return <code>{text}</code>;
  return <>{text}</>;
}

/**
 * "Details from <app>" on the item page: the fixed facts of the integration (#244), from what the hub sent. Money, dates
 * and numbers are formatted here from their typed values in the viewer's language. A fact without a value has no row, a
 * restricted one has a masked row. The panel is below the print controls on a phone, so it never pushes them down, and a
 * failure here says so calmly: printing does not depend on it.
 */
export function DetailsPanel({ appName, query, className = "" }: { appName: string; query: UseQueryResult<ItemDetails>; className?: string }) {
  const { t, i18n } = useLingui();
  const fresh = useRelativeTime(query.dataUpdatedAt ? new Date(query.dataUpdatedAt).toISOString() : "");
  // An integration without details has no panel; a query that is switched off never asked.
  if (isDetailsUnsupported(query.error) || (query.isPending && !query.isFetching)) return null;
  // The name is the page's heading already; a row that repeats it adds nothing.
  const title = query.data?.title;
  const rows = visibleFacts(query.data?.fields ?? [], query.data?.restricted ?? []).filter(({ fact }) => !(fact.key === "name" && fact.value === title));
  return (
    <section aria-labelledby="details-h" className={`${PANEL} flex flex-col gap-2 ${className}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="details-h" className="text-section font-bold">
          {t`Details from ${appName}`}
        </h2>
        {query.data && fresh.text ? (
          <span title={fresh.full} className={HINT}>
            {t`Fresh from ${appName}, ${lowerFirst(fresh.text, i18n.locale)}`}
          </span>
        ) : null}
      </div>
      {query.isPending ? <p role="status" className={`${HINT} m-0`}>{t`Loading…`}</p> : null}
      {query.isError ? (
        <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <p className={`${HINT} m-0`}>{t`The details could not be loaded from ${appName}. Printing is not affected.`}</p>
          <Button className="min-h-11 text-link underline underline-offset-2" onPress={() => void query.refetch()}>
            {t`Try again`}
          </Button>
        </div>
      ) : null}
      {rows.length > 0 ? (
        <dl className="m-0 grid grid-cols-[7.5rem_minmax(0,1fr)] sm:grid-cols-[10rem_minmax(0,1fr)]">
          {rows.map(({ fact, masked }) => (
            <FactRow key={fact.key} label={fact.label}>
              {masked ? <MaskedValue appName={appName} /> : <FactValue fact={fact} locale={i18n.locale} />}
            </FactRow>
          ))}
        </dl>
      ) : null}
    </section>
  );
}

function FactRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className={TERM}>{label}</dt>
      <dd className={VALUE}>{children}</dd>
    </>
  );
}
