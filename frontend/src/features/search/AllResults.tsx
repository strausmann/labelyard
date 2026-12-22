// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useId, useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { useInfo } from "../../app/session";
import { AssetIcon, BoxIcon, DocumentIcon, InfoIcon, ProductIcon, SpoolIcon } from "../../shell/icons";
import { useInboxErrorText } from "../inbox/errors";
import { SearchHitRow } from "../integrations/SearchHitRow";
import { defaultContentTypeFor, useUsesServerDefaults } from "../lookup/apps";
import { useCart, type LookupApp } from "../lookup/cart";
import { SECONDARY_BUTTON } from "../ui";
import { searchTextOf, useSearchAgain, useSearchAll, useSearchText, type AggregateSearch, type SearchGroup } from "./api";

type Hit = SearchGroup["hits"][number];

const ICONS: Record<string, typeof AssetIcon> = { snipeit: AssetIcon, grocy: ProductIcon, spoolman: SpoolIcon, kept: BoxIcon };
const GROUP_HEAD = "flex items-center justify-between gap-3 bg-sunken px-3 py-2";
const BOX = "m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0";

const isLookupApp = (app: string): app is LookupApp => ["snipeit", "grocy", "spoolman", "kept"].includes(app);

/** "5" or "5+": a lower bound is never written as a number alone. */
const countOf = (n: number, more: boolean) => (more ? `${n}+` : String(n));

export interface AllResultsProps {
  /** What the person typed (not yet debounced). */
  query: string;
  /** A hit or "Show all" was followed: the search around this closes. */
  onNavigate?: () => void;
}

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

/** Will `AllResults` show anything for this text? The box around it opens only then. */
export function useAllResultsVisible(query: string): boolean {
  return useSearchableCount() > 0 && searchTextOf(query) !== null;
}

