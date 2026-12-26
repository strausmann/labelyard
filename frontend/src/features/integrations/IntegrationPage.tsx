// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n, type MessageDescriptor } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import { useLingui as useMacroLingui } from "@lingui/react/macro";
import { getRouteApi, Link, useNavigate } from "@tanstack/react-router";
import { useCallback, useState } from "react";
import { Button } from "react-aria-components";
import { NotFoundPage } from "../../pages/placeholders";
import { StatusBadge } from "../../shell/StatusBadge";
import { defaultContentTypeFor, useAppName, useLookupAppGate, useUsesServerDefaults } from "../lookup/apps";
import { GateNotice } from "../lookup/GateNotice";
import { useInboxErrorText } from "../inbox/errors";
import { useCart, type LookupApp } from "../lookup/cart";
import { useRecent, type RecentItem, type RecentKind } from "../lookup/recent";
import { shownId } from "../lookup/shownId";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING, SECTION_WIDTH } from "../ui";
import { useIntegrationStates, useIsAdmin } from "./api";
import { IntegrationSearch } from "./IntegrationSearch";
import { ItemList } from "./ItemList";
import { useKnownBase } from "./useKnownBase";
import { linkHost } from "../archive/search";

const integrationRoute = getRouteApi("/integrations/$app");

export function IntegrationPage() {
  const { app } = integrationRoute.useParams();
  const { q, exact } = integrationRoute.useSearch();
  const gate = useLookupAppGate();
  if (gate.status !== "ready") return <GateNotice status={gate.status} retry={gate.retry} />;
  return gate.isLookupApp(app) ? <Start key={app} app={app} query={q} exact={exact ?? false} /> : <NotFoundPage />;
}

/** The line under the search field: what the field takes besides a name, in the app's words. */
const HINT = {
  snipeit: msg`Type at least 2 characters. An asset tag, number or label link opens that item directly.`,
  grocy: msg`Type at least 2 characters. A product ID or barcode opens that item directly.`,
  spoolman: msg`Type at least 2 characters. A spool ID opens that spool directly.`,
  kept: msg`Type at least 2 characters. A short ID such as 7KQ-4MZ or a label link opens that item directly.`,
};
const SCAN_LABEL = { snipeit: msg`Scan`, grocy: msg`Scan barcode`, spoolman: msg`Scan`, kept: msg`Scan` };
const KIND_LABEL: Record<RecentKind, ReturnType<typeof msg>> = {
  asset: msg`Asset`,
  location: msg`Location`,
  product: msg`Product`,
  spool: msg`Spool`,
  item: msg`Item`,
};

function ago(at: number, now: number): string {
  const seconds = Math.max(0, Math.round((now - at) / 1000));
  if (seconds < 45) return i18n._(msg`just now`);
  const rtf = new Intl.RelativeTimeFormat(i18n.locale, { numeric: "auto" });
  if (seconds < 3600) return rtf.format(-Math.max(1, Math.floor(seconds / 60)), "minute");
  if (seconds < 86400) return rtf.format(-Math.floor(seconds / 3600), "hour");
  return rtf.format(-Math.floor(seconds / 86400), "day");
}

/** The words the build has for `app`; an app it does not know yet (only `/info` names it) gets generic ones. */
const wordsOf = (table: Partial<Record<string, MessageDescriptor>>, app: string): string | undefined => {
  const found = table[app];
  return found ? i18n._(found) : undefined;
};

