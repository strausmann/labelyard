// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { RelativeTime } from "../../../shell/RelativeTime";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { StatusBadge } from "../../../shell/StatusBadge";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { useAdminPrinters } from "../api";
import { HINT, LABEL, ModalDialog } from "../controls";
import { decisionOfDraft, defaultIssue, draftOfDefault, sameDraft, type GrocyDefaultDraft, type LabelPrinter } from "../grocyLabel";
import { isRulesChanged, usePrintRules, usePutDefault, useWebhookCalls, type WebhookCallSummary } from "../rules/api";
import { ReloadNotice } from "../rules/parts";
import { KeptSecretDialog, type SecretMode } from "./KeptSecretDialog";
import { useDropPreviousSecret, useKeptWebhook, useRemoveKeptWebhookSecret, useSetKeptWebhookEnabled, type KeptWebhook } from "./keptWebhook";
import { minutesLeft, OVERLAP_MINUTES, useClockOf, useDateTimeOf, useMinuteClock } from "./keptTime";
import { DefaultDecisionPanel, useDefaultSheetTypes } from "./shared/DefaultDecisionPanel";
import { LastCalls, useCallDetail } from "./shared/LastCalls";
import { RulesSummary } from "./shared/RulesSummary";
import { useErrorText } from "../feedback";
import { useUnsavedGuard } from "./useUnsavedGuard";

const KEPT = "kept";
const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const DANGER_BUTTON = `press inline-flex h-11 items-center justify-center rounded-r2 border border-bad bg-surface px-4 text-small font-bold text-bad transition-colors duration-150 hover:bg-sunken data-[disabled]:opacity-60 ${FOCUS}`;

/** The switch, as the settings page draws it: a native checkbox in a label, so a touch of any kind toggles it. Named by the heading it sits beside. */
function Toggle({ checked, disabled, onChange, labelledBy, describedBy }: { checked: boolean; disabled: boolean; onChange: (value: boolean) => void; labelledBy: string; describedBy: string }) {
  return (
    <label className="group relative flex min-h-11 shrink-0 items-start has-[:disabled]:opacity-60">
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} aria-labelledby={labelledBy} aria-describedby={describedBy} onChange={(event) => onChange(event.target.checked)} className="peer sr-only" />
      <span
        aria-hidden="true"
        className="mt-1 flex h-6 w-11 shrink-0 items-center rounded-full bg-line-strong px-0.5 transition-colors duration-150 peer-checked:bg-accent peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-link"
      >
        <span className="size-5 rounded-full bg-surface transition-transform duration-150 ease-out group-has-[:checked]:translate-x-5" />
      </span>
    </label>
  );
}

function Stat({ label, children, detail }: { label: string; children: React.ReactNode; detail: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-r2 bg-sunken p-3">
      <span className="text-small text-ink-2">{label}</span>
      <b>{children}</b>
      <span className="break-words text-small text-ink-2">{detail}</span>
    </div>
  );
}

/** The switch, the state in words, and the last delivery and the last test (read from the recorded calls). */
function StatusPanel({ status }: { status: KeptWebhook }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const setEnabled = useSetKeptWebhookEnabled();
  const calls = useWebhookCalls(KEPT, 20);
  const detail = useCallDetail(true);
  const delivery = calls.data?.find((call) => call.outcome !== "test");
  const test = calls.data?.find((call) => call.outcome === "test");
  const line = (call: WebhookCallSummary | undefined, none: string) => (call ? { when: <RelativeTime iso={call.received_at} />, text: detail(call) } : { when: t`None yet`, text: none });
  const last = line(delivery, t`Labels from Kept show up here.`);
  const lastTest = line(test, t`Press Test webhook in Kept to try the address and secret.`);
  return (
    <section aria-labelledby="kept-switch-heading" className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex items-start gap-3">
        <Toggle checked={status.enabled} disabled={status.secret_state !== "ok" || setEnabled.isPending} onChange={(value) => setEnabled.mutate(value)} labelledBy="kept-switch-heading" describedBy="kept-switch-text" />
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id="kept-switch-heading" className="text-section font-bold">
              {t`Receive Kept labels`}
            </h3>
            <StatusBadge state={status.enabled ? "ok" : "idle"} label={status.enabled ? t`On` : t`Off`} />
          </div>
          <p id="kept-switch-text" className="text-ink-2">
            {t`When someone presses Print in Kept, Kept sends the label here. Your rules below decide where it prints, or whether it waits in the print inbox.`}
          </p>
          <p className={HINT}>
            {!status.secret_set
              ? t`Set a secret first. The webhook can only be switched on once it has a secret.`
              : status.secret_state !== "ok"
                ? t`The stored secret cannot be opened, so Labelyard refuses every call. Set a new secret first.`
                : status.enabled
                  ? t`On: Labelyard accepts labels from Kept that carry a valid signature.`
                  : t`Off: Labelyard refuses every call from Kept until you switch it on.`}
          </p>
          {setEnabled.isError ? (
            <p role="alert" className="font-bold text-bad">
              {errorText(setEnabled.error)}
            </p>
          ) : null}
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Stat label={t`Last delivery`} detail={last.text}>
          {last.when}
        </Stat>
        <Stat label={t`Last test`} detail={test ? t`Answered ${test.http_status}. Nothing printed.` : lastTest.text}>
          {lastTest.when}
        </Stat>
      </div>
    </section>
  );
}

