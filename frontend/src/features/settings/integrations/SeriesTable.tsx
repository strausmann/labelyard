// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import type { Connection, SeriesRow } from "../../asn/api";
import { SECONDARY_BUTTON } from "../../ui";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/**
 * The columns of a wide row: name, marker, range, digits, "Looks like", the two actions. A narrow row is a card with a label per
 * value. Every row is a grid of its own, so no track before "Looks like" may take its size from its content (`minmax(0, …fr)`,
 * fixed widths): otherwise the columns of one row would not stand under the headings of another. From 1280 on the last two
 * do: "Looks like" starts at the same place in every row and the actions end at the row's edge, so a long text takes room
 * from the actions of its own row only, which then stand one above the other.
 */
const WIDE =
  "md:grid md:grid-cols-[minmax(5rem,1.2fr)_minmax(3.5rem,0.6fr)_minmax(8rem,1.2fr)_3rem_minmax(8rem,2fr)_8rem] md:items-center md:gap-x-2 md:px-2 xl:grid-cols-[6rem_3.5rem_7.75rem_2.75rem_minmax(max-content,1fr)_minmax(min-content,max-content)]";

/** One value of a row: on a phone its label stands before it (decoration, the column header says it for a screen reader). */
function Cell({ label, children, numeric }: { label: string; children: ReactNode; numeric?: boolean }) {
  return (
    <div role="cell" className={`flex min-w-0 items-baseline justify-between gap-3 max-md:py-0.5 ${numeric ? "md:justify-end" : ""}`}>
      <span aria-hidden="true" className="shrink-0 text-small font-bold text-ink-2 md:hidden">
        {label}
      </span>
      <span className="min-w-0 text-right [overflow-wrap:anywhere] md:pr-2 md:text-left">{children}</span>
    </div>
  );
}

/**
 * The series of one connection: name, marker, range, digits and the text the 107th label would carry. "Looks like" is the
 * hub's own `example`: the page holds no copy of the label format. Many series scroll inside their panel, not the page.
 */
export function SeriesTable({
  connection,
  rows,
  onEdit,
  onDelete,
}: {
  connection: Connection;
  rows: readonly SeriesRow[];
  onEdit: (row: SeriesRow) => void;
  onDelete: (row: SeriesRow) => void;
}) {
  const { t, i18n } = useLingui();
  const header = "px-3 py-2 text-small font-bold text-ink-2";
  return (
    <div role="table" aria-label={t`Series of ${connection.name}`} className="max-h-[28rem] overflow-y-auto overscroll-contain rounded-r2 border border-line">
      <div role="rowgroup" className="max-md:sr-only">
        <div role="row" className={`${WIDE} border-b border-line bg-sunken ${header}`}>
          <span role="columnheader">{t`Name`}</span>
          <span role="columnheader">{t`Marker`}</span>
          <span role="columnheader">{t`Range`}</span>
          <span role="columnheader" className="md:text-right">
            {t`Digits`}
          </span>
          <span role="columnheader">{t`Looks like`}</span>
          <span role="columnheader" className="sr-only">
            {t`Actions`}
          </span>
        </div>
      </div>
      <div role="rowgroup" className="divide-y divide-line">
        {rows.map((row) => (
          <div key={row.id} role="row" className={`flex flex-col gap-1 px-3 py-3 ${WIDE}`}>
            <Cell label={t`Name`}>
              <b>{row.name}</b>
            </Cell>
            <Cell label={t`Marker`}>{row.marker === "" ? <span className="text-ink-2">{t`none`}</span> : <code className="font-mono">{row.marker}</code>}</Cell>
            <Cell label={t`Range`}>
              <span className="font-mono md:whitespace-nowrap">
                {i18n.number(row.range_from)}–{i18n.number(row.range_to)}
              </span>
            </Cell>
            <Cell label={t`Digits`} numeric>
              {i18n.number(row.padding)}
            </Cell>
            <Cell label={t`Looks like`}>
              {/* From 1280 on the column holds the longest usual text (a prefix of 3, a marker of 8 letters, 10 digits) on ONE line; below that
                  a text that is wider than its column wraps inside it and never runs into the buttons. */}
              <code className="font-mono md:text-small md:[overflow-wrap:anywhere] xl:whitespace-nowrap">{row.example}</code>
            </Cell>
            {/* The two actions share a line where their words fit; German ones are wider and stand one above the other, never
                running into "Looks like". */}
            <div role="cell" className="flex flex-wrap items-center gap-x-2 max-md:pt-2 md:justify-end">
              <Button aria-label={t`Edit ${row.name}`} onPress={() => onEdit(row)} className={SECONDARY_BUTTON}>
                {t`Edit`}
              </Button>
              <Button aria-label={t`Delete ${row.name}`} onPress={() => onDelete(row)} className={`press inline-flex min-h-11 items-center px-2 text-small font-bold text-link underline underline-offset-2 ${FOCUS}`}>
                {t`Delete`}
              </Button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
