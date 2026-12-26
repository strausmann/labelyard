// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { InfoIcon } from "../../../shell/icons";
import { PANEL, SECTION_HEADING } from "../../ui";
import { SwitchField } from "../controls";
import { INTEGRATION_NAMES, type IntegrationApp } from "./apps";

/**
 * "Item details": the person-names switch of an integration (ADR 0080, D10). Shown only for an integration whose entry
 * in `/api/v1/info` lists a person fact; the caller decides that. The value is part of the page's draft, so it is saved
 * with the page's Save button and takes part in the unsaved-changes guard. The setting has no environment variable, so
 * it is never locked.
 *
 * The words differ from the approved mockup (p4-04) on purpose: the switch does not change what a search result shows,
 * it changes what a search finds (a person's name finds their assets only with the switch on).
 */
export function ItemDetailsPanel({ app, value, onChange }: { app: IntegrationApp; value: boolean; onChange: (value: boolean) => void }) {
  const { t } = useLingui();
  const name = INTEGRATION_NAMES[app];
  // Grocy's person is the user who is next up for a chore; the others name who an asset is checked out to.
  const chore = app === "grocy";
  const what = value
    ? chore
      ? t`On: chore pages show who is next up for a chore.`
      : t`On: item pages show who an asset is checked out to, and searching for a person's name finds their assets.`
    : chore
      ? t`Off: chore pages hide who is next up for a chore. Names are personal data.`
      : t`Off: item pages hide who an asset is checked out to, and the search does not look at who has an asset. Names are personal data.`;
  const scope = value
    ? t`Applies to everyone who can look up ${name} items. Pages that are already open follow when they load again.`
    : chore
      ? t`Applies to everyone who can look up ${name} items. Everything else about the chore stays visible. Pages that are already open follow when they load again.`
      : t`Applies to everyone who can look up ${name} items. Everything else about the item stays visible. Pages that are already open follow when they load again.`;
  return (
    <section aria-labelledby={`${app}-item-details`} className={`${PANEL} flex flex-col gap-3`}>
      <h2 id={`${app}-item-details`} className={SECTION_HEADING}>
        {t`Item details`}
      </h2>
      <SwitchField
        label={t`Show person names`}
        isSelected={value}
        onChange={onChange}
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