function Address({ url }: { url: string | null }) {
  const { t } = useLingui();
  const [copy, setCopy] = useState<"idle" | "done" | "failed">("idle");
  async function copyUrl(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopy("done");
    } catch {
      setCopy("failed");
    }
  }
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor="kept-address" className={LABEL}>
        {t`Address`}
      </label>
      {url === null ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-bold">{t`Set the public URL first`}</span>
          <Link to="/settings" className="text-link underline underline-offset-2">
            {t`Open the general settings`}
          </Link>
        </p>
      ) : (
        <div className="flex flex-wrap items-start gap-2">
          <input id="kept-address" readOnly value={url} onFocus={(event) => event.currentTarget.select()} className="min-h-11 min-w-0 flex-1 basis-64 rounded-r2 border border-line bg-sunken px-3 font-mono text-small text-ink" />
          <Button aria-label={t`Copy address`} onPress={() => void copyUrl(url)} className={SECONDARY_BUTTON}>
            {t`Copy`}
          </Button>
          <span role="status" className="basis-full text-small text-ink-2">
            {copy === "done" ? t`Copied` : copy === "failed" ? t`Copy failed. Select the address and copy it by hand.` : ""}
          </span>
        </div>
      )}
      <p className={HINT}>{t`Kept posts every label to this address.`}</p>
    </div>
  );
}

/** The previous secret during the hour of overlap: how long it still works, and the way to end that at once. */
function PreviousSecret({ until }: { until: number }) {
  const { t } = useLingui();
  const clockOf = useClockOf();
  const drop = useDropPreviousSecret();
  const errorText = useErrorText();
  const now = useMinuteClock(true);
  const left = minutesLeft(until, now);
  if (left === 0) return null;
  const percent = Math.min(100, Math.round((left / OVERLAP_MINUTES) * 100));
  return (
    <div role="group" aria-label={t`Previous secret`} className="flex flex-col gap-2 rounded-r2 border border-line bg-sunken p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <b>{t`Previous secret`}</b>
        <Button isDisabled={drop.isPending} onPress={() => drop.mutate()} className={SECONDARY_BUTTON}>
          {t`Remove previous now`}
        </Button>
      </div>
      <div className="flex items-baseline justify-between gap-2">
        <b>{t`${left} min left`}</b>
        <span className="text-small text-ink-2">{t`valid until ${clockOf(until)}`}</span>
      </div>
      {/* The bar is a second cue: the minutes and the time above say it in words. */}
      <div role="progressbar" aria-valuemin={0} aria-valuemax={OVERLAP_MINUTES} aria-valuenow={left} aria-label={t`Previous secret: ${left} min left`} className="h-2 overflow-hidden rounded-full bg-line">
        <div className="h-full bg-accent" style={{ width: `${percent}%` }} />
      </div>
      <p className="text-small text-ink-2">{t`Both secrets work until then. Change the secret in Kept, press Test webhook there, then remove the previous one.`}</p>
      {drop.isError ? (
        <p role="alert" className="font-bold text-bad">
          {errorText(drop.error)}
        </p>
      ) : null}
    </div>
  );
}

