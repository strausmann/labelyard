// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import {
  createRootRoute,
  createRoute,
  createRouter,
  defaultParseSearch,
  defaultStringifySearch,
  getRouteApi,
  Outlet,
  redirect,
  useLocation,
  useRouter,
  type RouterHistory,
} from "@tanstack/react-router";
import { useEffect } from "react";
import { Button } from "react-aria-components";
import { apiFetch } from "../api/client";
import type { components } from "../api/schema.gen";
import { NotFoundPage } from "../pages/placeholders";
import { AsnJobPage } from "../features/asn/AsnJobPage";
import { AsnLabelPage } from "../features/asn/AsnLabelMap";
import { AsnNumbersPage } from "../features/asn/AsnNumbersPage";
import { CalibrationPage } from "../features/calibration/CalibrationPage";
import { CALIBRATION_TABS, type CalibrationTab } from "../features/calibration/tabs";
import { IntegrationPage } from "../features/integrations/IntegrationPage";
import { AboutPage } from "../features/about/AboutPage";
import { JobPage } from "../features/jobs/JobDetail";
import { JobsPage } from "../features/jobs/JobsPage";
import { InboxPage } from "../features/inbox/InboxPage";
import { AssetPage, LocPage, LookupPage, ProductPage, SpoolPage } from "../features/lookup/ItemView";
import { AccessKeys } from "../features/settings/AccessKeys";
import { IntegrationsOverview } from "../features/settings/integrations/IntegrationsOverview";
import { IntegrationSettingsIndex, IntegrationSettingsPage } from "../features/settings/integrations/IntegrationSettingsPage";
import { RuleEditor } from "../features/settings/rules/RuleEditor";
import { RulesPage } from "../features/settings/rules/RulesPage";
import { RuleTesterRoute } from "../features/settings/rules/RuleTester";
import { WebhookCallRoute } from "../features/settings/webhooklog/WebhookCallDetail";
import { WebhookLogRoute } from "../features/settings/webhooklog/WebhookLogPage";
import { Printers as SettingsPrinters } from "../features/settings/Printers";
import { General, Jobs } from "../features/settings/sections";
import { SettingsLayout } from "../features/settings/SettingsPage";
import { System } from "../features/settings/System";
import { GrocycodePage } from "../features/scan/GrocycodePage";
import { ScanScreen } from "../features/scan/ScanScreen";
import { SheetArchivePage } from "../features/archive/ArchivePage";
import { parseArchiveSearch } from "../features/archive/search";
import { SEARCH_MAX_CHARS } from "../features/search/api";
import { parseSheetCode } from "../features/sheets/resolver";
import { parseSheetsSearch } from "../features/sheets/search";
import { SheetsPage } from "../features/sheets/SheetsPage";
import { SheetDetail } from "../features/sheets/SheetDetail";
import { OverviewPage } from "../features/overview/OverviewPage";
import { PrinterPage } from "../features/printers/PrinterDetail";
import { PrintersPage } from "../features/printers/PrintersPage";
import { AppShell } from "../shell/AppShell";
import { BootstrapKeyCreated } from "../shell/BootstrapKeyCreated";
import { PRIMARY_BUTTON, SignIn } from "../shell/SignIn";
import { useSession } from "./session";

/** A sign-in return target must stay on this site: a path, never `//host` or a scheme. */
export function safeRedirect(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return undefined;
  // Browsers drop tabs and newlines inside a URL, so "/\t/host" would become "//host".
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f]/.test(value)) return undefined;
  if (value === "/sign-in" || value.startsWith("/sign-in?")) return undefined;
  return value;
}

/** Replaces the current history entry (a redirect should not leave a back-button trap). */
function RedirectTo({ href }: { href: string }) {
  const router = useRouter();
  useEffect(() => {
    router.history.replace(href);
  }, [router, href]);
  return null;
}

function Splash() {
  const { t } = useLingui();
  return (
    <div role="status" className="grid min-h-dvh place-items-center text-ink-2">
      {t`Loading…`}
    </div>
  );
}

