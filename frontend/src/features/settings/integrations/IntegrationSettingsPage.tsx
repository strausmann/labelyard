// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui as useCoreLingui } from "@lingui/react";
import { Trans, useLingui } from "@lingui/react/macro";
import { getRouteApi, Link, Navigate } from "@tanstack/react-router";
import { NotFoundPage } from "../../../pages/placeholders";
import { RelativeTime } from "../../../shell/RelativeTime";
import { StatusBadge } from "../../../shell/StatusBadge";
import { SECONDARY_BUTTON } from "../../ui";
import { hasWorkPage, INTEGRATION_NAMES, isIntegrationApp } from "./apps";
import { useStateBadge } from "./stateBadge";
import { findTab, firstTab, INTEGRATION_TABS } from "./tabs";
import { useStatusOf } from "./useIntegrationStatus";

const tabRoute = getRouteApi("/settings/integrations/$app/$tab");
const appRoute = getRouteApi("/settings/integrations/$app");

const CRUMB_LINK = "text-link underline underline-offset-2";
const TAB_LINK =
  "press -mb-px inline-flex h-11 shrink-0 items-center whitespace-nowrap border-b-2 border-transparent px-4 font-bold text-ink-2 transition-colors duration-150 hover:text-ink data-[status=active]:border-accent data-[status=active]:text-ink focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link";

/** `/settings/integrations/$app`: opens the first tab of the integration; an app that does not exist is not found. */
export function IntegrationSettingsIndex() {
  const { app } = appRoute.useParams();
  if (!isIntegrationApp(app)) return <NotFoundPage />;
  return <Navigate to="/settings/integrations/$app/$tab" params={{ app, tab: firstTab(app) }} replace />;
}

/**
 * The settings page of one integration: breadcrumb, name, a link to its work page, the tab bar (only when there is more
 * than one tab) and the open tab. Each tab owns its form and its unsaved edits.
 */
export function IntegrationSettingsPage() {
  const { app, tab } = tabRoute.useParams();
  const { t } = useLingui();
  const { _ } = useCoreLingui();
  const status = useStatusOf(app);
  const badge = useStateBadge()(status);
  if (!isIntegrationApp(app)) return <NotFoundPage />;
  const current = findTab(app, tab);
  // An unknown tab opens the first one.
  if (!current) return <Navigate to="/settings/integrations/$app/$tab" params={{ app, tab: firstTab(app) }} replace />;

  const name = INTEGRATION_NAMES[app];
  const tabs = INTEGRATION_TABS[app];
  const Tab = current.component;
  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-3">
        <nav aria-label={t`Breadcrumb`}>
          <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-ink-2">
            <li>
              <Link to="/settings" className={CRUMB_LINK}>
                {t`Settings`}
              </Link>
            </li>
            <li aria-hidden="true">›</li>
            <li>
              <Link to="/settings/integrations" className={CRUMB_LINK}>
                {t`Integrations`}
              </Link>
            </li>
            <li aria-hidden="true">›</li>
            <li>
              <Link to="/settings/integrations/$app/$tab" params={{ app, tab: firstTab(app) }} className={CRUMB_LINK}>
                {name}
              </Link>
            </li>
            <li aria-hidden="true">›</li>
            <li aria-current="page" className="font-bold text-ink">
              {_(current.label)}
            </li>
          </ol>
        </nav>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="text-title font-bold">{name}</h2>
            {badge ? <StatusBadge state={badge.state} label={badge.label} /> : null}
          </div>
          {hasWorkPage(app) ? (
            <Link to="/integrations/$app" params={{ app }} className={SECONDARY_BUTTON}>
              {t`Open ${name} page`}
            </Link>
          ) : null}
        </div>
        {status ? (
          <p className="text-small text-ink-2">
            {status.checked_at ? (
              <Trans>
                Last checked <RelativeTime iso={status.checked_at} inSentence />
              </Trans>
            ) : (
              t`Last checked: none yet`
            )}
          </p>
        ) : null}
      </header>
      {tabs.length > 1 ? (
        <nav aria-label={t`Integration tabs`} className="-mx-4 overflow-x-auto border-b border-line px-4 lg:mx-0 lg:px-0">
          <ul className="flex gap-1">
            {tabs.map((def) => (
              <li key={def.id} className="shrink-0">
                <Link to="/settings/integrations/$app/$tab" params={{ app, tab: def.id }} className={TAB_LINK}>
                  {_(def.label)}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}
      {/* A tab's edits belong to one integration: moving to another one starts a fresh form. */}
      <Tab key={`${app}/${current.id}`} app={app} />
    </div>
  );
}
