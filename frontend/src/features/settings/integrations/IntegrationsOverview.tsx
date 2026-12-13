// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { Button } from "react-aria-components";
import { RelativeTime } from "../../../shell/RelativeTime";
import { StatusBadge } from "../../../shell/StatusBadge";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON } from "../../ui";
import { useSettings, type SettingView } from "../api";
import { ClientList } from "../Integrations";
import { Section } from "../sections";
import { webUrlHost } from "../webUrl";
import { INTEGRATION_APPS, INTEGRATION_NAMES, type IntegrationApp } from "./apps";
import { useStateBadge } from "./stateBadge";
import { useCheckNow, useIntegrationStatus, type IntegrationStatus } from "./useIntegrationStatus";

function Tile({ app, status, views, loading }: { app: IntegrationApp; status: IntegrationStatus | undefined; views: SettingView[] | undefined; loading: boolean }) {
  const { t } = useLingui();
  const badge = useStateBadge()(status);
  const name = INTEGRATION_NAMES[app];
  const view = (suffix: string) => views?.find((v) => v.key === `integrations.${app}.${suffix}`);
  const webView = view("web_url");
  // Paperless prints no items: it has no web address at all.
  const hasWebAddress = app !== "paperless";
  const webUrl = String(webView?.value ?? "");
  const webHost = webUrl ? (webUrlHost(webUrl) ?? webUrl) : null;
  const urlLocked = view("url")?.locked === true;
  const notSetUp = status?.state === "not_configured";

  return (
    <li className={`${PANEL} flex min-w-0 flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-section font-bold">{name}</h3>
        {badge ? <StatusBadge state={badge.state} label={badge.label} /> : loading ? <StatusBadge state="idle" label={t`Checking…`} /> : null}
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
        <dt className="text-ink-2">{t`Last check`}</dt>
        <dd>{status?.checked_at ? <RelativeTime iso={status.checked_at} /> : status ? t`None yet` : ""}</dd>
        <dt className="text-ink-2">{t`Public web address`}</dt>
        <dd className="flex min-w-0">
          {!hasWebAddress ? (
            t`Not needed`
          ) : webHost ? (
            <span title={webUrl} className="min-w-0 truncate font-mono">
              {webHost}
            </span>
          ) : (
            t`Not set. No links are shown`
          )}
        </dd>
      </dl>
      {urlLocked ? <p className="text-small text-ink-2">{t`Address set by ${`LABELYARD_${app.toUpperCase()}_URL`}`}</p> : null}
      <div className="mt-auto pt-1">
        {loading ? (
          // The action depends on the state ("Set up" or "Settings"): until it is known, hold the place and show nothing that would flip.
          <span aria-hidden className={`${SECONDARY_BUTTON} invisible`}>
            {t`Settings`}
          </span>
        ) : (
          <Link to="/settings/integrations/$app/$tab" params={{ app, tab: "connection" }} className={notSetUp ? PRIMARY_BUTTON : SECONDARY_BUTTON}>
            {notSetUp ? t({ message: "Set up", context: "integration action" }) : t`Settings`}
          </Link>
        )}
      </div>
    </li>
  );
}

/** Settings › Integrations: one tile per integration with its state, then the clients that print through the hub. */
export function IntegrationsOverview() {
  const { t } = useLingui();
  const status = useIntegrationStatus();
  const settings = useSettings();
  const check = useCheckNow();
  const allUnset = status.data !== undefined && status.data.every((s) => s.state === "not_configured");
  return (
    <div className="flex flex-col gap-10">
      <Section
        title={t`Integrations`}
        intro={t`Connect the apps that labels are made from. Open an integration to change its connection, its public web address and its labels.`}
      >
        {allUnset ? (
          <div role="note" className="flex flex-col gap-1 rounded-r2 bg-info-soft p-3 text-small">
            <strong>{t`Nothing connected yet`}</strong>
            <span className="text-ink-2">{t`Set up the apps your labels come from. Each one takes an address and, usually, a key.`}</span>
          </div>
        ) : null}
        {status.isError ? <p role="alert">{t`The states could not be loaded.`}</p> : null}
        <ul aria-label={t`Integrations`} className="grid gap-3 md:grid-cols-2">
          {INTEGRATION_APPS.map((app) => (
            <Tile key={app} app={app} status={status.data?.find((s) => s.name === app)} views={settings.data} loading={status.isPending} />
          ))}
        </ul>
        <div className="flex flex-col items-start gap-2">
          <Button onPress={() => check.mutate()} isDisabled={check.isPending} className={SECONDARY_BUTTON}>
            {check.isPending ? t`Checking…` : t`Check now`}
          </Button>
          {check.isError ? <p role="alert">{t`The check could not be run.`}</p> : null}
        </div>
      </Section>
      <ClientList />
    </div>
  );
}
