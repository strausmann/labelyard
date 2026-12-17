// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { SECONDARY_BUTTON } from "../../ui";
import { PANEL } from "../../ui";
import { useSaveSettings, type SettingView } from "../api";
import { useSettingsDraft, type DraftValue } from "../draft";
import { SaveFeedback, useErrorText } from "../feedback";
import { GrocyLabelSettings } from "../GrocyLabelSettings";
import { WithSettings } from "../sections";
import { SPOOLMAN_LABEL_KEYS, SpoolmanLabelFields } from "../SpoolmanLabelFields";
import type { IntegrationApp } from "./apps";
import { KEPT_LABEL_KEYS, KeptLabelFormat } from "./KeptLabelFormat";
import { ACTION_BAR } from "./styles";
import { useUnsavedGuard } from "./useUnsavedGuard";

/** What an integration prints: Grocy's label settings, Spoolman's spool label fields, Kept's style per kind. The other integrations have no Labels tab. */
export function LabelsTab({ app }: { app: IntegrationApp }) {
  return (
    <WithSettings>
      {(views) => (app === "grocy" ? <GrocyLabelSettings views={views} /> : app === "spoolman" ? <SpoolmanLabels views={views} /> : app === "kept" ? <KeptLabels views={views} /> : null)}
    </WithSettings>
  );
}

function SpoolmanLabels({ views }: { views: SettingView[] }) {
  const { t } = useLingui();
  return (
    <LabelsForm views={views} keys={SPOOLMAN_LABEL_KEYS} id="spoolman-label-heading" heading={t`Label fields`}>
      {(draft) => <SpoolmanLabelFields draft={draft} />}
    </LabelsForm>
  );
}

function KeptLabels({ views }: { views: SettingView[] }) {
  const { t } = useLingui();
  return (
    <LabelsForm views={views} keys={KEPT_LABEL_KEYS} id="kept-label-heading" heading={t`Label format`} cancel>
      {(draft) => <KeptLabelFormat draft={draft} />}
    </LabelsForm>
  );
}

function LabelsForm({ views, keys, id, heading, cancel, children }: { views: SettingView[]; keys: readonly string[]; id: string; heading: string; cancel?: boolean; children: (draft: ReturnType<typeof useSettingsDraft>) => React.ReactNode }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const draft = useSettingsDraft(views);
  const save = useSaveSettings();
  const [saved, setSaved] = useState(false);
  const { values, invalid } = draft.payload(keys);
  const dirty = Object.keys(values).length > 0;
  const canSave = dirty && invalid.length === 0;

  const doSave = () =>
    new Promise<boolean>((resolve) => {
      setSaved(false);
      // Only what this save sent is settled by it; an edit made while it is on its way stays in the draft.
      const sent = Object.keys(values);
      save.mutate(values, {
        onSuccess: () => {
          draft.clear(sent);
          setSaved(true);
          resolve(true);
        },
        onError: () => resolve(false),
      });
    });
  const guard = useUnsavedGuard(dirty, { save: doSave, canSave });
  // An edit starts a new save: the notice of the last one goes away.
  const edited = { ...draft, set: (key: string, value: DraftValue) => (setSaved(false), draft.set(key, value)) };

  return (
    <div role="group" aria-labelledby={id} className={`${PANEL} flex flex-col gap-5`}>
      <h3 id={id} className="text-section font-bold">
        {heading}
      </h3>
      {children(edited)}
      <div className={ACTION_BAR}>
        <Button isDisabled={!canSave || save.isPending} onPress={() => void doSave()} className={PRIMARY_BUTTON}>
          {t`Save`}
        </Button>
        {cancel ? (
          <Button isDisabled={!dirty || save.isPending} onPress={() => (draft.clear(), setSaved(false), save.reset())} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
        ) : null}
      </div>
      <SaveFeedback error={save.isError ? errorText(save.error) : null} saved={saved} />
      {guard}
    </div>
  );
}
