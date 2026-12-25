// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg } from "@lingui/core/macro";
import type { MessageDescriptor } from "@lingui/core";
import type { IntegrationApp } from "./apps";
import { ConnectionTab } from "./ConnectionTab";
import { LabelsTab } from "./LabelsTab";
import { KeptWebhookTab } from "./KeptWebhookTab";

export type TabId = "connection" | "labels" | "webhook";

export interface TabDef {
  id: TabId;
  label: MessageDescriptor;
  /** The page of the tab; the app is passed in because every tab component serves all integrations that list it. */
  component: (props: { app: IntegrationApp }) => React.JSX.Element;
}

const CONNECTION: TabDef = { id: "connection", label: msg`Connection`, component: ConnectionTab };
const LABELS: TabDef = { id: "labels", label: msg`Labels`, component: LabelsTab };
const KEPT_LABELS: TabDef = { id: "labels", label: msg`Label format`, component: LabelsTab };
const WEBHOOK: TabDef = { id: "webhook", label: msg`Label webhook`, component: KeptWebhookTab };

/**
 * The tabs of each integration's settings page. A tab is added here and nowhere else: the route, the tab bar and the
 * redirect read this table. The first entry is the default tab.
 */
export const INTEGRATION_TABS: Record<IntegrationApp, readonly TabDef[]> = {
  snipeit: [CONNECTION],
  grocy: [CONNECTION, LABELS],
  spoolman: [CONNECTION, LABELS],
  kept: [CONNECTION, KEPT_LABELS, WEBHOOK],
  paperless: [CONNECTION],
};

/** The tab a page opens on when the address names none or an unknown one. */
export const firstTab = (app: IntegrationApp): TabId => INTEGRATION_TABS[app][0]!.id;

export const findTab = (app: IntegrationApp, id: string): TabDef | undefined => INTEGRATION_TABS[app].find((tab) => tab.id === id);