function SecretBlock({ status, onOpen }: { status: KeptWebhook; onOpen: (mode: SecretMode) => void }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const remove = useRemoveKeptWebhookSecret();
  const dateTimeOf = useDateTimeOf();
  const [removing, setRemoving] = useState(false);
  const unreadable = status.secret_state === "undecryptable";
  return (
    <div className="flex flex-col gap-1.5">
      <span className={LABEL}>{t`Secret`}</span>
      {status.secret_set && !unreadable ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-col gap-1">
              <b>
                <span aria-hidden="true">✓ </span>
                {t`A secret is set`}
              </b>
              <span className="text-small text-ink-2">
                {t`Fingerprint`} <code className="font-mono">{status.fingerprint ?? ""}</code>
                {status.secret_changed_at != null ? <> · {t`Changed ${dateTimeOf(status.secret_changed_at)}`}</> : null}
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button onPress={() => onOpen("rotate")} className={SECONDARY_BUTTON}>
                {t`Rotate secret`}
              </Button>
              <Button onPress={() => setRemoving(true)} className={DANGER_BUTTON}>
                {t`Remove secret`}
              </Button>
            </div>
          </div>
          {status.previous_valid_until !== null ? <PreviousSecret until={status.previous_valid_until} /> : null}
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {unreadable ? (
            <p role="alert" className="font-bold text-bad">
              {t`The stored secret cannot be opened (the key that seals the hub's secrets was changed or lost). Set a new secret.`}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-3">
            {!unreadable ? <span className="text-ink-2">{t`No secret yet`}</span> : null}
            <Button onPress={() => onOpen("set")} className={PRIMARY_BUTTON}>
              {t`Generate and set secret`}
            </Button>
          </div>
        </div>
      )}
      <p className={HINT}>
        {status.secret_set && !unreadable
          ? t`The fingerprint tells secrets apart. It is not the secret.`
          : t`Labelyard makes the secret in your browser and shows it once. It is stored sealed and can never be shown again.`}
      </p>
      {remove.isError ? (
        <p role="alert" className="font-bold text-bad">
          {errorText(remove.error)}
        </p>
      ) : null}
      <ModalDialog title={t`Remove the secret?`} alert isOpen={removing} onClose={() => setRemoving(false)}>
        <p>{t`Kept deliveries are refused until you set a new secret. The webhook is switched off with it, and the previous secret, if there is one, stops working too.`}</p>
        <div className="flex flex-wrap justify-end gap-3">
          <Button onPress={() => setRemoving(false)} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
          <Button
            isDisabled={remove.isPending}
            onPress={() =>
              remove.mutate(undefined, {
                onSettled: () => setRemoving(false),
              })
            }
            className={DANGER_BUTTON}
          >
            {t`Remove secret`}
          </Button>
        </div>
      </ModalDialog>
    </div>
  );
}

function SetupReminders() {
  const { t } = useLingui();
  return (
    <div role="group" aria-label={t`Settings in Kept`} className="flex flex-col gap-2 rounded-r2 bg-sunken p-3">
      <h4 className="font-bold">{t`Settings in Kept`}</h4>
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[max-content_minmax(0,1fr)]">
        <dt className="font-bold">{t`Where`}</dt>
        <dd>{t`Kept › Location settings › Label webhook › Set up a webhook.`}</dd>
        <dt className="font-bold">{t`Header name`}</dt>
        <dd>{t`Leave it empty. Labelyard checks the signature only, so the secret never travels over the network.`}</dd>
        <dt className="font-bold">{t`Private addresses`}</dt>
        <dd>{t`Labelyard on your home network? In Kept, Admin › Sign-up › Allow private addresses must be on.`}</dd>
        <dt className="font-bold">{t`Clocks`}</dt>
        <dd>{t`Both servers need the right time. Labelyard refuses a signature that is more than 5 minutes off.`}</dd>
      </dl>
    </div>
  );
}

function ConnectPanel({ status }: { status: KeptWebhook }) {
  const { t } = useLingui();
  const [dialog, setDialog] = useState<SecretMode | null>(null);
  return (
    <section aria-labelledby="kept-connect-heading" className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-col gap-1">
        <h3 id="kept-connect-heading" className="text-section font-bold">
          {t`Connect Kept`}
        </h3>
        <p className="text-ink-2">{t`Paste the address and the secret into Kept: Location settings › Label webhook.`}</p>
      </div>
      <Address url={status.url} />
      <SecretBlock status={status} onOpen={setDialog} />
      <SetupReminders />
      <div role="note" className="flex flex-col gap-1 rounded-r2 border border-line bg-sunken p-3">
        <strong>{t`Works without the Kept connection.`}</strong>
        <span>{t`Labels arrive and print without it. With the connection (Connection tab) the QR code uses your Kept web address and lines in the print inbox can be refreshed.`}</span>
      </div>
      {dialog ? <KeptSecretDialog key={dialog} mode={dialog} status={status} onClose={() => setDialog(null)} /> : null}
    </section>
  );
}

/** The default for a Kept label that no rule picks, the rules read only, the last calls. The Save button sits in the default panel. */
function RulesAndDefault() {
  const { t } = useLingui();
  const errorText = useErrorText();
  const rules = usePrintRules();
  const putDefault = usePutDefault();
  const printers = useAdminPrinters();
  const types = useDefaultSheetTypes();
  const [edit, setEdit] = useState<GrocyDefaultDraft | null>(null);
  const [saved, setSaved] = useState(false);
  const source = rules.data?.integrations.find((i) => i.integration === KEPT) ?? null;
  const list: readonly LabelPrinter[] | null = printers.isSuccess ? printers.data : null;
  const storedDraft = source ? draftOfDefault(source.default) : null;
  const draft = edit ?? storedDraft;
  const changed = edit !== null && storedDraft !== null && !sameDraft(edit, storedDraft);
  const blocked = draft !== null && defaultIssue(draft, list, types) === "sheet_type_required";

  const doSave = async (): Promise<boolean> => {
    setSaved(false);
    if (!changed || !source || !edit) return true;
    try {
      await putDefault.mutateAsync({ integration: KEPT, version: source.version, decision: decisionOfDraft(edit, source.default, list) });
      setEdit(null);
      setSaved(true);
      return true;
    } catch {
      return false;
    }
  };
  const guard = useUnsavedGuard(changed, { save: doSave, canSave: !blocked });
  const failure = putDefault.isError && !isRulesChanged(putDefault.error) ? errorText(putDefault.error) : null;
  const inbox = source?.default.target === "inbox";

  return (
    <>
      {rules.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {rules.isError ? <p role="alert">{t`The rules could not be loaded.`}</p> : null}
      {isRulesChanged(putDefault.error) ? <ReloadNotice onReload={() => (putDefault.reset(), setEdit(null))} /> : null}
      {source && storedDraft && draft ? (
        <>
          <DefaultDecisionPanel
            source={source}
            draft={draft}
            stored={storedDraft}
            onChange={(next) => {
              setSaved(false);
              setEdit(next);
            }}
            printers={list}
            types={types}
            printersFailed={printers.isError}
            texts={{
              title: t`Otherwise`,
              description: t`What happens to a Kept label that no rule picks. Rules are checked first, in order.`,
              presetHint: t`New setup: Kept labels wait in the print inbox until you add rules or change this.`,
              sheetTypeUnavailable: t`This sheet type is archived or no longer exists. Kept labels for it are refused.`,
              copiesFromSource: { value: t`As chosen in Kept`, hint: t`The person who presses Print in Kept picks the number. A rule cannot change it.` },
            }}
            footer={
              <div className="flex flex-wrap items-center gap-3">
                <Button isDisabled={!changed || blocked || putDefault.isPending} onPress={() => void doSave()} className={PRIMARY_BUTTON}>
                  {t`Save`}
                </Button>
                {failure ? (
                  <span role="alert" className="font-bold text-bad">
                    {failure}
                  </span>
                ) : saved ? (
                  <span role="status" className="text-small font-bold text-ok">
                    {t`Saved`}
                  </span>
                ) : null}
              </div>
            }
          />
          <RulesSummary
            newRule
            source={source}
            printers={list}
            texts={{
              title: t`Rules for Kept`,
              empty: (
                <div className="flex flex-col gap-3">
                  <p className="text-ink-2">{inbox ? t`No rules yet. Every Kept label waits in the print inbox. Examples you can build in the rule editor:` : t`No rules yet. Every Kept label follows the default above. Examples you can build in the rule editor:`}</p>
                  <ul className="flex flex-col gap-2">
                    <li className="rounded-r2 bg-sunken px-3 py-2">{t`Things go to the QL roll: kind is thing → print now on the roll.`}</li>
                    <li className="rounded-r2 bg-sunken px-3 py-2">{t`Rooms and areas go to the tape: kind is place and place kind is not shelf → print now on the P-touch.`}</li>
                    <li className="rounded-r2 bg-sunken px-3 py-2">{t`Boxes wait for a sheet: kind is container → print in the inbox, so several boxes fill one sheet.`}</li>
                  </ul>
                </div>
              ),
            }}
          />
        </>
      ) : null}
      {guard}
    </>
  );
}

/**
 * The "Label webhook" tab of Kept (1.9.0 P5a, #489): the switch, the address and the secret to paste into Kept, the
 * default for a label no rule picks, the rules read only and the last calls. The page never holds the secret: the hub
 * answers with a fingerprint, and the dialog shows a new secret once.
 */
export function KeptWebhookTab() {
  const { t } = useLingui();
  const query = useKeptWebhook();
  const status = query.data;
  return (
    <div data-testid="kept-webhook-tab" className="flex flex-col gap-5">
      {query.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {query.isError ? <p role="alert">{t`The webhook settings could not be loaded.`}</p> : null}
      {status ? (
        <>
          <StatusPanel status={status} />
          <ConnectPanel status={status} />
          <RulesAndDefault />
          <LastCalls rich integration={KEPT} empty={t`No calls yet. Deliveries from Kept and test results are listed here.`} />
        </>
      ) : null}
    </div>
  );
}
