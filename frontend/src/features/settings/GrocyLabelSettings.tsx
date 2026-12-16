// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans, useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { StatusBadge } from "../../shell/StatusBadge";
import { useSheetTypes, type SheetTypeRead } from "../archive/api";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { useAdminPrinters, useSaveSettings, type SettingView } from "./api";
import { HINT } from "./controls";
import { useSettingsDraft, type DraftValue } from "./draft";
import { SaveFeedback, useErrorText } from "./feedback";
import {
  GROCY_LABEL_ENABLED_KEY,
  decisionOfDraft,
  defaultIssue,
  draftOfDefault,
  grocyConfigBlock,
  isLoopbackUrl,
  sameDraft,
  type GrocyDefaultDraft,
  type LabelPrinter,
} from "./grocyLabel";
import { isRulesChanged, usePrintRules, usePutDefault } from "./rules/api";
import { ReloadNotice } from "./rules/parts";
import { SettingField } from "./SettingField";
import { DefaultDecisionPanel } from "./integrations/shared/DefaultDecisionPanel";
import { LastCalls } from "./integrations/shared/LastCalls";
import { RulesSummary } from "./integrations/shared/RulesSummary";
import { ACTION_BAR } from "./integrations/styles";
import { useUnsavedGuard } from "./integrations/useUnsavedGuard";

const GROCY = "grocy";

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
          <DefaultDecisionPanel
            texts={{
              title: t`Default`,
              description: t`What happens to a Grocy label that no rule picks. Rules are checked first, in order.`,
              presetHint: t`No default is saved yet. Until you save one, a label that no rule picks waits in the inbox.`,
              sheetTypeUnavailable: t`This sheet type is archived or no longer exists. Grocy labels for it are refused.`,
            }}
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
          <RulesSummary source={source} printers={list} texts={{ title: t`Rules for Grocy`, empty: <p className="text-ink-2">{t`No rules yet. Every Grocy label follows the default above.`}</p> }} />
        </>
      ) : null}

      <ConfigBlock publicUrl={publicUrl} />
      <LastCalls integration={GROCY} empty={t`No calls yet.`} />
      {/* The last child of the tab: a sticky bar holds to the bottom of the view only while its parent is in view, and the tab
          is the one parent that spans the switch above and the default below, so Save stays in reach wherever the page is
          scrolled and with the keyboard up (390 x 500), not only while the default panel is on screen. */}
      {bar}
      {guard}
    </div>
  );
}
