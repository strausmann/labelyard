// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { Trans, useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { RelativeTime } from "../../shell/RelativeTime";
import { StatusBadge, type BadgeState } from "../../shell/StatusBadge";
import { useSheetTypes, type SheetTypeRead } from "../archive/api";
import { NoTypesInstalled } from "../archive/NoTypesInstalled";
import { useContentTypeLabel } from "../lookup/apps";
import type { ContentType } from "../lookup/cart";
import { typeLabel } from "../sheets/typeLabel";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { useAdminPrinters, useSaveSettings, type SettingView } from "./api";
import { HINT, LABEL, SelectField } from "./controls";
import { useSettingsDraft, type DraftValue } from "./draft";
import { SaveFeedback, useErrorText } from "./feedback";
import {
  GROCY_LABEL_ENABLED_KEY,
  MAX_DEFAULT_COPIES,
  KEEP_LAYOUT,
  decisionOfDraft,
  defaultIssue,
  defaultNeedsSheetType,
  draftOfDefault,
  grocyConfigBlock,
  isLoopbackUrl,
  labelPrinterOptions,
  sameDraft,
  type GrocyDefaultDraft,
  type LabelPrinter,
} from "./grocyLabel";
import { isRulesChanged, usePrintRules, usePutDefault, useWebhookCalls, type IntegrationRules, type WebhookCallSummary } from "./rules/api";
import { ReloadNotice, Sentence } from "./rules/parts";
import { Segmented } from "./rules/RuleEditor";
import { ruleSummary } from "./rules/ruleSummary";
import { useOutcomeName, useRuleWords } from "./rules/useRuleWords";
import { SettingField } from "./SettingField";
import { ACTION_BAR } from "./integrations/styles";
import { useUnsavedGuard } from "./integrations/useUnsavedGuard";

const GROCY = "grocy";
const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const ICON_STEP = `press flex size-11 items-center justify-center rounded-r2 border border-line-strong bg-surface text-lg font-bold text-ink data-[disabled]:opacity-40 ${FOCUS}`;

