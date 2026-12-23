// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans, useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { useInfo } from "../../../app/session";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { RelativeTime } from "../../../shell/RelativeTime";
import { StatusBadge } from "../../../shell/StatusBadge";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { useSaveSettings, useTestIntegration, type IntegrationTestResult, type SettingView } from "../api";
import { sameUrl, useSettingsDraft } from "../draft";
import { SaveFeedback, useErrorText } from "../feedback";
import { probeDetailText } from "../probeDetail";
import { SettingField } from "../SettingField";
import { WithSettings } from "../sections";
import { webUrlHost, webUrlProblem } from "../webUrl";
import { EXAMPLE_HOST, INTEGRATION_NAMES, SECRET_SUFFIX, type IntegrationApp } from "./apps";
import { SPOOLMAN_AUTH_KEYS, SPOOLMAN_AUTH_KEY_LIST, SpoolmanAuthFields, activeSecretKey, authMode } from "./SpoolmanAuthFields";
import { ItemDetailsPanel } from "./ItemDetailsPanel";
import { ACTION_BAR, ACTION_BAR_LOOSE } from "./styles";
import { useCheckNow } from "./useIntegrationStatus";
import { useUnsavedGuard } from "./useUnsavedGuard";

const isRedirect = (status: number | null | undefined): boolean => status != null && status >= 300 && status < 400;

/** The connection of one integration: the address the hub uses, the public web address, the secret, the timeout, and the test. */
export function ConnectionTab({ app }: { app: IntegrationApp }) {
  return <WithSettings>{(views) => <ConnectionForm app={app} views={views} />}</WithSettings>;
}

