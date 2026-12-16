// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans } from "@lingui/react/macro";
import type { IntegrationApp } from "./apps";

/** The "Label webhook" tab of Kept. The page itself follows with the next task; the tab, route and hooks stand first. */
export function WebhookTab({ app }: { app: IntegrationApp }) {
  return (
    <p data-app={app}>
      <Trans>Label webhook</Trans>
    </p>
  );
}