function ConfigBlock({ publicUrl }: { publicUrl: string }) {
  const { t } = useLingui();
  const [copy, setCopy] = useState<"idle" | "done" | "failed">("idle");
  const block = grocyConfigBlock(publicUrl);
  async function copyBlock() {
    try {
      await navigator.clipboard.writeText(block);
      setCopy("done");
    } catch {
      setCopy("failed");
    }
  }
  return (
    <div role="group" aria-labelledby="grocy-config-heading" className="flex min-w-0 flex-col gap-3">
      <h4 id="grocy-config-heading" className="font-bold">
        {t`In Grocy's config.php`}
      </h4>
      <p className="text-ink">
        <Trans>
          Add these lines to Grocy's <code className="font-mono">data/config.php</code> and replace{" "}
          <code className="font-mono">&lt;print-key&gt;</code> with an API key of this hub.
        </Trans>
      </p>
      {publicUrl.trim() === "" ? (
        <p className={HINT}>{t`No public URL is set for this hub, so the address starts with <public-url>. Set LABELYARD_PUBLIC_URL in the container.`}</p>
      ) : isLoopbackUrl(publicUrl) ? (
        <p className={HINT}>
          {t`This address points to the hub's own machine (localhost), which Grocy's server cannot reach. Replace the part before /api/v1/ with an address Grocy reaches: the hub's address in your network, or its container name when both run in the same Docker network.`}
        </p>
      ) : null}
      {/* A long line scrolls inside the block; the keyboard reaches it to scroll it. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <pre role="region" tabIndex={0} aria-label={t`Lines for Grocy's config.php`} className="max-w-full overflow-x-auto rounded-r2 bg-sunken p-3 font-mono text-small text-ink">
        <code>{block}</code>
      </pre>
      <div className="flex flex-wrap items-center gap-3">
        <Button onPress={() => void copyBlock()} className={SECONDARY_BUTTON}>
          {t`Copy lines`}
        </Button>
        <span role="status" className="text-small text-ink-2">
          {copy === "done" ? t`Copied` : copy === "failed" ? t`Copy failed. Select the lines and copy them by hand.` : ""}
        </span>
      </div>
      <div className="flex flex-col gap-2 rounded-r2 bg-sunken p-3">
        <StatusBadge state="warn" label={t`About the key`} />
        <p className="text-ink">
          {t`Use a key with the print scope, restricted to the label printer. Grocy writes the address with the key to its own log, and shows it to the Grocy user when the hub refuses a label or does not answer within 2 seconds.`}
        </p>
        <p className="text-ink">
          <Trans>
            Create the key under{" "}
            <Link to="/settings/access" className="text-link underline underline-offset-2">
              Access and keys
            </Link>
            .
          </Trans>
        </p>
      </div>
    </div>
  );
}


/** The default decision: what happens to a Grocy label that no rule picks. */
function DefaultFields({
  source,
  draft,
  onChange,
  printers,
  types,
}: {
  source: IntegrationRules;
  draft: GrocyDefaultDraft;
  onChange: (next: GrocyDefaultDraft) => void;
  printers: readonly LabelPrinter[] | null;
  types: readonly SheetTypeRead[] | null;
}) {
  const { t } = useLingui();
  const contentType = useContentTypeLabel();
  const issue = defaultIssue(draft, printers, types);
  const showSheetType = defaultNeedsSheetType(draft, printers);
  const active = (types ?? []).filter((type) => type.archived_at === null);
  const typeOptions = active.map((type) => ({ id: type.key, label: typeLabel(type), description: type.key }));
  // A stored type that is archived or gone stays visible as it is: no silent fallback.
  if (draft.sheetType !== "" && !active.some((type) => type.key === draft.sheetType)) typeOptions.push({ id: draft.sheetType, label: draft.sheetType, description: draft.sheetType });
  const printerOptions = labelPrinterOptions(printers, draft.printer, t`First enabled tape printer`, (slug) => t`${slug} (not available)`, { tape: t`Tape printers`, page: t`Page printers` });
  const layouts = source.layouts.map((l) => ({ id: l, label: contentType(l as ContentType) }));
  if (draft.layout === KEEP_LAYOUT) layouts.push({ id: KEEP_LAYOUT, label: t`Stored layout (kept as it is)` });
  else if (draft.layout !== "" && !source.layouts.includes(draft.layout)) layouts.push({ id: draft.layout, label: draft.layout });
  const layoutOptions = [{ id: "", label: t`Hub default` }, ...layouts];
  return (
    <div className="flex flex-col gap-4">
      <Segmented
        label={t`What happens`}
        value={draft.target}
        onChange={(target) => onChange({ ...draft, target: target as GrocyDefaultDraft["target"] })}
        options={[
          { id: "print_now", label: t`Print now` },
          { id: "inbox", label: t`Print in the inbox` },
        ]}
      />
      <div className="grid gap-4 md:grid-cols-2">
        {draft.target === "print_now" ? (
          <SelectField
            label={t`Printer`}
            value={draft.printer}
            options={printerOptions}
            // A printer change drops the sheet type unless the new printer needs one: a type belongs to a page printer.
            onChange={(printer) => onChange({ ...draft, printer, sheetType: printer === draft.printer ? draft.sheetType : "" })}
          />
        ) : null}
        {showSheetType ? (
          <div className="flex min-w-0 flex-col gap-2">
            <SelectField
              label={t`Sheet type`}
              value={draft.sheetType}
              options={typeOptions}
              onChange={(sheetType) => onChange({ ...draft, sheetType })}
              placeholder={t`Choose a sheet type`}
              isInvalid={issue !== undefined}
              errorMessage={issue === "sheet_type_unavailable" ? t`This sheet type is archived or no longer exists. Grocy labels for it are refused.` : t`Choose a sheet type for this page printer.`}
            />
            <p className={HINT}>{t`A label takes the next free cell of the fullest started sheet of this type, else a new sheet.`}</p>
            {types !== null && types.length === 0 ? <NoTypesInstalled /> : null}
          </div>
        ) : null}
        <SelectField label={t`Layout`} value={draft.layout} options={layoutOptions} onChange={(layout) => onChange({ ...draft, layout })} />
        <div role="group" aria-label={t`Copies`} className="flex flex-col gap-1.5">
          <span className={LABEL} aria-hidden="true">
            {t`Copies`}
          </span>
          <div className="flex items-center gap-2">
            <Button aria-label={t`Fewer copies`} isDisabled={draft.copies <= 1} onPress={() => onChange({ ...draft, copies: draft.copies - 1 })} className={ICON_STEP}>
              −
            </Button>
            <span className="min-w-8 text-center font-bold tabular-nums">{draft.copies}</span>
            <Button aria-label={t`More copies`} isDisabled={draft.copies >= MAX_DEFAULT_COPIES} onPress={() => onChange({ ...draft, copies: draft.copies + 1 })} className={ICON_STEP}>
              +
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

/** The Grocy rules, read only and in order; they are edited on the rules page. */
function RulesSummary({ source, printers }: { source: IntegrationRules; printers: readonly LabelPrinter[] | null }) {
  const { t } = useLingui();
  const words = useRuleWords();
  const count = source.rules.length;
  const prefix = `${source.display_name} · `;
  return (
    <section aria-labelledby="grocy-rules-heading" className={`${PANEL} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="grocy-rules-heading" className="text-section font-bold">
          {t`Rules for Grocy`}
        </h3>
        <Link to="/settings/rules" search={{ integration: source.integration }} className={`${SECONDARY_BUTTON} shrink-0`}>
          {t`Edit rules`}
        </Link>
      </div>
      {count === 0 ? (
        <p className="text-ink-2">{t`No rules yet. Every Grocy label follows the default above.`}</p>
      ) : (
        <>
          <p className="text-ink-2">{plural(count, { one: "# rule, checked in this order. The first one that fits a label decides.", other: "# rules, checked in this order. The first one that fits a label decides." })}</p>
          <ol aria-label={t`Rules for Grocy`} className="flex flex-col gap-2">
            {source.rules.map((rule, index) => {
              const full = ruleSummary(rule, source, printers, words);
              const sentence = full.startsWith(prefix) ? full.slice(prefix.length) : full;
              const named = rule.name !== null && rule.name !== "";
              return (
                <li key={rule.id} className={`grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 rounded-r2 px-3 py-2 ${rule.enabled ? "bg-sunken" : "bg-sunken opacity-70"}`}>
                  <span aria-hidden="true" className="font-bold text-ink-2">
                    {index + 1}
                  </span>
                  <div className="flex min-w-0 flex-col gap-1">
                    <span className="break-words">
                      {named ? <b>{rule.name} · </b> : null}
                      <Sentence text={sentence} />
                    </span>
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      {rule.source === "migration" ? <StatusBadge state="idle" label={t`Migrated from Grocy label settings`} /> : null}
                      {rule.outcome.kind === "skip" ? <StatusBadge state="idle" label={t`Do not print`} /> : null}
                      {!rule.enabled ? <StatusBadge state="idle" label={t`Switched off`} /> : null}
                      {rule.unreachable ? <StatusBadge state="warn" label={t`Never reached`} /> : null}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </section>
  );
}

function callState(outcome: string | null): BadgeState {
  return outcome === "printed" ? "ok" : outcome === "rejected" ? "bad" : "idle";
}

function LastCalls() {
  const { t } = useLingui();
  const calls = useWebhookCalls(GROCY, 5);
  const outcome = useOutcomeName();
  const detail = (call: WebhookCallSummary): string => {
    if (call.outcome === "parked") return t`Waiting in the inbox`;
    if (call.outcome === "printed") return t`Printed`;
    if (call.outcome === "skipped") return t`Not printed: a rule says so`;
    return call.reason ?? "";
  };
  return (
    <section aria-labelledby="grocy-calls-heading" className={`${PANEL} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="grocy-calls-heading" className="text-section font-bold">
          {t`Last calls`}
        </h3>
        <Link to="/settings/webhook-log" className={`${SECONDARY_BUTTON} shrink-0`}>
          {t`Open the call log`}
        </Link>
      </div>
      {calls.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {calls.isError ? <p className={HINT}>{t`The recorded calls could not be loaded.`}</p> : null}
      {calls.data && calls.data.length === 0 ? <p className="text-ink-2">{t`No calls yet.`}</p> : null}
      {calls.data && calls.data.length > 0 ? (
        <ul aria-label={t`Last calls`} className="flex flex-col gap-2">
          {calls.data.slice(0, 5).map((call) => (
            <li key={call.id} className="grid grid-cols-[auto_auto_minmax(0,1fr)] items-baseline gap-x-3 text-small">
              <RelativeTime iso={call.received_at} />
              <StatusBadge state={callState(call.outcome)} label={outcome(call.outcome)} />
              <span className="break-words text-ink-2">{detail(call)}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** The default panel: the decision for a label no rule picks. The Save bar of the tab is not in it (see the tab's root). */
function DefaultPanel({
  source,
  draft,
  stored,
  onChange,
  printers,
  types,
  printersFailed,
}: {
  source: IntegrationRules;
  draft: GrocyDefaultDraft;
  stored: GrocyDefaultDraft;
  onChange: (next: GrocyDefaultDraft) => void;
  printers: readonly LabelPrinter[] | null;
  types: readonly SheetTypeRead[] | null;
  printersFailed: boolean;
}) {
  const { t } = useLingui();
  return (
    <section aria-labelledby="grocy-default-heading" className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-col gap-1">
        <h3 id="grocy-default-heading" className="text-section font-bold">
          {t`Default`}
        </h3>
        <p className="text-ink-2">{t`What happens to a Grocy label that no rule picks. Rules are checked first, in order.`}</p>
        {source.preset && sameDraft(draft, stored) ? <p className={HINT}>{t`No default is saved yet. Until you save one, a label that no rule picks waits in the inbox.`}</p> : null}
      </div>
      <DefaultFields source={source} draft={draft} onChange={onChange} printers={printers} types={types} />
      {printersFailed ? <p className={HINT}>{t`The printers could not be loaded. A saved printer is shown by its short name.`}</p> : null}
    </section>
  );
}

/** Grocy's labels (#281, P3): the switch, the default for a label no rule picks, the rules read only, the config.php lines and the last calls. */
export function GrocyLabelSettings({ views }: { views: SettingView[] }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const settings = useSettingsDraft(views);
  const saveSettings = useSaveSettings();
  const rules = usePrintRules();
  const putDefault = usePutDefault();
  const printers = useAdminPrinters();
  // Archived ones too: a stored type that is archived must be told apart from one that is gone.
  const sheetTypes = useSheetTypes({ include_archived: true });
  const [edit, setEdit] = useState<GrocyDefaultDraft | null>(null);
  const [saved, setSaved] = useState(false);

  const enabledView = settings.view(GROCY_LABEL_ENABLED_KEY);
  const source = rules.data?.integrations.find((i) => i.integration === GROCY) ?? null;
  // Until the list has arrived nothing says a saved printer is unavailable, so it is shown as it is.
  const list: readonly LabelPrinter[] | null = printers.isSuccess ? printers.data : null;
  const types: readonly SheetTypeRead[] | null = sheetTypes.isSuccess ? sheetTypes.data : null;

  const { values, invalid } = settings.payload([GROCY_LABEL_ENABLED_KEY]);
  const storedDraft = source ? draftOfDefault(source.default) : null;
  const draft = edit ?? storedDraft;
  const defaultChanged = edit !== null && storedDraft !== null && !sameDraft(edit, storedDraft);
  const changed = Object.keys(values).length > 0 || defaultChanged;
  const blocked = draft !== null && defaultIssue(draft, list, types) === "sheet_type_required";

  const doSave = async (): Promise<boolean> => {
    setSaved(false);
    try {
      if (Object.keys(values).length > 0) {
        const sent = Object.keys(values);
        await saveSettings.mutateAsync(values);
        settings.clear(sent);
      }
      if (defaultChanged && source && edit) {
        await putDefault.mutateAsync({ integration: GROCY, version: source.version, decision: decisionOfDraft(edit, source.default, list) });
        setEdit(null);
      }
      setSaved(true);
      return true;
    } catch {
      return false;
    }
  };
  const guard = useUnsavedGuard(changed, { save: doSave, canSave: invalid.length === 0 && !blocked });
  if (!enabledView) return null;
  const enabled = Boolean(enabledView.value);
  const publicUrl = String(settings.view("general.public_url")?.value ?? "");
  const pending = saveSettings.isPending || putDefault.isPending;
  const failure = saveSettings.isError ? errorText(saveSettings.error) : putDefault.isError && !isRulesChanged(putDefault.error) ? errorText(putDefault.error) : null;
  const moved = source?.rules.filter((r) => r.source === "migration").length ?? 0;

  const bar = (
    <div className={ACTION_BAR}>
      <Button isDisabled={!changed || invalid.length > 0 || blocked || pending} onPress={() => void doSave()} className={PRIMARY_BUTTON}>
        {t`Save`}
      </Button>
      <SaveFeedback error={failure} saved={saved} />
    </div>
  );

  return (
    <div className="flex flex-col gap-5">
      <div role="group" aria-labelledby="grocy-label-heading" className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="grocy-label-heading" className="text-section font-bold">
              {t`Grocy labels`}
            </h3>
            <StatusBadge state={enabled ? "ok" : "idle"} label={enabled ? t`On` : t`Off`} />
          </div>
          <p className="text-ink-2">{t`Grocy can send its own labels to this hub: products, stock entries, chores, batteries and recipes. The default and the rules below decide what happens to each one.`}</p>
        </div>
        <SettingField
          view={enabledView}
          label={t`Print Grocy's labels`}
          value={settings.valueOf(GROCY_LABEL_ENABLED_KEY)}
          onChange={(value: DraftValue) => {
            setSaved(false);
            settings.set(GROCY_LABEL_ENABLED_KEY, value);
          }}
          description={t`While this is off, the hub refuses labels from Grocy.`}
        />
      </div>

      {moved > 0 ? (
        <div role="note" className="flex flex-col gap-1 rounded-r2 border border-line bg-sunken p-3">
          <strong>{t`Your earlier settings were moved.`}</strong>
          <span>{t`The old per-label-type table became the default below and ${moved} rules marked “Migrated”. Labels print exactly as before.`}</span>
        </div>
      ) : null}

      {rules.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {rules.isError ? <p role="alert">{t`The rules could not be loaded.`}</p> : null}
      {isRulesChanged(putDefault.error) ? <ReloadNotice onReload={() => (putDefault.reset(), setEdit(null))} /> : null}
      {source && storedDraft && draft ? (
        <>
          <DefaultPanel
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
          />
          <RulesSummary source={source} printers={list} />
        </>
      ) : null}

      <ConfigBlock publicUrl={publicUrl} />
      <LastCalls />
      {/* The last child of the tab: a sticky bar holds to the bottom of the view only while its parent is in view, and the tab
          is the one parent that spans the switch above and the default below, so Save stays in reach wherever the page is
          scrolled and with the keyboard up (390 x 500), not only while the default panel is on screen. */}
      {bar}
      {guard}
    </div>
  );
}
