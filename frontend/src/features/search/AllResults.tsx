// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { useInfo } from "../../app/session";
import { useIsAdmin } from "../integrations/api";
import { AssetIcon, BoxIcon, DocumentIcon, InfoIcon, ProductIcon, SpoolIcon } from "../../shell/icons";
import { useInboxErrorText } from "../inbox/errors";
import { SearchHitRow } from "../integrations/SearchHitRow";
import { defaultContentTypeFor, useLookupApps, useUsesServerDefaults } from "../lookup/apps";
import { useCart, type LookupApp } from "../lookup/cart";
import { SECONDARY_BUTTON } from "../ui";
import { searchTextOf, useSearchAgain, useSearchAll, useSearchText, type AggregateSearch, type SearchGroup } from "./api";

type Hit = SearchGroup["hits"][number];
type Status = SearchGroup["status"];

const ICONS: Record<string, typeof AssetIcon> = { snipeit: AssetIcon, grocy: ProductIcon, spoolman: SpoolIcon, kept: BoxIcon };
const GROUP_HEAD = "flex items-center justify-between gap-3 bg-sunken px-3 py-2";
const BOX = "m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0";
const LINK_BUTTON =
  "press inline-flex min-h-11 items-center font-bold text-ink underline underline-offset-2 data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link";

/** "5" or "5+": a lower bound is never written as a number alone. */
const countOf = (n: number, more: boolean) => (more ? `${n}+` : String(n));

/** One row on screen, in the order the keys walk over them. */
interface Row {
  app: LookupApp;
  hit: Hit;
}
interface GroupView {
  group: SearchGroup;
  rows: Row[];
  /** What the integration still counts for this text once the exact match is taken out. */
  total: number;
}
interface Layout {
  exact: Row[];
  /** Integrations that answered and have something to show. */
  shown: GroupView[];
  /** Integrations that did not answer; `rows` are the hits they had delivered by then. */
  failed: GroupView[];
  answered: SearchGroup[];
  /** Everything on screen, exact matches first, then the groups in their order. */
  flat: Row[];
}

const EMPTY_LAYOUT: Layout = { exact: [], shown: [], failed: [], answered: [], flat: [] };

/** What the answer shows: the exact matches, then each group's rows; a hit shown as exact is never listed again in its group. */
function layoutOf(data: AggregateSearch, lookupApps: readonly string[]): Layout {
  const isApp = (app: string): app is LookupApp => lookupApps.includes(app);
  const exact: Row[] = data.exact.flatMap((e) => (isApp(e.app) ? [{ app: e.app, hit: e }] : []));
  const taken = new Set(data.exact.map((e) => `${e.app}\u0000${e.id}`));
  const view = (group: SearchGroup): GroupView => {
    const kept = group.hits.filter((h) => !taken.has(`${group.app}\u0000${h.id}`));
    const rows = isApp(group.app) ? kept.map((hit) => ({ app: group.app as LookupApp, hit })) : [];
    return { group, rows, total: Math.max(0, group.total - (group.hits.length - kept.length)) };
  };
  const answered = data.groups.filter((g) => g.status === "ok");
  const shown = answered.map(view).filter((g) => g.rows.length > 0 || g.total > 0);
  const failed = data.groups.filter((g) => g.status !== "ok").map(view);
  // With every integration failed nothing but the alert is on screen, so no partial hit is there for the keys either.
  const allFailed = data.groups.length > 0 && failed.length === data.groups.length;
  const byApp = new Map([...shown, ...(allFailed ? [] : failed)].map((g) => [g.group.app, g]));
  const flat = [...exact, ...data.groups.flatMap((g) => byApp.get(g.app)?.rows ?? [])];
  return { exact, shown, failed, answered, flat };
}

/** What `AllResults` tells its host about the hits on screen, so the field's arrow keys and Enter can walk over them. */
export interface HitsReport {
  items: { app: string; id: string }[];
  /** The hits belong to the text that is typed now (not an older text's, kept while the new answer is on its way). */
  fresh: boolean;
}
const NO_HITS: HitsReport = { items: [], fresh: false };

export interface AllResultsProps {
  /** What the person typed (not yet debounced). */
  query: string;
  /** A hit or "Show all" was followed: the search around this closes. */
  onNavigate?: () => void;
  /** The DOM-id prefix of the rows: the row `i` has the id `${idBase}-hit-${i}` (for `aria-activedescendant`). */
  idBase?: string;
  /** Which row the keys are on (-1: none); the host owns it, the field keeps the focus. */
  activeIndex?: number;
  onActive?: (index: number) => void;
  onHits?: (report: HitsReport) => void;
}

