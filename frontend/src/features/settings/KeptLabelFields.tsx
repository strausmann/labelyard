// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useKeptStyleLabel } from "../lookup/apps";
import { HINT } from "./controls";
import type { useSettingsDraft } from "./draft";
import { SettingField } from "./SettingField";

const KINDS = ["container", "place", "thing"] as const;
const FIELDS = ["style", "orientation", "classic_content_type", "classic_layout_preset"] as const;
const keyOf = (kind: string, field: string) => `integrations.kept.label.${kind}.${field}`;

/** The settings of the Kept label (style, direction, Classic's two values) per kind: saved on the Labels tab. */
export const KEPT_LABEL_KEYS: readonly string[] = KINDS.flatMap((kind) => FIELDS.map((field) => keyOf(kind, field)));

/**
 * An interim control for the Kept label per kind, as plain selects over the registry's choices (the cards of the style
 * choice replace it). Classic's content type and preset only matter with the Classic style.
 */
export function KeptLabelFields({ draft }: { draft: ReturnType<typeof useSettingsDraft> }) {
  const { t } = useLingui();
  const styleName = useKeptStyleLabel();
  const kindNames: Record<(typeof KINDS)[number], string> = { container: t`Box`, place: t`Place`, thing: t`Thing` };
  const fieldNames: Record<(typeof FIELDS)[number], string> = {
    style: t`Style`,
    orientation: t`Direction`,
    classic_content_type: t`Classic: content`,
    classic_layout_preset: t`Classic: layout`,
  };
  const choiceLabels: Record<(typeof FIELDS)[number], Record<string, string>> = {
    style: Object.fromEntries(["kept", "name_first", "headline", "kind_bar", "tower", "classic"].map((s) => [s, styleName(s)])),
    orientation: { auto: t`Automatic`, across: t`Across (stacked)`, along: t`Along (side by side)` },
    classic_content_type: {
      qr_only: t`QR code only`,
      qr_one_line: t`QR code and code`,
      qr_two_lines: t`QR code, code and title`,
      qr_three_lines: t`QR code, code, title and detail`,
    },
    classic_layout_preset: { compact: t`Compact`, small_qr: t`Small QR code`, standard: t`Standard` },
  };
  return (
    <div className="flex flex-col gap-6">
      <p className={`${HINT} m-0`}>{t`The label of each kind of Kept item: its style and direction. Classic is the label of version 1.9.0-rc.2.`}</p>
      {KINDS.map((kind) => (
        <fieldset key={kind} className="m-0 flex flex-col gap-3 border-0 p-0">
          <legend className="mb-2 font-bold">{kindNames[kind]}</legend>
          <div className="grid items-start gap-5 md:grid-cols-2">
            {FIELDS.map((field) => {
              const key = keyOf(kind, field);
              const view = draft.view(key);
              return view ? (
                <SettingField
                  key={key}
                  view={view}
                  label={`${kindNames[kind]}: ${fieldNames[field]}`}
                  value={draft.valueOf(key)}
                  onChange={(v) => draft.set(key, v)}
                  choiceLabels={choiceLabels[field]}
                />
              ) : null;
            })}
          </div>
        </fieldset>
      ))}
    </div>
  );
}
