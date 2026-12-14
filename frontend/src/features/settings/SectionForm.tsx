// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { useSaveSettings, type SettingView } from "./api";
import { useSettingsDraft } from "./draft";
import { SaveFeedback, useErrorText } from "./feedback";
import { SettingField } from "./SettingField";

export interface FieldSpec {
  key: string;
  label: string;
  description?: string;
  choiceLabels?: Record<string, string>;
  /** One short explanation per choice of an enum: all of them are listed under the field, the current one marked. */
  choiceHelp?: Record<string, string>;
}

/** A plain settings form: some fields, one Save that sends only what changed. */
export function SectionForm({ views, fields }: { views: SettingView[]; fields: FieldSpec[] }) {
  const { t } = useLingui();
  const errorText = useErrorText();
  const draft = useSettingsDraft(views);
  const save = useSaveSettings();
  const [saved, setSaved] = useState(false);
  const keys = fields.map((f) => f.key);
  const { values, invalid } = draft.payload(keys);
  const dirty = Object.keys(values).length > 0 || invalid.length > 0;

  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={(event) => {
        event.preventDefault();
        setSaved(false);
        save.mutate(values, {
          onSuccess: () => {
            draft.clear(keys);
            setSaved(true);
          },
        });
      }}
    >
      <div className="grid items-start gap-5 md:grid-cols-2">
      {fields.map((field) => {
        const view = views.find((v) => v.key === field.key);
        if (!view) return null;
        const control = (
          <SettingField
            key={field.key}
            view={view}
            label={field.label}
            description={field.description}
            choiceLabels={field.choiceLabels}
            value={draft.valueOf(field.key)}
            onChange={(value) => {
              setSaved(false);
              draft.set(field.key, value);
            }}
          />
        );
        if (!field.choiceHelp) return control;
        const current = String(draft.valueOf(field.key));
        return (
          <div key={field.key} className="flex flex-col gap-3 md:col-span-2">
            {control}
            <ul aria-label={t`What each choice does`} className="flex flex-col gap-2 text-small text-ink-2">
              {Object.entries(field.choiceHelp).map(([choice, help]) => (
                // Not by colour alone: the current choice also carries a bar and the words "Current choice".
                <li
                  key={choice}
                  data-current={choice === current || undefined}
                  aria-current={choice === current || undefined}
                  className={choice === current ? "border-l-2 border-accent pl-2 text-ink" : "border-l-2 border-transparent pl-2"}
                >
                  <strong className="font-bold">{field.choiceLabels?.[choice] ?? choice}</strong>
                  {choice === current ? <span className="font-bold">{` (${t`Current choice`})`}</span> : null}
                  {": "}
                  {help}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      </div>
      <div className="flex flex-col gap-2">
        <div>
          <Button type="submit" isDisabled={!dirty || invalid.length > 0 || save.isPending} className={PRIMARY_BUTTON}>
            {t`Save`}
          </Button>
        </div>
        <SaveFeedback error={save.isError ? errorText(save.error) : invalid.length > 0 ? t`Enter a valid number.` : null} saved={saved} />
      </div>
    </form>
  );
}
