// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** The integrations that have a settings page, in the order of the approved mockup (M11): Paperless last. */
export const INTEGRATION_APPS = ["snipeit", "grocy", "spoolman", "kept", "paperless"] as const;

export type IntegrationApp = (typeof INTEGRATION_APPS)[number];

export const isIntegrationApp = (value: string): value is IntegrationApp => (INTEGRATION_APPS as readonly string[]).includes(value);

/** Product names are not translated. */
export const INTEGRATION_NAMES: Record<IntegrationApp, string> = { snipeit: "Snipe-IT", grocy: "Grocy", spoolman: "Spoolman", kept: "Kept", paperless: "Paperless" };

/** The name of the secret setting (`integrations.<app>.<suffix>`); Spoolman has none yet (its authentication fields come with #172). */
export const SECRET_SUFFIX: Record<IntegrationApp, string | null> = { snipeit: "api_key", grocy: "api_key", spoolman: null, kept: "token", paperless: "token" };

/** The host name used in an example address. */
export const EXAMPLE_HOST: Record<IntegrationApp, string> = { snipeit: "snipe-it", grocy: "grocy", spoolman: "spoolman", kept: "kept", paperless: "paperless" };

/** The apps that have a page to look things up on (`/integrations/$app`); Paperless has none. */
export const hasWorkPage = (app: IntegrationApp): app is Exclude<IntegrationApp, "paperless"> => app !== "paperless";
