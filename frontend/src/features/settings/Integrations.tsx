// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans, useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { PANEL } from "../ui";
import { useApiKeys, type ApiKey } from "./api";
import { INTEGRATION_APPS, INTEGRATION_NAMES } from "./integrations/apps";
import { LastUsed } from "./LastUsed";
import { Section } from "./sections";

/** Keys whose names identify a client of this hub (Kept, Hangar …); admin keys are not clients. */
const CLIENT_PATTERN = /kept|hangar|grocy|spoolman|paperless|snipe/i;

export const isClientKey = (key: ApiKey): boolean => key.enabled && CLIENT_PATTERN.test(key.name);

function ClientList() {
  const { t } = useLingui();
  const keys = useApiKeys();
  const clients = (keys.data ?? []).filter(isClientKey);
  return (
    <Section
      title={t`Clients`}
      label="Clients"
      intro={t`Other apps that print through this hub. They are recognised by the name of their API key.`}
    >
      {keys.isPending ? (
        <p role="status" className="text-ink-2">{t`Loading…`}</p>
      ) : clients.length === 0 ? (
        <p className="text-ink-2">
          <Trans>
            No client keys yet. Create one under{" "}
            <Link to="/settings/access" className="text-link underline underline-offset-2">
              Access and keys
            </Link>
            , named after the client (for example “Kept”).
          </Trans>
        </p>
      ) : (
        <ul className="grid gap-2">
          {clients.map((key) => (
            <li key={key.id} className={`${PANEL} flex flex-wrap items-center gap-x-6 gap-y-1`}>
              <span className="min-w-32 font-bold">{key.name}</span>
              <span className="flex gap-2">
                {key.scopes.map((scope) => (
                  <span key={scope} className="rounded-r1 bg-sunken px-2 py-0.5 text-small">
                    {scope}
                  </span>
                ))}
              </span>
              <span className="text-small text-ink-2">
                <LastUsed at={key.last_used_at} />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/**
 * The Integrations section. Until the overview of #388 replaces it, it lists the integrations (each opens its own
 * settings page) and the clients that print through the hub.
 */
export function Integrations() {
  const { t } = useLingui();
  return (
    <div className="flex flex-col gap-10">
      <Section
        title={t`Integrations`}
        intro={t`Connect the apps that labels are made from. A secret belongs to the URL it was saved with: change the URL and you enter the secret again.`}
      >
        <ul className="grid gap-2">
          {INTEGRATION_APPS.map((app) => (
            <li key={app}>
              <Link
                to="/settings/integrations/$app/$tab"
                params={{ app, tab: "connection" }}
                className={`${PANEL} flex min-h-11 items-center font-bold text-link underline underline-offset-2`}
              >
                {INTEGRATION_NAMES[app]}
              </Link>
            </li>
          ))}
        </ul>
      </Section>
      <ClientList />
    </div>
  );
}