function Unreachable({ onRetry }: { onRetry: () => void }) {
  const { t } = useLingui();
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="flex max-w-sm flex-col items-start gap-4">
        <h1 className="text-title font-bold">{t`The server cannot be reached.`}</h1>
        <Button onPress={onRetry} className={PRIMARY_BUTTON}>
          {t`Try again`}
        </Button>
      </div>
    </main>
  );
}

function BootstrapScreen() {
  const session = useSession();
  return (
    <BootstrapKeyCreated
      onCreate={async () =>
        (
          await apiFetch<components["schemas"]["ApiKeyCreateResponse"]>("/api/v1/admin/api-keys", {
            method: "POST",
            json: { name: "First admin key", scopes: ["admin"] },
          })
        ).plaintext
      }
      onContinue={session.signIn}
      variable={session.bootstrapVariable}
    />
  );
}

/**
 * Decides what the visitor sees: sign-in while signed out (remembering where they were),
 * the bootstrap screen on a bootstrap session (D7), the shell otherwise.
 */
function RootLayout() {
  const session = useSession();
  const location = useLocation();
  const onSignInPage = location.pathname === "/sign-in";

  if (session.isPending) return <Splash />;
  if (session.isError) return <Unreachable onRetry={() => void session.refetch()} />;
  if (!session.signedIn) {
    if (onSignInPage) return <Outlet />;
    return <RedirectTo href={`/sign-in?redirect=${encodeURIComponent(location.href)}`} />;
  }
  if (session.bootstrap) return <BootstrapScreen />;
  if (onSignInPage) return <Outlet />;
  return (
    <AppShell>
      <Outlet />
    </AppShell>
  );
}

const rootRoute = createRootRoute({ component: RootLayout, notFoundComponent: NotFoundPage });

const signInApi = getRouteApi("/sign-in");

function SignInRoute() {
  const session = useSession();
  const { redirect } = signInApi.useSearch();
  if (session.signedIn) return session.bootstrap ? null : <RedirectTo href={safeRedirect(redirect) ?? "/"} />;
  return <SignIn onSignIn={session.signIn} />;
}

const page = <P extends string>(path: P, component: () => React.JSX.Element) =>
  createRoute({ getParentRoute: () => rootRoute, path, component });

const text = (value: unknown): string | undefined => (typeof value === "string" && value !== "" ? value : undefined);
/** A search text from the address: `?q=42` typed by hand is read as a number. Cut to what the listing takes. */
const queryText = (value: unknown): string | undefined => {
  const raw = typeof value === "number" || typeof value === "boolean" ? String(value) : text(value);
  const cut = [...(raw?.trim() ?? "")].slice(0, SEARCH_MAX_CHARS).join("");
  return cut === "" ? undefined : cut;
};
const sheetTypeKey = (value: unknown): string | undefined => {
  const key = text(value);
  return key !== undefined && key.length <= 64 ? key : undefined;
};

// The search parameters other pages link with (`<Link to="/inbox" search={{ sheet }}>`), declared
// here so the typed links compile; the pages read them. A value that is not a sheet code is dropped.
// Every key stays in the result even when rejected: the router merges the result over the raw
// query string, so leaving it out would let the unchecked value through.
// `diff` names the line whose refresh detail is open (a line id), so Back closes the sheet; a value that names no
// pending line shows nothing.
const inboxSearch = (search: Record<string, unknown>): { sheet?: string | undefined; tray?: string | undefined; diff?: string | undefined } => {
  const sheet = text(search.sheet);
  const diff = text(search.diff);
  return {
    sheet: sheet && parseSheetCode(`sheet:${sheet}`) ? sheet : undefined,
    tray: sheetTypeKey(search.tray),
    diff: diff && /^[A-Za-z0-9-]{1,64}$/.test(diff) ? diff : undefined,
  };
};

const inboxRoute = createRoute({ getParentRoute: () => rootRoute, path: "/inbox", component: InboxPage, validateSearch: inboxSearch });

