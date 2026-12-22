// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { InfoIcon } from "../../../shell/icons";
import { PANEL, SECTION_HEADING } from "../../ui";
import { SwitchField } from "../controls";
import type { SettingView } from "../api";
import { INTEGRATION_NAMES, type IntegrationApp } from "./apps";

/**
 * "Item details": the person-names switch of an integration (ADR 0080, D10). Shown only for an integration whose entry
 * in `/api/v1/info` lists a person fact; the caller decides that and passes the setting. The value is part of the page's
 * draft, so it is saved with the page's Save button and takes part in the unsaved-changes guard.
 */
export function ItemDetailsPanel({ app, view, value, onChange }: { app: IntegrationApp; view: SettingView; value: boolean; onChange: (value: boolean) => void }) {
  const { t } = useLingui();
  const name = INTEGRATION_NAMES[app];
  // Grocy's person is the user a chore's next run is assigned to; the others name who an asset is checked out to.
  const chore = app === "grocy";
  const what = value
    ? chore
      ? t`On: chore pages show who the next run is assigned to.`
      : t`On: item pages and search results show who an asset is checked out to.`
    : chore
      ? t`Off: chore pages hide who the next run is assigned to. Names are personal data.`
      : t`Off: item pages and search results hide who an asset is checked out to. Names are personal data.`;
  const scope = value
    ? t`Applies to everyone who can look up ${name} items, from the next page load.`
    : chore
      ? t`Applies to everyone who can look up ${name} items. Everything else about the chore stays visible.`
      : t`Applies to everyone who can look up ${name} items. Everything else about the item stays visible.`;
  return (
    <section aria-labelledby={`${app}-item-details`} className={`${PANEL} flex flex-col gap-3`}>
      <h2 id={`${app}-item-details`} className={SECTION_HEADING}>
        {t`Item details`}
      </h2>
      <SwitchField
        label={t`Show person names`}
        isSelected={value}
        onChange={onChange}
        isDisabled={view.locked}
        description={
          <>
            <span className="block">{what}</span>
            <span className="mt-1 flex items-start gap-1.5 text-ink-2">
              {value ? <InfoIcon width={16} height={16} className="mt-0.5 shrink-0" /> : null}
              <span>{scope}</span>
            </span>
          </>
        }
      />
    </section>
  );
}