/** The DOM id of the row `index` under `idBase`. */
export const hitDomId = (idBase: string, index: number) => `${idBase}-hit-${index}`;

/**
 * The search across integrations: nothing for a text too short or when no integration can list its items; otherwise the
 * answer of `GET /lookup/search` as one group per integration.
 */
export function AllResults(props: AllResultsProps) {
  const asked = useSearchableCount();
  if (asked === 0 || searchTextOf(props.query) === null) return null;
  return <Answer {...props} integrations={asked} />;
}

/** How many integrations a search across integrations asks: the configured ones that can list their items. */
function useSearchableCount(): number {
  const { data: info } = useInfo();
  return (info?.integrations ?? []).filter((i) => i.configured && i.searchable).length;
}

/** Can the hub search across integrations at all? Without a searchable integration nothing here shows. */
export function useCanSearchAll(): boolean {
  return useSearchableCount() > 0;
}

/** What a group that did not answer says, in the integration's name. */
function useFailureWords(): (status: Status, name: string) => string {
  const { t } = useLingui();
  return (status, name) => {
    if (status === "timeout") return t`${name} did not answer in time.`;
    if (status === "unreachable") return t`${name} could not be reached.`;
    return t`${name} answered with an error.`;
  };
}

function Answer({ query, onNavigate, integrations, idBase, activeIndex = -1, onActive, onHits }: AllResultsProps & { integrations: number }) {
  const { t, i18n } = useLingui();
  const typed = searchTextOf(query) ?? "";
  const settled = useSearchText(query);
  const all = useSearchAll(query);
  const again = useSearchAgain(settled);
  const lookupApps = useLookupApps();
  const cart = useCart();
  const serverDefaults = useUsesServerDefaults();
  const errorText = useInboxErrorText();
  const [added, setAdded] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const [stillDown, setStillDown] = useState<{ text: string | null; app: string } | null>(null);
  const own = useId();
  const base = idBase ?? own;
  const data = all.data;
  const layout = data ? layoutOf(data, lookupApps) : EMPTY_LAYOUT;
  // The list on screen answers an older text while the new one is asked (or still resting): its counts, "Show all" and a
  // second ask would be about the wrong text.
  const waiting = all.isPlaceholderData || settled !== typed;
  // A request that failed outright is an answer too (no hits): the keys must not wait for it forever.
  const fresh = (data !== undefined || all.isError) && !waiting;

  // A new text starts clean: no retry error and no "still down" of the text before.
  const { reset } = again;
  useEffect(() => reset(), [settled, reset]);

  const signature = layout.flat.map((r) => `${r.app}:${r.hit.id}`).join(",");
  useEffect(() => {
    onHits?.({ items: layout.flat.map((r) => ({ app: r.app, id: r.hit.id })), fresh });
    // `signature` stands for the items.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, fresh, onHits]);
  useEffect(() => () => onHits?.(NO_HITS), [onHits]);

  const indexOf = new Map(layout.flat.map((r, index) => [`${r.app}\u0000${r.hit.id}`, index]));
  const add = (app: LookupApp, hit: { id: string; name: string }) => {
    setAdded(null);
    setAddError(null);
    cart.add({ app, id: hit.id, name: hit.name, ...(serverDefaults(app) ? {} : { content_type: defaultContentTypeFor(app), copies: 1 }) }).then(
      () => setAdded(hit.name),
      (failure: unknown) => setAddError(errorText(failure)),
    );
  };
  const item = (row: Row, exact = false, appName = "") => {
    const index = indexOf.get(`${row.app}\u0000${row.hit.id}`) ?? -1;
    return (
      <SearchHitRow
        key={`${row.app}-${row.hit.id}`}
        app={row.app}
        hit={row.hit}
        linkId={hitDomId(base, index)}
        active={index === activeIndex}
        onHover={() => onActive?.(index)}
        onAdd={() => add(row.app, row.hit)}
        {...(onNavigate ? { onOpen: onNavigate } : {})}
        {...(exact ? { source: { appName, exactLabel: t`Exact match` } } : {})}
      />
    );
  };
  const askAgain = (app: string) =>
    again.mutate(app, {
      onSuccess: (fresh) => {
        if (fresh.groups.find((g) => g.app === app)?.status !== "ok") setStillDown({ text: settled, app });
        else setStillDown(null);
      },
    });

  if (all.isError && !data) {
    return (
      <Frame summary={t`No integration answered`}>
        <Down retry={() => void all.refetch()} onNavigate={onNavigate} />
      </Frame>
    );
  }
  if (!data) {
    return (
      <Frame summary={plural(integrations, { one: "Searching # integration…", other: "Searching # integrations…" })} busy>
        {Array.from({ length: integrations }, (_, index) => (
          <div key={index} data-testid="all-results-placeholder" aria-hidden="true" className={`${BOX} p-3`}>
            <span className="flex items-center gap-3">
              <span className="size-14 shrink-0 rounded-md bg-sunken" />
              <span className="flex flex-1 flex-col gap-2">
                <span className="h-4 w-2/5 rounded bg-sunken" />
                <span className="h-3 w-3/5 rounded bg-sunken" />
              </span>
            </span>
          </div>
        ))}
      </Frame>
    );
  }

  const { exact, shown, failed, answered } = layout;
  const partialCount = failed.reduce((sum, g) => sum + g.rows.length, 0);
  // The hits a group had found before it timed out are on screen, so they count, as a lower bound.
  const total = shown.reduce((sum, g) => sum + g.total, 0) + partialCount;
  const more = shown.some((g) => g.group.more) || partialCount > 0;
  const allFailed = data.groups.length > 0 && failed.length === data.groups.length;
  const exactCount = exact.length;
  const known = data.groups.length;
  const got = answered.length;
  const n = countOf(total, more);
  const results = total === 1 && !more ? t`${n} result` : t`${n} results`;

  let summary: string;
  if (allFailed) summary = t`No integration answered`;
  else if (exactCount > 0) {
    const exactText = plural(exactCount, { one: "# exact match", other: "# exact matches" });
    const moreText = total === 1 && !more ? t`${n} more result` : t`${n} more results`;
    summary = total > 0 ? t`${exactText} · ${moreText}` : exactText;
  } else if (total === 0) {
    summary = failed.length > 0 ? t`No results in ${got} of ${known} integrations` : t`No results in ${known} integrations`;
  } else if (failed.length > 0) {
    summary = t`${results} in ${got} of ${known} integrations`;
  } else {
    // Every integration answered: the ones with something to show, not the ones asked.
    const withHits = shown.length;
    summary = plural(withHits, {
      one: `${results} in # integration · each result shows what you need to tell it apart`,
      other: `${results} in # integrations · each result shows what you need to tell it apart`,
    });
  }
  const names = new Intl.ListFormat(i18n.locale,{ style: "long", type: "conjunction" }).format(data.groups.map((g) => g.display_name));

  return (
    <Frame summary={summary} dim={waiting}>
      {allFailed ? <Down retry={() => void all.refetch()} onNavigate={onNavigate} /> : null}
      {!allFailed
        ? failed.map(({ group }) => (
            <Notice
              key={group.app}
              group={group}
              others={known > failed.length}
              waiting={waiting}
              pending={again.isPending && again.variables === group.app}
              still={stillDown?.app === group.app && stillDown.text === settled}
              onAgain={() => askAgain(group.app)}
            />
          ))
        : null}
      {again.isError ? <p role="alert" className="m-0 text-small font-bold text-bad">{t`It did not work this time. Try again in a moment.`}</p> : null}
      {exactCount > 0 ? (
        <section aria-label={t`Exact match`} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
          <div className={GROUP_HEAD}>
            <h3 className="m-0 text-base font-bold">{t`Exact match`}</h3>
            <span className="text-small text-ink-2">{t`ranked first`}</span>
          </div>
          <ul className="m-0 flex list-none flex-col p-0">{exact.map((row) => item(row, true, data.groups.find((g) => g.app === row.app)?.display_name ?? row.app))}</ul>
        </section>
      ) : null}
      {data.groups.map((g) => {
        const Icon = ICONS[g.app] ?? DocumentIcon;
        const head = (right: string) => (
          <div className={GROUP_HEAD}>
            <h3 className="m-0 flex items-center gap-2 text-base font-bold">
              <Icon width={18} height={18} aria-hidden="true" />
              {g.display_name}
            </h3>
            <span className="text-small text-ink-2">{right}</span>
          </div>
        );
        if (g.status !== "ok") {
          if (allFailed) return null;
          const rows = failed.find((f) => f.group.app === g.app)?.rows ?? [];
          return (
            <section key={g.app} aria-label={g.display_name} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
              {head(rows.length > 0 ? t`partial` : t`no answer`)}
              {rows.length > 0 ? (
                <>
                  <ul className="m-0 flex list-none flex-col p-0">{rows.map((row) => item(row))}</ul>
                  <p className="m-0 border-t border-line px-3 py-3 text-small text-ink-2">{t`Only the hits found so far are shown. This is not everything.`}</p>
                </>
              ) : (
                <p className="m-0 px-3 py-3 text-small text-ink-2">{t`Not searched this time. This is not “no results”.`}</p>
              )}
            </section>
          );
        }
        const view = shown.find((s) => s.group.app === g.app);
        if (!view) return null;
        const count = countOf(view.total, g.more);
        const label = t`Show all ${count}`;
        return (
          <section key={g.app} aria-label={g.display_name} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
            {head(view.total === 1 && !g.more ? t`${count} result` : t`${count} results`)}
            <ul className="m-0 flex list-none flex-col p-0">{view.rows.map((row) => item(row))}</ul>
            {view.total > view.rows.length || g.more ? (
              <div className="border-t border-line px-3 py-2">
                {waiting ? (
                  <span aria-disabled="true" className="inline-flex min-h-11 items-center text-ink-3">
                    {label}
                  </span>
                ) : (
                  <Link to="/integrations/$app" params={{ app: g.app }} search={{ q: typed, ...(data.exact.some((e) => e.app === g.app) ? { exact: true } : {}) }} onClick={onNavigate} className="inline-flex min-h-11 items-center text-link underline underline-offset-2">
                    {label}
                  </Link>
                )}
              </div>
            ) : null}
          </section>
        );
      })}
      {got === known && total === 0 && exactCount === 0 ? (
        <div aria-live="polite" className="flex flex-col gap-2 rounded-r3 bg-sunken p-4">
          <h3 className="m-0 text-section font-bold">{t`No results for “${typed}”`}</h3>
          <p className="m-0 text-ink-2">{t`Nothing in ${names}. Try fewer letters, a model or an asset tag.`}</p>
        </div>
      ) : null}
      {addError !== null ? <p role="alert" className="m-0 font-bold text-bad">{addError}</p> : null}
      <div aria-live="polite" className="text-small text-ink">
        {added !== null ? (
          <p className="m-0">
            {t`Added ${added} to the print inbox.`}{" "}
            <Link to="/inbox" onClick={onNavigate} className="text-link underline underline-offset-2">
              {t`Open the print inbox`}
            </Link>
          </p>
        ) : null}
      </div>
    </Frame>
  );
}

function Frame({ summary, busy = false, dim = false, children }: { summary: string; busy?: boolean; dim?: boolean; children?: ReactNode }) {
  return (
    <div aria-busy={busy || undefined} className={`flex flex-col gap-3 p-2 ${dim ? "opacity-60" : ""}`}>
      <p data-testid="all-results-summary" role="status" className="m-0 px-1 text-small text-ink-2">
        {summary}
      </p>
      {children}
    </div>
  );
}

function Notice({ group, others, waiting, pending, still, onAgain }: { group: SearchGroup; others: boolean; waiting: boolean; pending: boolean; still: boolean; onAgain: () => void }) {
  const { t } = useLingui();
  const words = useFailureWords();
  const name = group.display_name;
  return (
    <div role="note" className="flex gap-3 rounded-r2 bg-info-soft p-3 text-small">
      <InfoIcon width={18} height={18} aria-hidden="true" className="mt-0.5 shrink-0 text-link" />
      <div className="flex min-w-0 flex-col items-start gap-1">
        <strong>{words(group.status, name)}</strong>
        <span>{others ? t`The other integrations are shown.` : t`Nothing was searched this time.`}</span>
        {still ? <span role="status" className="font-bold">{t`Still no answer from ${name}. Try again in a moment.`}</span> : null}
        <Button onPress={onAgain} isDisabled={pending || waiting} className={LINK_BUTTON}>
          {t`Search ${name} again`}
        </Button>
      </div>
    </div>
  );
}

function Down({ retry, onNavigate }: { retry: () => void; onNavigate: (() => void) | undefined }) {
  const { t } = useLingui();
  const admin = useIsAdmin();
  return (
    <div role="alert" className="flex flex-col items-start gap-2 rounded-r2 border border-warn bg-accent-soft p-3">
      <strong>{t`No integration answered.`}</strong>
      <span>{t`Nothing was searched this time. The hub may have lost its network, or the integrations are not set up.`}</span>
      <span className="flex flex-wrap items-center gap-3">
        <Button onPress={retry} className={SECONDARY_BUTTON}>
          {t`Search again`}
        </Button>
        {admin ? (
          <Link to="/settings/integrations" onClick={onNavigate} className="inline-flex min-h-11 items-center text-link underline underline-offset-2">
            {t`Open Settings › Integrations`}
          </Link>
        ) : (
          <span>{t`Ask an admin to check the integrations.`}</span>
        )}
      </span>
    </div>
  );
}