function Start({ app, query, exact }: { app: LookupApp; query: string | undefined; exact: boolean }) {
  const { t } = useMacroLingui();
  const navigate = useNavigate();
  // The list's filter lives in the address like the filters of the other lists: replaced, no history entry per key.
  const onQuery = useCallback(
    (q: string | undefined) => void navigate({ to: "/integrations/$app", params: { app }, search: { q }, replace: true, resetScroll: false }),
    [navigate, app],
  );
  const [jump, setJump] = useState<{ text: string; n: number }>();
  const showAll = useCallback((text: string) => setJump((last) => ({ text, n: (last?.n ?? 0) + 1 })), []);
  const appName = useAppName()(app);
  const admin = useIsAdmin();
  const state = useIntegrationStates().find((i) => i.app === app);
  const configured = state?.configured ?? false;
  const base = useKnownBase(app);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <p className="text-small text-ink-3">
          {t`Integrations`} <span aria-hidden="true">›</span> {appName}
        </p>
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-title font-bold">{appName}</h1>
          <StatusBadge state={configured ? "ok" : "idle"} label={configured ? t`Configured` : t`Not set up`} />
          {configured && base && (
            <>
              <a href={base} target="_blank" rel="noopener noreferrer" className={SECONDARY_BUTTON}>
                {t`Open ${appName}`}&nbsp;<span aria-hidden="true">↗</span>
              </a>
              {linkHost(base) ? <span className="font-mono text-small text-ink-2 [overflow-wrap:anywhere]">{linkHost(base)}</span> : null}
            </>
          )}
        </header>
      </div>

      {configured ? (
        <>
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
            <section className={`${PANEL} flex flex-col gap-4`}>
              {/* An app with a list takes `q` there; one without takes it into this field. */}
              <IntegrationSearch
                key={state?.searchable ? "" : (query ?? "")}
                app={app}
                searchable={state?.searchable ?? false}
                {...(state?.searchable
                  ? { onShowAll: showAll, focusOnArrival: query === undefined, ...(wordsOf(HINT, app) ? { hint: wordsOf(HINT, app)! } : {}) }
                  : query
                    ? { initialQuery: query }
                    : {})}
              />
              <div>
                <Link to="/scan" className={`${SECONDARY_BUTTON} w-full sm:w-auto`}>
                  {wordsOf(SCAN_LABEL, app) ?? t`Scan`}
                </Link>
              </div>
            </section>
            <Recent app={app} />
          </div>
          {state?.searchable ? <ItemList app={app} q={query} exact={exact} onQuery={onQuery} jump={jump} /> : null}
        </>
      ) : (
        <section className={`${PANEL} flex flex-col items-start gap-3 ${SECTION_WIDTH}`}>
          <p>{t`${appName} is not set up yet, so there is nothing to look up.`}</p>
          {admin ? (
            <Link to="/settings/integrations/$app/$tab" params={{ app, tab: "connection" }} className="text-link underline underline-offset-2">
              {t`Set up ${appName}`}
            </Link>
          ) : (
            <p className="text-ink-2">{t`Ask an admin to set it up.`}</p>
          )}
        </section>
      )}
    </div>
  );
}

function Recent({ app }: { app: LookupApp }) {
  const { t } = useMacroLingui();
  const { _ } = useLingui();
  const items = useRecent(app);
  const cart = useCart();
  const serverDefaults = useUsesServerDefaults();
  const [now] = useState(() => Date.now());
  const [added, setAdded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const errorText = useInboxErrorText();

  return (
    <section aria-labelledby="recent-h" className={`${PANEL} flex flex-col gap-3`}>
      <h2 id="recent-h" className={SECTION_HEADING}>{t`Recently opened`}</h2>
      {items.length === 0 ? (
        <p className="text-ink-2">{t`Nothing opened yet.`}</p>
      ) : (
        <ul aria-labelledby="recent-h" className="flex flex-col divide-y divide-line">
          {items.map((item) => (
            <RecentRow
              key={item.id}
              app={app}
              item={item}
              kind={_(KIND_LABEL[item.kind])}
              age={ago(item.at, now)}
              onPrint={() => {
                setError(null);
                setAdded(null);
                cart.add({ app, id: item.id, name: item.name, ...(serverDefaults(app) ? {} : { content_type: defaultContentTypeFor(app), copies: 1 }) }).then(
                  () => setAdded(item.name),
                  (failure: unknown) => setError(errorText(failure)),
                );
              }}
            />
          ))}
        </ul>
      )}
      {error !== null && <p role="alert" className="m-0 text-small font-bold text-bad">{error}</p>}
      <p role="status" className="min-h-5 text-small text-ink">
        {added !== null && t`Added to the print inbox: ${added} — open it with the print inbox button at the top`}
      </p>
      <p className="text-small text-ink-2">{t`Kept only in this browser. Print adds the label to the print inbox.`}</p>
    </section>
  );
}

function RecentRow({ app, item, kind, age, onPrint }: { app: LookupApp; item: RecentItem; kind: string; age: string; onPrint: () => void }) {
  const { t } = useMacroLingui();
  return (
    <li className="grid grid-cols-[minmax(0,5.5rem)_minmax(0,1fr)_auto] items-center gap-3 py-3 first:pt-0">
      {shownId(app, item.id) === null ? <span /> : <code className="truncate text-code" title={item.id}>{item.id}</code>}
      <span className="flex min-w-0 flex-col">
        <Link to="/lookup/$app/$id" params={{ app, id: item.id }} className="truncate font-bold text-ink hover:underline">
          {item.name}
        </Link>
        <span className="truncate text-small text-ink-2">
          {kind} · {age}
        </span>
      </span>
      <Button
        aria-label={t`Print ${item.name}`}
        onPress={onPrint}
        className="press inline-flex h-11 min-w-11 items-center justify-center rounded-full border border-line-strong bg-surface px-3 text-small font-bold text-ink hover:bg-sunken data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
      >
        {t`Print`}
      </Button>
    </li>
  );
}