function Answer({ query, onNavigate, integrations }: AllResultsProps & { integrations: number }) {
  const { t } = useLingui();
  const text = searchTextOf(query) ?? "";
  const all = useSearchAll(query);
  // The answer on screen belongs to the text that has rested: that is the one a second ask merges into.
  const again = useSearchAgain(useSearchText(query));
  const cart = useCart();
  const serverDefaults = useUsesServerDefaults();
  const errorText = useInboxErrorText();
  const [added, setAdded] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const id = useId();
  const data = all.data;

  const add = (app: LookupApp, hit: { id: string; name: string }) => {
    setAdded(null);
    setAddError(null);
    cart.add({ app, id: hit.id, name: hit.name, ...(serverDefaults(app) ? {} : { content_type: defaultContentTypeFor(app), copies: 1 }) }).then(
      () => setAdded(hit.name),
      (failure: unknown) => setAddError(errorText(failure)),
    );
  };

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

  const exactKeys = new Set(data.exact.map((e) => `${e.app}\u0000${e.id}`));
  const failed = data.groups.filter((g) => g.status !== "ok");
  const answered = data.groups.filter((g) => g.status === "ok");
  // A hit shown as the exact match is never listed again in its group.
  const shown = answered
    .map((g) => {
      const hits = g.hits.filter((h) => !exactKeys.has(`${g.app}\u0000${h.id}`));
      return { group: g, hits, total: Math.max(0, g.total - (g.hits.length - hits.length)) };
    })
    .filter((g) => g.hits.length > 0 || g.total > 0);
  const total = shown.reduce((sum, g) => sum + g.total, 0);
  const more = shown.some((g) => g.group.more);
  const allFailed = data.groups.length > 0 && failed.length === data.groups.length;
  const exactCount = data.exact.length;

  const n = countOf(total, more);
  const results = total === 1 && !more ? t`${n} result` : t`${n} results`;
  const known = data.groups.length;
  let summary: string;
  if (allFailed) summary = t`No integration answered`;
  else if (exactCount > 0) {
    const exactText = plural(exactCount, { one: "# exact match", other: "# exact matches" });
    const moreText = total === 1 && !more ? t`${n} more result` : t`${n} more results`;
    summary = total > 0 ? t`${exactText} · ${moreText}` : exactText;
  } else if (total === 0) {
    const got = answered.length;
    summary = failed.length > 0 ? t`No results in ${got} of ${known} integrations` : t`No results in ${known} integrations`;
  } else if (failed.length > 0) {
    const got = answered.length;
    summary = t`${results} in ${got} of ${known} integrations`;
  } else {
    summary = plural(known, { one: `${results} in # integration`, other: `${results} in # integrations` });
  }

  const names = namesOf(data.groups);
  return (
    <Frame summary={summary} dim={all.isPlaceholderData}>
      {allFailed ? <Down retry={() => void all.refetch()} onNavigate={onNavigate} /> : null}
      {!allFailed && failed.map((g) => <Notice key={g.app} group={g} others={data.groups.length > failed.length} pending={again.isPending && again.variables === g.app} onAgain={() => again.mutate(g.app)} />)}
      {again.isError ? <p role="alert" className="m-0 text-small font-bold text-bad">{t`It did not work this time. Try again in a moment.`}</p> : null}
      {exactCount > 0 ? (
        <section aria-label={t`Exact match`} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
          <div className={GROUP_HEAD}>
            <h3 className="m-0 text-base font-bold">{t`Exact match`}</h3>
            <span className="text-small text-ink-2">{t`ranked first`}</span>
          </div>
          <ul className="m-0 flex list-none flex-col p-0">
            {data.exact.map((hit) => (
              <HitItem key={`${hit.app}-${hit.id}`} app={hit.app} hit={hit} idBase={id} exact onNavigate={onNavigate} onAdd={add} nameOf={nameOf(data, hit.app)} />
            ))}
          </ul>
        </section>
      ) : null}
      {data.groups.map((g) => {
        if (g.status !== "ok") return allFailed ? null : <FailedGroup key={g.app} group={g} hits={g.hits.filter((h) => !exactKeys.has(`${g.app}\u0000${h.id}`))} idBase={id} onNavigate={onNavigate} onAdd={add} />;
        const row = shown.find((s) => s.group.app === g.app);
        if (!row) return null;
        const Icon = ICONS[g.app] ?? DocumentIcon;
        const count = countOf(row.total, g.more);
        return (
          <section key={g.app} aria-label={g.display_name} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
            <div className={GROUP_HEAD}>
              <h3 className="m-0 flex items-center gap-2 text-base font-bold">
                <Icon width={18} height={18} aria-hidden="true" />
                {g.display_name}
              </h3>
              <span className="text-small text-ink-2">{row.total === 1 && !g.more ? t`${count} result` : t`${count} results`}</span>
            </div>
            <ul className="m-0 flex list-none flex-col p-0">
              {row.hits.map((hit) => (
                <HitItem key={hit.id} app={g.app} hit={hit} idBase={id} onNavigate={onNavigate} onAdd={add} nameOf={g.display_name} />
              ))}
            </ul>
            {row.total > row.hits.length || g.more ? (
              <div className="border-t border-line px-3 py-2">
                <Link
                  to="/integrations/$app"
                  params={{ app: g.app }}
                  search={{ q: text }}
                  onClick={onNavigate}
                  className="inline-flex min-h-11 items-center text-link underline underline-offset-2"
                >
                  {t`Show all ${count}`}
                </Link>
              </div>
            ) : null}
          </section>
        );
      })}
      {answered.length === data.groups.length && total === 0 && exactCount === 0 ? (
        <div aria-live="polite" className="flex flex-col gap-2 rounded-r3 bg-sunken p-4">
          <h3 className="m-0 text-section font-bold">{t`No results for “${text}”`}</h3>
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

const nameOf = (data: AggregateSearch, app: string) => data.groups.find((g) => g.app === app)?.display_name ?? app;

/** "A", "A and B", "A, B and C": the names of the integrations that were asked. */
function namesOf(groups: SearchGroup[]): string {
  const names = groups.map((g) => g.display_name);
  return new Intl.ListFormat(undefined, { style: "long", type: "conjunction" }).format(names);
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

function HitItem({ app, hit, idBase, exact = false, onNavigate, onAdd, nameOf: appName }: { app: string; hit: Hit; idBase: string; exact?: boolean; onNavigate: (() => void) | undefined; onAdd: (app: LookupApp, hit: Hit) => void; nameOf: string }) {
  const { t } = useLingui();
  if (!isLookupApp(app)) return null;
  return (
    <SearchHitRow
      app={app}
      hit={hit}
      linkId={`${idBase}-${app}-${hit.id}`}
      active={false}
      focusable
      onHover={() => undefined}
      onAdd={() => onAdd(app, hit)}
      {...(onNavigate ? { onOpen: onNavigate } : {})}
      {...(exact ? { source: { appName, exactLabel: t`Exact match` } } : {})}
    />
  );
}

function Notice({ group, others, pending, onAgain }: { group: SearchGroup; others: boolean; pending: boolean; onAgain: () => void }) {
  const { t } = useLingui();
  const name = group.display_name;
  return (
    <div role="note" className="flex gap-3 rounded-r2 bg-info-soft p-3 text-small">
      <InfoIcon width={18} height={18} aria-hidden="true" className="mt-0.5 shrink-0 text-link" />
      <div className="flex min-w-0 flex-col items-start gap-1">
        <strong>{group.status === "timeout" ? t`${name} did not answer in time.` : group.status === "unreachable" ? t`${name} could not be reached.` : t`${name} answered with an error.`}</strong>
        <span>{others ? t`The other integrations are shown.` : t`Nothing was searched this time.`}</span>
        <Button onPress={onAgain} isDisabled={pending} className="press inline-flex min-h-11 items-center font-bold text-ink underline underline-offset-2 data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link">
          {t`Search ${name} again`}
        </Button>
      </div>
    </div>
  );
}

function FailedGroup({ group, hits, idBase, onNavigate, onAdd }: { group: SearchGroup; hits: Hit[]; idBase: string; onNavigate: (() => void) | undefined; onAdd: (app: LookupApp, hit: Hit) => void }) {
  const { t } = useLingui();
  const Icon = ICONS[group.app] ?? DocumentIcon;
  return (
    <section aria-label={group.display_name} className="flex flex-col overflow-hidden rounded-r3 border border-line bg-surface">
      <div className={GROUP_HEAD}>
        <h3 className="m-0 flex items-center gap-2 text-base font-bold">
          <Icon width={18} height={18} aria-hidden="true" />
          {group.display_name}
        </h3>
        <span className="text-small text-ink-2">{hits.length > 0 ? t`partial` : t`no answer`}</span>
      </div>
      {hits.length > 0 ? (
        <>
          <ul className="m-0 flex list-none flex-col p-0">
            {hits.map((hit) => (
              <HitItem key={hit.id} app={group.app} hit={hit} idBase={idBase} onNavigate={onNavigate} onAdd={onAdd} nameOf={group.display_name} />
            ))}
          </ul>
          <p className="m-0 border-t border-line px-3 py-3 text-small text-ink-2">{t`Only the hits found so far are shown. This is not everything.`}</p>
        </>
      ) : (
        <p className="m-0 px-3 py-3 text-small text-ink-2">{t`Not searched this time. This is not “no results”.`}</p>
      )}
    </section>
  );
}

function Down({ retry, onNavigate }: { retry: () => void; onNavigate: (() => void) | undefined }) {
  const { t } = useLingui();
  return (
    <div role="alert" className="flex flex-col items-start gap-2 rounded-r2 border border-warn bg-accent-soft p-3">
      <strong>{t`No integration answered.`}</strong>
      <span>{t`Nothing was searched this time. The hub may have lost its network, or the integrations are not set up.`}</span>
      <span className="flex flex-wrap items-center gap-3">
        <Button onPress={retry} className={SECONDARY_BUTTON}>
          {t`Search again`}
        </Button>
        <Link to="/settings/integrations" onClick={onNavigate} className="inline-flex min-h-11 items-center text-link underline underline-offset-2">
          {t`Open Settings › Integrations`}
        </Link>
      </span>
    </div>
  );
}