// The old name of the page: bookmarks and links from older versions land on `/inbox`, `sheet` and `tray` kept.
const cartRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/cart",
  validateSearch: inboxSearch,
  beforeLoad: ({ search }) => {
    throw redirect({ to: "/inbox", search, replace: true });
  },
});

const archiveRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sheets/archive",
  component: SheetArchivePage,
  validateSearch: parseArchiveSearch,
});

const sheetsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sheets",
  component: SheetsPage,
  validateSearch: parseSheetsSearch,
});

const calibrationRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/calibration",
  component: CalibrationPage,
  validateSearch: (
    search: Record<string, unknown>,
  ): { printer?: string | undefined; tray?: string | undefined; type?: string | undefined; view?: CalibrationTab | undefined } => ({
    printer: text(search.printer),
    tray: text(search.tray),
    // A sheet type key is at most 64 characters (the print request's limit); anything longer is not one.
    type: sheetTypeKey(search.type),
    // The open tab (mockups M7, M8); without it the page opens on Result when a correction is stored, else on Print page.
    view: CALIBRATION_TABS.find((tab) => tab === search.view),
  }),
});

// The ASN pages share the choice of a series: the connection's id and the series' id, nothing else; a value of another
// shape is dropped (the keys stay in the result, as everywhere above, so the unchecked value cannot slip through).
const asnChoice = (search: Record<string, unknown>): { connection?: string | undefined; series?: string | undefined } => {
  const connection = text(search.connection);
  const series = text(search.series);
  return {
    connection: connection && /^[A-Za-z0-9_-]{1,64}$/.test(connection) ? connection : undefined,
    series: series && /^[0-9a-fA-F-]{32,36}$/.test(series) ? series : undefined,
  };
};

const asnNumbersRoute = createRoute({ getParentRoute: () => rootRoute, path: "/asn", component: AsnNumbersPage, validateSearch: asnChoice });
const asnPrintRoute = createRoute({ getParentRoute: () => rootRoute, path: "/asn/print", component: AsnJobPage, validateSearch: asnChoice });
const asnLabelRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/asn/label",
  component: AsnLabelPage,
  validateSearch: (search: Record<string, unknown>): { connection?: string | undefined; series?: string | undefined; type?: string | undefined; sheet?: string | undefined; count?: number | undefined } => {
    const sheet = text(search.sheet);
    const count = typeof search.count === "number" && Number.isInteger(search.count) && search.count >= 1 && search.count <= 100_000 ? search.count : undefined;
    return { ...asnChoice(search), type: sheetTypeKey(search.type), sheet: sheet && /^[0-9a-fA-F-]{32,36}$/.test(sheet) ? sheet : undefined, count };
  },
});

// An integration page can open with a search text (`?q=teal`, the "Show all" of the search across integrations): it
// fills the filter of the page's list. `exact=true` says an exact match of the integration stood apart in that search.
const integrationRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/integrations/$app",
  component: IntegrationPage,
  validateSearch: (search: Record<string, unknown>): { q?: string | undefined; exact?: boolean | undefined } => ({
    q: queryText(search.q),
    exact: search.exact === true || search.exact === "true" ? true : undefined,
  }),
});

const jobsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/jobs",
  component: JobsPage,
  // The jobs printed with one calibration history entry (#336): its id, nothing else.
  validateSearch: (search: Record<string, unknown>): { calibration?: string | undefined } => {
    const id = text(search.calibration);
    return { calibration: id && /^[A-Za-z0-9-]{1,64}$/.test(id) ? id : undefined };
  },
});

// Settings is a layout (admin gate and section navigation) with one child per section.
const settingsRoute = createRoute({ getParentRoute: () => rootRoute, path: "/settings", component: SettingsLayout });
const settingsChild = <P extends string>(path: P, component: () => React.JSX.Element) =>
  createRoute({ getParentRoute: () => settingsRoute, path, component });

