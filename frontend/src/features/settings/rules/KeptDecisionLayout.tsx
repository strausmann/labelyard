// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { KEPT_STYLES } from "../../lookup/apps";
import { keptChoiceOf, keptDirectionOf, KeptDirectionControl, keptStyleLayout, useClassicOptions, useKeptStyleNames, useKeptStyleOptions, type KeptClassic, type KeptDirection } from "../../lookup/keptStyle";
import { HINT, LABEL, SelectField } from "../controls";
import type { IntegrationRules } from "./api";

/**
 * The layout of a decision of a source of styles (Kept), mockup P5b-5: the six styles, Classic's content type and preset,
 * and the direction. A rule cannot know which tape, roll or sheet cell will be loaded when it fires, so the direction has
 * no disabled states here (only the Tower is fixed): the hub resolves style and direction for the medium when it prints.
 *
 * The layout is the stored object itself until a person chooses something, so opening and saving a rule never rewrites it
 * (a migrated Classic rule keeps its content type and its missing preset). `undefined` names no layout: the decision takes
 * the integration default's layout, and where that names none either, the kind's own format prints.
 */
export type KeptLayoutValue = Record<string, unknown> | undefined;

/** The entries that stand for "no layout" and for a stored layout this build has no control for. */
const KIND_DEFAULT = "";
const PREVIOUS = "__previous_layout";

/** Classic's content types and presets as the rules read offers them (the hub's lists), and the first of each. */
function useClassic(source: IntegrationRules) {
  const options = useClassicOptions(source.classic_content_types, source.classic_presets);
  const fresh: KeptClassic = { content_type: options.contentTypes[0]!.id, layout_preset: options.presets[0]!.id };
  return { options, fresh };
}

/** The Style field: the six styles, and, in front of them, the kind's own style or the layout that was stored before. */
export function KeptStyleField({ source, layout, onChange, errorMessage }: { source: IntegrationRules; layout: KeptLayoutValue; onChange: (next: KeptLayoutValue) => void; errorMessage?: string }) {
  const { t } = useLingui();
  const styles = useKeptStyleOptions();
  const { fresh } = useClassic(source);
  const names = useKeptStyleNames();
  const choice = keptChoiceOf(layout);
  const previous = layout !== undefined && choice === null;
  // What a decision without a layout actually takes (`resolve`): the integration default's layout first, then the kind's.
  const inherited = source.default.layout ? keptChoiceOf(source.default.layout as Record<string, unknown>) : null;
  const inheritedLabel = source.default.layout
    ? inherited
      ? t`Same as the integration default (${names[inherited.style]})`
      : t`Same as the integration default`
    : t`The kind's format`;
  const inheritedHint = source.default.layout ? t`Falls back to the kind's format where the default names none.` : t`The format set for its kind in Settings › Integrations › Kept › Label format.`;
  const offered = styles.filter((s) => source.styles === undefined || source.styles.length === 0 || source.styles.includes(s.id));
  const pick = (id: string) => {
    if (id === KIND_DEFAULT) return onChange(undefined);
    const style = KEPT_STYLES.find((s) => s === id);
    if (!style) return;
    // Automatic draws the Tower on every medium that has one; an explicit across would turn a sheet cell and lose it.
    // The other styles keep the direction that was chosen.
    const direction: KeptDirection = style === "tower" ? "auto" : (choice?.direction ?? "auto");
    const next: Record<string, unknown> = { ...keptStyleLayout(style, direction, style === "classic" ? (choice?.classic ?? fresh) : undefined) };
    // A layout that left the direction to the kind keeps doing so (except the Tower: the kind's across would lose it).
    if (layout !== undefined && choice !== null && keptDirectionOf(layout) === null && style !== "tower") delete next.orientation;
    onChange(next);
  };
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <SelectField
        label={t`Style`}
        wideList
        value={previous ? PREVIOUS : (choice?.style ?? KIND_DEFAULT)}
        options={[
          ...(previous ? [{ id: PREVIOUS, label: t`Previous layout`, description: t`Keeps printing as stored. Read-only: it cannot be chosen again.` }] : []),
          { id: KIND_DEFAULT, label: inheritedLabel, description: inheritedHint },
          ...offered,
        ]}
        disabledIds={previous ? [PREVIOUS] : undefined}
        onChange={pick}
        isInvalid={errorMessage !== undefined}
        errorMessage={errorMessage}
      />
      <span className={HINT}>{t`The six Kept styles. The label follows the loaded tape, roll or sheet cell.`}</span>
    </div>
  );
}

/**
 * What follows the style: Classic's two selects (only for Classic) and the direction. `migrated` says the layout is still
 * the one the update wrote, so the two Classic values are marked as stored with the rule.
 */
export function KeptLayoutDetails({ source, layout, onChange, migrated }: { source: IntegrationRules; layout: KeptLayoutValue; onChange: (next: KeptLayoutValue) => void; migrated: boolean }) {
  const { t } = useLingui();
  const { options, fresh } = useClassic(source);
  const choice = keptChoiceOf(layout);
  // A stored layout this build does not know has nothing to choose until a style replaces it.
  if (layout !== undefined && choice === null) return null;
  const classic = choice?.style === "classic" ? choice.classic : null;
  const direction = keptDirectionOf(layout);
  const stored = migrated ? t`Stored with the rule before the update.` : null;
  // The stored object is spread, so a key the person did not touch (the direction of a migrated rule) stays as it is.
  const setClassic = (next: KeptClassic) => onChange({ ...layout, classic: next });
  return (
    <>
      {choice?.style === "classic" ? (
        <div className="grid items-start gap-4 md:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-1.5">
            <SelectField label={t`Content type`} value={classic?.content_type ?? fresh.content_type} options={options.contentTypes} onChange={(content_type) => setClassic({ ...classic, content_type })} />
            {stored ? <span className={HINT}>{stored}</span> : null}
          </div>
          <div className="flex min-w-0 flex-col gap-1.5">
            <SelectField
              label={t`Layout preset`}
              value={classic?.layout_preset ?? "compact"}
              options={options.presets}
              onChange={(layout_preset) => setClassic({ content_type: classic?.content_type ?? fresh.content_type, layout_preset })}
            />
            {stored ? <span className={HINT}>{stored}</span> : null}
          </div>
        </div>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <KeptDirectionControl
          value={direction ?? "auto"}
          inherit={choice !== null && direction === null}
          directions={null}
          automaticOnly={choice?.style === "tower"}
          isDisabled={choice === null}
          headingClass={LABEL}
          onChange={(direction) => choice && onChange({ ...keptStyleLayout(choice.style, direction, classic ?? undefined) })}
        />
        <p className={`${HINT} m-0`}>
          {choice === null
            ? t`Choose a style to set the direction. Without one the direction of the kind is used.`
            : direction === null
              ? t`Like the kind: the hub applies the direction set for its kind.`
              : t`If the loaded medium cannot print this direction, the other one is used. The 62 mm roll prints Kept labels across only, and the Tower is always across.`}
        </p>
      </div>
    </>
  );
}
