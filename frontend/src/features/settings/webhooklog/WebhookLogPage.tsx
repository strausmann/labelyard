// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useQueries } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { RelativeTime } from "../../../shell/RelativeTime";
import { StatusBadge } from "../../../shell/StatusBadge";
import { SECONDARY_BUTTON } from "../../ui";
import { SelectField } from "../controls";
import { Breadcrumb } from "../rules/parts";
import { callKey, fetchCall, firstPage, NO_FILTER, useCallPage, type CallDetail, type CallFilter, type CallSummary } from "./api";
import { callTone, outcomeBadge, useLogWords } from "./words";

const DAY = 24 * 60 * 60_000;
type Range = "" | "day" | "week";
const sinceFor = (range: Range): string => (range === "day" ? new Date(Date.now() - DAY).toISOString() : range === "week" ? new Date(Date.now() - 7 * DAY).toISOString() : "");

const ROW_TONE = { bad: "border-l-4 border-l-bad bg-sunken", warn: "border-l-4 border-l-warn bg-sunken", none: "border-l-4 border-l-transparent" } as const;
const COLUMNS = "md:grid md:grid-cols-[9rem_minmax(0,1.2fr)_9rem_minmax(0,1.6fr)_4.5rem] md:items-start md:gap-x-4";

/** One cell: a label on a phone (the rows become labelled cards), a column on wide screens. */
function Cell({ label, children, className = "" }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={`flex min-w-0 items-baseline gap-3 py-0.5 md:block md:py-0 ${className}`}>
      <span className="w-16 shrink-0 text-small font-bold text-ink-2 md:hidden">{label}</span>
      <div className="min-w-0 flex-1 break-words">{children}</div>
    </div>
  );
}

function CallRow({ call, detail }: { call: CallSummary; detail: CallDetail | undefined }) {
  const { t } = useLingui();
  const words = useLogWords();
  return (
    <li data-tone={callTone(call.http_status)} className={`${COLUMNS} border-b border-line px-3 py-3 last:border-b-0 ${ROW_TONE[callTone(call.http_status)]}`}>
      <Cell label={t`When`}>
        <Link to="/settings/webhook-log/$call" params={{ call: call.id }} className="text-link underline underline-offset-2">
          <RelativeTime iso={call.received_at} />
        </Link>
      </Cell>
      <Cell label={t`Route`}>
        <span className="font-mono text-small font-bold">{call.route}</span>
        <span className="block text-small text-ink-2">{call.key_name ? t`key: ${call.key_name}` : t`no key`}</span>
      </Cell>
      <Cell label={t`Answer`}>
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-mono font-bold">{call.http_status}</span>
          <StatusBadge state={outcomeBadge(call.outcome)} label={words.outcome(call.outcome)} />
        </span>
      </Cell>
      <Cell label={t`Label now`}>{words.labelNow(call, detail)}</Cell>
      <Cell label={t`Time`} className="md:text-right">
        {t`${call.duration_ms} ms`}
      </Cell>
    </li>
  );
}

const RANGES: Range[] = ["", "day", "week"];

export function WebhookLogRoute() {
  const { t } = useLingui();
  const words = useLogWords();
  const [filter, setFilter] = useState<CallFilter>(NO_FILTER);
  const [range, setRange] = useState<Range>("");
  // The pages visited, newest last: "Older calls" follows the server's Link, "Newer calls" steps back.
  const [trail, setTrail] = useState<string[]>([]);
  const url = trail.at(-1) ?? firstPage(filter);
  const page = useCallPage(url);
  const rows = page.data?.rows ?? [];
  // "Label now" is joined live per call; only calls that made something need the detail.
  const details = useQueries({
    queries: rows.map((row) => ({ queryKey: callKey(row.id), queryFn: () => fetchCall(row.id), enabled: row.inbox_item_count + row.job_count > 0, staleTime: 5_000 })),
  });
  const detailOf = (index: number): CallDetail | undefined => details[index]?.data;

  const change = (next: Partial<CallFilter>, nextRange: Range = range) => {
    setFilter({ ...filter, ...next, since: sinceFor(nextRange) });
    setRange(nextRange);
    setTrail([]);
  };
  const rangeLabel = (r: Range) => (r === "day" ? t`Last 24 hours` : r === "week" ? t`Last 7 days` : t`Last 14 days`);
  const forbidden = page.error instanceof ApiError && page.error.status === 403;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Webhook log` }]} />
      <h2 className="text-title font-bold">{t`Webhook log`}</h2>
      <p className="max-w-prose text-ink-2">
        {t`Every call to a hub webhook, rejected ones too: when, from where, what it carried, what the hub did with it, and what became of the label. Kept 14 days or 2,000 calls. Keys and tokens are never stored.`}
      </p>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[repeat(3,minmax(0,12rem))_auto] lg:items-end">
        <SelectField
          label={t`Integration`}
          value={filter.integration}
          onChange={(v) => change({ integration: v })}
          options={[{ id: "", label: t`All` }, { id: "grocy", label: "Grocy" }, { id: "spoolman", label: "Spoolman" }]}
        />
        <SelectField
          label={t`Outcome`}
          value={filter.outcome}
          onChange={(v) => change({ outcome: v })}
          options={[{ id: "", label: t`All` }, ...["printed", "parked", "mixed", "duplicate", "skipped", "rejected", "refused", "accepted"].map((o) => ({ id: o, label: words.outcome(o) }))]}
        />
        <SelectField label={t`Time`} value={range} onChange={(v) => change({}, v as Range)} options={RANGES.map((r) => ({ id: r, label: rangeLabel(r) }))} />
        <Button
          onPress={() => {
            setFilter(NO_FILTER);
            setRange("");
            setTrail([]);
          }}
          className={SECONDARY_BUTTON}
        >
          {t`Reset`}
        </Button>
      </div>

      {forbidden ? (
        <p role="alert" className="font-bold">{t`The webhook log is for admins only.`}</p>
      ) : page.isPending ? (
        <p role="status">{t`Loading…`}</p>
      ) : page.isError ? (
        <p role="alert" className="font-bold text-bad">{t`The webhook log could not be loaded.`}</p>
      ) : rows.length === 0 ? (
        <p className="rounded-r3 border border-line bg-surface p-4 text-ink-2">{filter.integration || filter.outcome || range ? t`No call matches these filters.` : t`No calls recorded yet.`}</p>
      ) : (
        <div className="overflow-hidden rounded-r3 border border-line bg-surface">
          <div aria-hidden="true" className={`${COLUMNS} hidden border-b border-line border-l-4 border-l-transparent px-3 py-2 text-small font-bold text-ink-2`}>
            <span>{t`When`}</span>
            <span>{t`Route`}</span>
            <span>{t`Answer`}</span>
            <span>{t`Label now`}</span>
            <span className="text-right">{t`Time`}</span>
          </div>
          <ul aria-label={t`Recorded calls`}>
            {rows.map((row, index) => (
              <CallRow key={row.id} call={row} detail={detailOf(index)} />
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {trail.length > 0 ? (
          <Button onPress={() => setTrail(trail.slice(0, -1))} className={SECONDARY_BUTTON}>
            {t`Newer calls`}
          </Button>
        ) : null}
        {page.data?.next ? (
          <Button onPress={() => setTrail([...trail, page.data!.next!])} className={SECONDARY_BUTTON}>
            {t`Older calls`}
          </Button>
        ) : null}
      </div>
      <p className="text-small text-ink-2">{t`“Label now” is read live from the inbox or the job, so it is never out of date.`}</p>
    </div>
  );
}
