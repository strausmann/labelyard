// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { HINT } from "./controls";
import type { useSettingsDraft } from "./draft";
import { SettingField } from "./SettingField";

const PREFIX = "integrations.spoolman.label.";
const KEY_FIELDS = ["nozzle_field", "pressure_advance_field", "flow_ratio_field", "drying_temp_field", "drying_time_field"] as const;
const TITLE_SOURCE = `${PREFIX}title_source`;

/** The six settings of the spool label (#346): saved on the Labels tab, not part of the connection. */
export const SPOOLMAN_LABEL_KEYS: readonly string[] = [...KEY_FIELDS.map((f) => `${PREFIX}${f}`), TITLE_SOURCE];

/**
 * Which Spoolman extra fields the spool label reads, and what its black bar shows. The defaults match Spoolman's own
 * field names, so most people change nothing here. It has a tab of its own (the Labels tab of Spoolman's settings page),
 * so there is nothing to fold away. Edits go into the tab's draft and are saved with its Save button.
 */
export function SpoolmanLabelFields({ draft }: { draft: ReturnType<typeof useSettingsDraft> }) {
  const { t } = useLingui();
  const labels: Record<(typeof KEY_FIELDS)[number], string> = {
    nozzle_field: t`Nozzle temperature field`,
    pressure_advance_field: t`Pressure advance field`,
    flow_ratio_field: t`Flow ratio field`,
    drying_temp_field: t`Drying temperature field`,
    drying_time_field: t`Drying time field`,
  };
  const titleView = draft.view(TITLE_SOURCE);
  return (
    <div className="flex flex-col gap-5">
      <p className={`${HINT} m-0`}>{t`Keys of the extra fields in your Spoolman.`}</p>
      <div className="grid items-start gap-5 md:grid-cols-2">
        {KEY_FIELDS.map((field) => {
          const key = `${PREFIX}${field}`;
          const view = draft.view(key);
          return view ? (
            <SettingField key={key} view={view} label={labels[field]} value={draft.valueOf(key)} onChange={(v) => draft.set(key, v)} mono />
          ) : null;
        })}
      </div>
      {titleView ? (
        <SettingField
          view={titleView}
          label={t`Bar shows`}
          value={draft.valueOf(TITLE_SOURCE)}
          onChange={(v) => draft.set(TITLE_SOURCE, v)}
          choiceLabels={{ material: t`Material`, name: t`Filament name` }}
        />
      ) : null}
    </div>
  );
}
