// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans } from "@lingui/react/macro";

/** The "Label webhook" tab of Kept. The page itself follows with the next task; the tab, route and hooks stand first. */
export function WebhookTab() {
  return (
    <p data-testid="kept-webhook-tab">
      <Trans>Label webhook</Trans>
    </p>
  );
}
