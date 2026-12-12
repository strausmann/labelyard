// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { PANEL } from "../../ui";
import { useSaveSettings, type SettingView } from "../api";
import { useSettingsDraft, type DraftValue } from "../draft";
import { SaveFeedback, useErrorText } from "../feedback";
import { GrocyLabelSettings } from "../GrocyLabelSettings";
import { WithSettings } from "../sections";
import { SPOOLMAN_LABEL_KEYS, SpoolmanLabelFields } from "../SpoolmanLabelFields";
import type { IntegrationApp } from "./apps";
import { ACTION_BAR } from "./styles";
import { useUnsavedGuard } from "./useUnsavedGuard";

/** What an integration prints: Grocy's label settings, Spoolman's spool label fields. The other integrations have no Labels tab. */
export function LabelsTab({ app }: { app: IntegrationApp }) {
  return (
    <WithSettings>
      {(views) => (app === "grocy" ? <GrocyLabelSettings views={views} /> : app === "spoolman" ? <SpoolmanLabels views={views} /> : null)}
    </WithSettings>
  );
}

function SpoolmanLabels({ views }: { views: SettingView[] }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const draft = useSettingsDraft(views);
  const save = useSaveSettings();
  const [saved, setSaved] = useState(false);
  const { values, invalid } = draft.payload(SPOOLMAN_LABEL_KEYS);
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
    <div role="group" aria-labelledby="spoolman-label-heading" className={`${PANEL} flex flex-col gap-5`}>
      <h3 id="spoolman-label-heading" className="text-section font-bold">
        {t`Label fields`}
      </h3>
      <SpoolmanLabelFields draft={edited} />
      <div className={ACTION_BAR}>
        <Button isDisabled={!canSave || save.isPending} onPress={() => void doSave()} className={PRIMARY_BUTTON}>
          {t`Save`}
        </Button>
      </div>
      <SaveFeedback error={save.isError ? errorText(save.error) : null} saved={saved} />
      {guard}
    </div>
  );
}