// The rules page can show one integration only (`?integration=grocy`, the link of the Grocy tab); a value that is not a
// plain key is dropped.
const rulesChild = createRoute({
  getParentRoute: () => settingsRoute,
  path: "/rules",
  component: RulesPage,
  validateSearch: (search: Record<string, unknown>): { integration?: string | undefined } => {
    const key = text(search.integration);
    return { integration: key && /^[a-z0-9_-]{1,40}$/.test(key) ? key : undefined };
  },
});

const signInRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/sign-in",
  component: SignInRoute,
  // The key stays in the result even when rejected: the router merges the result over the
  // raw query string, so leaving it out would let the unchecked value through.
  validateSearch: (search: Record<string, unknown>): { redirect: string | undefined } => ({
    redirect: safeRedirect(search.redirect),
  }),
});

const routeTree = rootRoute.addChildren([
  page("/", OverviewPage),
  page("/printers", PrintersPage),
  page("/printers/$printerId", PrinterPage),
  jobsRoute,
  page("/jobs/$jobId", JobPage),
  integrationRoute,
  page("/lookup/$app/$id", LookupPage),
  // The paths printed in QR codes: they open the item view too.
  page("/loc/$id", LocPage),
  page("/asset/$id", AssetPage),
  page("/spool/$id", SpoolPage),
  page("/product/$id", ProductPage),
  page("/grocycode/$entity/$id", GrocycodePage),
  inboxRoute,
  cartRoute,
  page("/about", AboutPage),
  page("/scan", ScanScreen),
  settingsRoute.addChildren([
    settingsChild("/", General),
    settingsChild("/printers", SettingsPrinters),
    settingsChild("/integrations", IntegrationsOverview),
    settingsChild("/integrations/$app", IntegrationSettingsIndex),
    settingsChild("/integrations/$app/$tab", IntegrationSettingsPage),
    rulesChild,
    settingsChild("/rules/test", RuleTesterRoute),
    settingsChild("/rules/$integration/$rule", RuleEditor),
    settingsChild("/access", AccessKeys),
    settingsChild("/jobs", Jobs),
    settingsChild("/webhook-log", WebhookLogRoute),
    settingsChild("/webhook-log/$call", WebhookCallRoute),
    settingsChild("/system", System),
  ]),
  sheetsRoute,
  archiveRoute,
  // The second path is the one printed in the QR code of a sheet.
  page("/sheets/$code", SheetDetail),
  page("/sheet/$code", SheetDetail),
  calibrationRoute,
  asnNumbersRoute,
  asnPrintRoute,
  asnLabelRoute,
  signInRoute,
]);

/**
 * A sheet type key is text, whatever it looks like. The router's own parser decodes every value as JSON, so `?type=4736`
 * would arrive as the number 4736 and `?type=1e3` as 1000: the key is read from the raw query instead and written without
 * quotes, so a key such as "007" or "4736" survives the address.
 */
const RAW_KEYS = ["type"] as const;

export function parseAppSearch(searchStr: string): Record<string, unknown> {
  const parsed: Record<string, unknown> = defaultParseSearch(searchStr);
  const raw = new URLSearchParams(searchStr);
  for (const key of RAW_KEYS) {
    const value = raw.get(key);
    if (value !== null) parsed[key] = value;
  }
  return parsed;
}

export function stringifyAppSearch(search: Record<string, unknown>): string {
  const rest: Record<string, unknown> = { ...search };
  const raw = new URLSearchParams();
  for (const key of RAW_KEYS) {
    const value = rest[key];
    delete rest[key];
    if (typeof value === "string") raw.set(key, value);
    else if (typeof value === "number" && Number.isFinite(value)) raw.set(key, String(value));
  }
  const base = defaultStringifySearch(rest).replace(/^\?/, "");
  const extra = raw.toString();
  const all = [base, extra].filter((part) => part !== "").join("&");
  return all === "" ? "" : `?${all}`;
}

export function createAppRouter(options: { history?: RouterHistory } = {}) {
  return createRouter({
    routeTree,
    history: options.history,
    defaultPreload: "intent",
    parseSearch: parseAppSearch,
    stringifySearch: stringifyAppSearch,
  });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}
