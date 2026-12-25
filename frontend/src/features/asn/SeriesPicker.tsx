// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { RadioGroup } from "react-aria-components";
import { useIsAdmin } from "../integrations/api";
import { PANEL, SECTION_HEADING } from "../ui";
import { useAsnErrorText } from "./errors";
import type { Connection } from "./api";
import type { SeriesEntry } from "./entries";
import { Callout, LINK_LINE, RadioCard } from "./parts";
import { labelText, padded } from "./text";

/** More series than this scroll inside their panel. */
const MANY = 6;

/** "Add a series first": a connection without series cannot print, and Settings is where one is added. */
export function NoSeriesNote({ connections }: { connections: readonly Connection[] }) {
  const { t } = useLingui();
  const admin = useIsAdmin();
  return (
    <div className="flex flex-col gap-3">
      {connections.map((c) => (
        <Callout key={c.id} tone="info" title={t`Add a series first`}>
          <p>{t`${c.name} has no series yet, so nothing can be printed for it. A series gives the numbers a range of their own and, if you like, a marker.`}</p>
          {admin ? (
            <Link to="/settings/integrations/$app/$tab" params={{ app: "paperless", tab: "connection" }} className={LINK_LINE}>
              {t`Add a series in Settings`}
            </Link>
          ) : (
            <p className="text-ink-2">{t`Ask an admin to add one.`}</p>
          )}
        </Callout>
      ))}
    </div>
  );
}

function Detail({ entry }: { entry: SeriesEntry }) {
  const { t, i18n } = useLingui();
  const errorText = useAsnErrorText();
  const { series, summary, head } = entry;
  const from = i18n.number(series.range_from);
  const to = i18n.number(series.range_to);
  if (entry.down) return <span>{t`Numbers ${from}–${to} · Paperless did not answer`}</span>;
  if (entry.stalled) return <span>{t`Numbers ${from}–${to} · Still being read, this takes long`}</span>;
  if (entry.failure) return <span>{t`Numbers ${from}–${to} · ${errorText(entry.failure)}`}</span>;
  if (entry.connection.state === "checking" && !summary) return <span>{t`Numbers ${from}–${to} · Checking the connection`}</span>;
  if (!summary) return <span>{t`Numbers ${from}–${to} · Reading the numbers from Paperless`}</span>;
  const next = summary.next_free === null ? null : labelText(head, series.padding, summary.next_free);
  const gaps = summary.gaps ?? 0;
  const note =
    summary.exhausted === true
      ? t`Range used up: this series has no free number left`
      : gaps > 0
        ? plural(gaps, { one: "# free gap below the highest number", other: "# free gaps below the highest number" })
        : summary.highest !== null
          ? t`No gaps, continues after ${padded(summary.highest, series.padding)}`
          : t`No number of this range is used yet`;
  return (
    <>
      <span>
        {next === null ? t`Numbers ${from}–${to} · next free: none` : t`Numbers ${from}–${to} · next free`}
        {next === null ? null : (
          <>
            {" "}
            <code className="font-mono whitespace-nowrap">{next}</code>
          </>
        )}
      </span>
      <span className="block">{note}</span>
    </>
  );
}

/**
 * The first panel of the ASN job (mockup p4-07d): every series with its connection, range and next free number. A series
 * whose range is used up is shown but cannot be chosen, and says why. Everything comes from the typed summary.
 */
export function SeriesPicker({ entries, selected, onSelect, noSeries }: { entries: readonly SeriesEntry[]; selected: string | null; onSelect: (key: string) => void; noSeries: readonly Connection[] }) {
  const { t } = useLingui();
  const chosen = entries.find((e) => e.key === selected);
  return (
    <section aria-labelledby="asn-series-h" className={`${PANEL} flex flex-col gap-4`}>
      <h2 id="asn-series-h" className={SECTION_HEADING}>
        {t`Series`}
      </h2>
      <p className="text-small text-ink-2">
        {t`A series keeps its numbers apart, for example yours, shared ones and business ones. Each prints its own marker after the Paperless prefix and takes numbers only from its own range.`}
      </p>
      {entries.length > 0 ? (
        <RadioGroup
          aria-label={t`Series`}
          value={selected ?? ""}
          onChange={onSelect}
          // Thirty series would make the panel three screens long: past six the list scrolls inside the panel (the padding keeps the focus ring and the border of a card from being cut).
          className={`flex flex-col gap-2 ${entries.length > MANY ? "relative -mx-1 max-h-[28rem] overflow-y-auto overscroll-contain p-1 [&>*]:shrink-0" : ""}`}
        >
          {entries.map((entry) => (
            <RadioCard
              key={entry.key}
              value={entry.key}
              isDisabled={entry.summary?.exhausted === true}
              title={
                <>
                  {entry.series.name} <span className="text-small font-normal text-ink-2">· {entry.connection.name}</span>
                </>
              }
            >
              <Detail entry={entry} />
            </RadioCard>
          ))}
        </RadioGroup>
      ) : null}
      {noSeries.length > 0 ? <NoSeriesNote connections={noSeries} /> : null}
      {chosen ? (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
          <dt className="text-ink-2">{t`Label text`}</dt>
          <dd className="m-0 [overflow-wrap:anywhere]">
            <code className="font-mono whitespace-nowrap">{labelText(chosen.head, chosen.series.padding, chosen.summary?.next_free ?? chosen.series.range_from)}</code> <span className="text-ink-2">{t`prefix of the connection, marker and number`}</span>
          </dd>
          <dt className="text-ink-2">{t`Numbers`}</dt>
          <dd className="m-0 text-ink-2">{t`Free numbers are read from Paperless live and only inside this range.`}</dd>
        </dl>
      ) : null}
    </section>
  );
}