function ConnectionForm({ app, views }: { app: IntegrationApp; views: SettingView[] }) {
  const { t, i18n } = useLingui();
  const name = INTEGRATION_NAMES[app];
  // The probe's detail in words, unless it only repeats the status shown next to it ("HTTP 302 HTTP 302").
  const distinctDetail = (result: IntegrationTestResult) => probeDetailText(result, (d) => i18n._(d));
  const errorText = useErrorText();
  const draft = useSettingsDraft(views);
  const save = useSaveSettings();
  const test = useTestIntegration(app);
  const checkNow = useCheckNow();
  const info = useInfo().data?.integrations.find((i) => i.name === app);
  const [saved, setSaved] = useState(false);
  // What the last test ran against: a result only describes the configuration it tested.
  const [testedSignature, setTestedSignature] = useState<string | null>(null);
  // When the last test answered; the hub's answer carries no time of its own.
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  const urlKey = `integrations.${app}.url`;
  // Spoolman's secret is the one of the chosen authentication mode (#172); the other mode's stays saved but unused.
  const isSpoolman = app === "spoolman";
  const secretKey = isSpoolman ? activeSecretKey(authMode(draft)) : SECRET_SUFFIX[app] ? `integrations.${app}.${SECRET_SUFFIX[app]}` : null;
  const timeoutKey = `integrations.${app}.timeout`;
  const webUrlKey = `integrations.${app}.web_url`;
  // The connection: what the probe uses. The public web address is saved with it but is not part of the connection test.
  // Spoolman: the fields of the mode that is not chosen are not shown, so a draft in them is neither saved nor tested.
  const mode = authMode(draft);
  const authKeys = isSpoolman ? [SPOOLMAN_AUTH_KEYS.mode, ...(mode === "basic" ? [SPOOLMAN_AUTH_KEYS.username, SPOOLMAN_AUTH_KEYS.password] : mode === "header" ? [SPOOLMAN_AUTH_KEYS.headerName, SPOOLMAN_AUTH_KEYS.headerValue] : [])] : [];
  const connectionKeys = [urlKey, ...(isSpoolman ? authKeys : secretKey ? [secretKey] : []), timeoutKey];
  // Paperless prints no items, so its settings carry no web address and the field is not offered.
  const webUrlView = draft.view(webUrlKey);
  // The person-names switch (ADR 0080): offered when /info lists a person fact for this integration and the hub has the
  // setting. It is saved with the page but is no part of the connection, so a test never carries it.
  const personKey = `integrations.${app}.show_person_names`;
  const personView = draft.view(personKey);
  const showDetails = (info?.person_facts?.length ?? 0) > 0 && personView !== undefined;
  // Paperless numbers its labels: the prefix of the default connection's labels and the days after which a printed number
  // that was never scanned is listed (1.9.0 P4, #151). Neither is part of the connection, so a test never carries them.
  const prefixKey = "integrations.paperless.asn_prefix";
  const staleKey = "integrations.paperless.asn_stale_days";
  const asnViews = app === "paperless" ? [draft.view(prefixKey), draft.view(staleKey)] : [];
  const showAsn = asnViews.length === 2 && asnViews.every(Boolean);
  const keys = [...connectionKeys, ...(webUrlView ? [webUrlKey] : []), ...(showDetails ? [personKey] : []), ...(showAsn ? [prefixKey, staleKey] : [])];
  const urlView = draft.view(urlKey);
  const secretView = secretKey ? draft.view(secretKey) : undefined;

  const urlNow = String(draft.valueOf(urlKey));
  const urlChanged = Boolean(urlView) && !urlView!.locked && draft.isDirty(urlKey) && urlNow.trim() !== "" && !sameUrl(urlNow, String(urlView!.value ?? ""));
  const secretRequired = Boolean(secretView && !secretView.locked && secretView.is_set && urlChanged && draft.valueOf(secretKey!) === "");

  // The hub refuses a save that activates a secret bound to an older URL (a mode switch alone does it): the field asks for it again.
  const secretRefused = save.error instanceof ApiError && save.error.code === "secret_required_for_new_url" && secretKey !== null;

  const { values, invalid } = draft.payload(keys);
  const probe = draft.payload(connectionKeys);
  // `changed` says whether the connection differs from what is saved; the web address does not touch a test result.
  const changed = Object.keys(probe.values).length > 0;
  const dirty = Object.keys(values).length > 0;
  const webUrlNow = String(draft.valueOf(webUrlKey) ?? "");
  const webUrlRefusal = webUrlView && !webUrlView.locked ? webUrlProblem(webUrlNow) : null;
  const canSave = dirty && invalid.length === 0 && webUrlRefusal === null && !secretRequired && !secretRefused;

  const doSave = () =>
    new Promise<boolean>((resolve) => {
      setSaved(false);
      // What this save carries: an edit typed while it is in flight is not in it and must outlive it.
      const sent = draft.snapshot([...keys, ...SPOOLMAN_AUTH_KEY_LIST]);
      save.mutate(values, {
        onSuccess: () => {
          draft.clearSettled(sent);
          setSaved(true);
          resolve(true);
        },
        onError: () => resolve(false),
      });
    });
  const guard = useUnsavedGuard(dirty, { save: doSave, canSave });
  if (!urlView) return null;

  const linksShown = Boolean(webUrlView?.is_set && String(webUrlView.value ?? "") !== "");
  const savedHost = webUrlView ? webUrlHost(String(webUrlView.value ?? "")) : null;
  const savedInSettings = urlView.is_set && (!secretView || secretView.is_set);
  // One source with the sidebar: /api/v1/info says whether the integration is usable (Paperless has no entry there).
  const configured = info ? info.configured : savedInSettings;
  const savedButUnusable = !configured && (urlView.is_set || Boolean(secretView?.is_set));
  // The probe uses URL, secret and timeout. A secret's value is not readable here, only that one is present.
  const signature = JSON.stringify([
    urlNow.trim().replace(/\/+$/, ""),
    String(draft.valueOf(timeoutKey)),
    // Spoolman: how it signs in is part of what was tested.
    isSpoolman ? [authMode(draft), String(draft.valueOf(SPOOLMAN_AUTH_KEYS.username)), String(draft.valueOf(SPOOLMAN_AUTH_KEYS.headerName))] : null,
    Boolean(secretView?.is_set) || (secretKey !== null && ![null, ""].includes(draft.valueOf(secretKey) as string | null)),
  ]);
  // A result describes the configuration it tested, not whatever the form shows now (settings may refresh after a save elsewhere).
  const resultCurrent = testedSignature === signature;
  // A test still running for an older configuration neither blocks the button nor shows a result.
  const testing = test.isPending && resultCurrent;
  // The header says what is known. "Connected" and "Connection failed" come only from a test of the values
  // that are saved; a result for unsaved edits says nothing about the saved integration.
  const tested = test.isSuccess && !changed && resultCurrent ? test.data : null;
  const header: { state: "ok" | "bad" | "idle"; label: string } = tested
    ? tested.ok
      ? { state: "ok", label: t`Connected` }
      : { state: "bad", label: tested.outcome === "access_denied" ? t`Access denied` : tested.outcome === "not_reachable" ? t`Not reachable` : t`Connection failed` }
    : configured
      ? { state: "ok", label: t`Configured` }
      : { state: "idle", label: t`Not set up` };
  const refusal = (problem: NonNullable<ReturnType<typeof webUrlProblem>>) =>
    ({
      scheme: t`Use an http or https address without a user name or password.`,
      credentials: t`Use an http or https address without a user name or password.`,
      host: t`Add the host name after https://.`,
      query: t`Leave out the part after “?” or “#”; the hub adds the item's path itself.`,
      length: t`Use at most 2048 characters.`,
      invalid: t`This is not a valid web address.`,
    })[problem];
  const label = (suffix: string) => ({ url: t`Address the hub uses`, secret: SECRET_SUFFIX[app] === "token" ? t`Token` : t`API key`, timeout: t`Timeout (seconds)` })[suffix]!;
  // What the probe found, in words. A result without an outcome (an older hub) falls back to Works / Failed.
  const outcomeWords = (result: IntegrationTestResult): string => {
    switch (result.outcome) {
      case "connected":
        return t`Connected`;
      case "access_denied":
        return t`Access denied — check username/password or key`;
      case "not_reachable":
        return t`Not reachable`;
      case "not_configured":
        return t`Not set up`;
      case "error":
        return t`Error`;
      default:
        return result.ok ? t`Works` : t`Failed`;
    }
  };

  // The variable that sets a value of this integration, as the operator writes it (LABELYARD_SNIPEIT_URL).
  const envName = (suffix: string) => `LABELYARD_${app.toUpperCase()}_${suffix}`;

  // The hub names the setting it refused ("<key>: <why>"); the words go under that field, not into a line at the bottom.
  const refusal422 = save.error instanceof ApiError && save.error.code === "invalid_value" ? save.error.detail : null;
  // The message format is the settings store's: `_validate` in backend/app/settings_store/store.py raises
  // InvalidSettingValueError(f"{key}: {msg}"). Change one side and the other must follow.
  const fieldRefusal = (key: string): string | null => (refusal422?.startsWith(`${key}: `) ? refusal422.slice(key.length + 2) : null);
  // Only the fields that show a refusal count: a secret or the mode choice shows none, so its refusal stays in the line below.
  const shownErrorKeys = [urlKey, timeoutKey, ...(webUrlView ? [webUrlKey] : []), ...authKeys.filter((key) => draft.view(key)?.kind === "str")];
  const refusedKeys = shownErrorKeys.filter((key) => fieldRefusal(key) !== null);
  const authErrors = Object.fromEntries(SPOOLMAN_AUTH_KEY_LIST.map((key) => [key, fieldRefusal(key)]));

  const change = (key: string) => (value: string | boolean | null) => {
    setSaved(false);
    // A refusal belongs to the value it refused; typing again takes it away.
    if (save.isError) save.reset();
    // The web address is not part of the connection: editing it leaves the test result as it is.
    if (key !== webUrlKey && key !== personKey) test.reset();
    draft.set(key, value);
  };

  return (
    // With the "Item details" panel the page is two panels and the bar below them (the approved mockup); without it the
    // connection, the bar and the results share the one panel, as before.
    <div role="group" aria-label={name} className={showDetails ? "flex flex-col gap-4" : `${PANEL} flex flex-col gap-5`}>
      <div className={showDetails ? `${PANEL} flex flex-col gap-5` : "contents"}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <StatusBadge state={header.state} label={header.label} />
          {webUrlView ? <StatusBadge state={webUrlRefusal ? "bad" : linksShown ? "ok" : "idle"} label={webUrlRefusal ? t`Not saved` : linksShown ? t`Links shown` : t`No links shown`} /> : null}
        </div>
        {savedButUnusable ? (
          <p className="text-small text-ink-2">
            {t`Saved values exist, but this integration cannot be used yet. A secret may belong to another URL or may not be readable with the current secret key, or the URL is missing. Enter the secret again.`}
          </p>
        ) : null}
        <div className="grid items-start gap-5 md:grid-cols-2">
          <SettingField
            view={urlView}
            label={label("url")}
            value={draft.valueOf(urlKey)}
            onChange={change(urlKey)}
            description={t`The base address of ${name}, without /api, for example ${`https://${EXAMPLE_HOST[app]}.example.invalid`}. Internal. Only admins see this address.`}
            envName={envName("URL")}
            error={fieldRefusal(urlKey)}
          />
          {webUrlView ? (
            <div className="flex flex-col gap-2">
              <SettingField
                view={webUrlView}
                label={t`Public web address`}
                value={draft.valueOf(webUrlKey)}
                onChange={change(webUrlKey)}
                description={
                  app === "kept"
                    ? t`The address people reach ${name} on. The hub builds the links in the app from it, and the QR code of every ${name} label is this address followed by /l/ and the item's code. Empty: no link is shown, and no ${name} label is printed. The address the hub itself uses is often internal and does not open on a phone, so it is never printed, and this setting never changes it.`
                    : t`The address people reach ${name} on. The hub builds the links in the app from it, and — once it is set — the QR codes on printed labels too. Empty: no link is shown, and printed codes keep working as they do now. It never changes the address the hub itself uses.`
                }
                error={webUrlRefusal ? refusal(webUrlRefusal) : fieldRefusal(webUrlKey)}
                envName={envName("WEB_URL")}
              />
              {savedHost && !draft.isDirty(webUrlKey) ? (
                <p className="text-small text-ink-2">
                  <Trans>
                    Links open on <span className="font-mono text-ink">{savedHost}</span>
                  </Trans>
                </p>
              ) : null}
              {!webUrlView.locked && (webUrlNow !== "" || linksShown) ? (
                <Button onPress={() => change(webUrlKey)("")} className={`${SECONDARY_BUTTON} self-start`}>
                  {t({ message: "Clear", context: "public web address" })}
                </Button>
              ) : null}
            </div>
          ) : null}
          {secretView && secretKey && !isSpoolman ? (
            <SettingField view={secretView} label={label("secret")} value={draft.valueOf(secretKey)} onChange={change(secretKey)} required={secretRequired || secretRefused} />
          ) : null}
          {isSpoolman ? (
            <SpoolmanAuthFields draft={draft} onChange={change} errors={authErrors} requiredKey={secretRequired || secretRefused ? secretKey : null} envName={envName} />
          ) : null}
          {draft.view(timeoutKey) ? (
            <SettingField view={draft.view(timeoutKey)!} label={label("timeout")} value={draft.valueOf(timeoutKey)} onChange={change(timeoutKey)} error={fieldRefusal(timeoutKey)} />
          ) : null}
          {showAsn ? (
            <>
              <SettingField
                view={draft.view(prefixKey)!}
                label={t`Label prefix`}
                value={draft.valueOf(prefixKey)}
                onChange={change(prefixKey)}
                mono
                description={t`What every label of this connection starts with. It has to be the barcode prefix Paperless reads (PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX).`}
                error={fieldRefusal(prefixKey)}
              />
              <SettingField
                view={draft.view(staleKey)!}
                label={t`Days until a printed number is listed as not scanned`}
                value={draft.valueOf(staleKey)}
                onChange={change(staleKey)}
                error={fieldRefusal(staleKey)}
              />
            </>
          ) : null}
        </div>
        {showAsn ? (
          <p className="text-small text-ink-2">
            <Link to="/asn" className="text-link underline underline-offset-2">
              {t`Open the ASN numbers`}
            </Link>{" "}
            ·{" "}
            <Link to="/asn/print" className="text-link underline underline-offset-2">
              {t`Print ASN labels`}
            </Link>
          </p>
        ) : null}
      </div>
      {showDetails && personView ? <ItemDetailsPanel app={app} value={Boolean(draft.valueOf(personKey))} onChange={change(personKey)} /> : null}
      <div className={showDetails ? ACTION_BAR_LOOSE : ACTION_BAR}>
        <Button
          onPress={() => {
            setTestedSignature(signature);
            // A working connection is news for the header and the overview: the hub probes again and they follow.
            test.mutate(probe.values, {
              onSuccess: (result) => {
                setCheckedAt(new Date().toISOString());
                if (result.ok) checkNow.mutate();
              },
            });
          }}
          isDisabled={testing || probe.invalid.length > 0}
          className={SECONDARY_BUTTON}
        >
          {testing ? t`Testing…` : t`Test connection`}
        </Button>
        <Button isDisabled={!canSave || save.isPending} onPress={() => void doSave()} className={PRIMARY_BUTTON}>
          {t`Save`}
        </Button>
        {dirty ? <StatusBadge state="warn" label={t`Unsaved`} /> : null}
      </div>
      {test.isPending || !resultCurrent ? null : test.isSuccess ? (
        <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className={`text-small font-bold ${test.data.ok ? "text-ok" : "text-bad"}`}>{outcomeWords(test.data)}</span>
          {test.data.ok ? null : (
            <>
              {test.data.status ? <span className="font-mono text-small text-ink-2">{t`HTTP ${test.data.status}`}</span> : null}
              {isRedirect(test.data.status) ? (
                <span className="text-ink">{t`The address redirects, often to a login page in front of the app. Use an address that reaches the app's API directly.`}</span>
              ) : distinctDetail(test.data) ? (
                <span className="text-ink">{distinctDetail(test.data)}</span>
              ) : null}
            </>
          )}
          {checkedAt ? (
            <span className="text-small text-ink-2">
              {t`Last checked`} <RelativeTime iso={checkedAt} />
            </span>
          ) : null}
        </div>
      ) : test.isError ? (
        <p role="alert">{errorText(test.error, t`The test could not be run.`)}</p>
      ) : null}
      <SaveFeedback error={save.isError && refusedKeys.length === 0 && !secretRefused ? errorText(save.error) : null} saved={saved} />
      {guard}
    </div>
  );
}
