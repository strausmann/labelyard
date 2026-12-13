// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Breadcrumb } from "./parts";

/** `/settings/rules/test` until the rule tester (Task 22) replaces it. */
export function RuleTesterRoute() {
  const { t } = useLingui();
  return (
    <div className="flex flex-col gap-4">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Print rules`, to: "/settings/rules" }, { label: t`Test rules` }]} />
      <h2 className="text-title font-bold">{t`Test rules`}</h2>
      <p className="text-ink-2">{t`The rule tester is not available yet.`}</p>
    </div>
  );
}

/** `/settings/webhook-log` until the call log (a later task) replaces it. */
export function WebhookLogRoute() {
  const { t } = useLingui();
  return (
    <div className="flex flex-col gap-4">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Webhook log` }]} />
      <h2 className="text-title font-bold">{t`Webhook log`}</h2>
      <p className="text-ink-2">{t`The webhook call log is not available yet.`}</p>
    </div>
  );
}
