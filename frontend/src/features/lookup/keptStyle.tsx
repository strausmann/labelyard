// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Label, Radio, RadioGroup } from "react-aria-components";
import type { components } from "../../api/schema.gen";
import { useIsAdmin } from "../integrations/api";
import { usePrintRules } from "../settings/rules/api";
import type { Option } from "../settings/controls";
import { HINT, LABEL } from "../settings/controls";
import { KEPT_STYLES, type KeptStyle } from "./apps";

/**
 * What the print dialog, the print inbox and the settings share about a Kept label: the six styles, the direction, the
 * layout a line stores and what the hub's answer says about a medium. No rule about which style fits which tape lives
 * here: the variant, its size and the directions come from the hub (`X-Labelyard-Variant`, `X-Labelyard-Directions`, the
 * check verdict) and are shown as they are.
 */

export type KeptDirection = "auto" | "across" | "along";
export const KEPT_DIRECTIONS: readonly KeptDirection[] = ["auto", "across", "along"];

export type KeptVariant = components["schemas"]["KeptVariantRead"];
export type KeptDirections = components["schemas"]["KeptDirectionsRead"];

/** Classic's two choices (the rc.2 label): the content type and the layout preset. */
export interface KeptClassic {
  content_type: string;
  layout_preset?: string;
}

/** The layout of a Kept line or of a lookup print: a style and a direction (`orientation: "auto"` is written out). */
export interface KeptStyleLayout {
  kind: "kept_style";
  style: KeptStyle;
  orientation: KeptDirection;
  classic?: KeptClassic;
}

/** The values the hub accepts for Classic (`KEPT_LABEL_CONTENT_TYPES`, `KEPT_LABEL_PRESETS`); the rules read names them too. */
export type ClassicContentType = components["schemas"]["ClassicLayout"]["content_type"];
export type ClassicPreset = NonNullable<components["schemas"]["ClassicLayout"]["layout_preset"]>;
// An exhaustive record, typed from the generated schema: a value the hub adds (or drops) fails the build here, so the
// fallback a non-admin key starts from cannot drift from what the hub accepts.
const CONTENT_TYPE_SET: Record<ClassicContentType, true> = { qr_three_lines: true, qr_two_lines: true, qr_one_line: true, qr_only: true };
const PRESET_SET: Record<ClassicPreset, true> = { compact: true, small_qr: true, standard: true };
export const CLASSIC_CONTENT_TYPES = Object.keys(CONTENT_TYPE_SET) as ClassicContentType[];
export const CLASSIC_PRESETS = Object.keys(PRESET_SET) as ClassicPreset[];

/** The layout a choice is stored as: `classic` only with the Classic style, the direction always written out. */
export function keptStyleLayout(style: KeptStyle, orientation: KeptDirection, classic?: KeptClassic): KeptStyleLayout {
  return { kind: "kept_style", style, orientation, ...(style === "classic" ? { classic: classic ?? { content_type: CLASSIC_CONTENT_TYPES[0]!, layout_preset: CLASSIC_PRESETS[0]! } } : {}) };
}

/** A stored layout read back as a choice, or `null` when it is no `kept_style` layout or names a style this build does not know. */
export function keptChoiceOf(layout: Record<string, unknown> | null | undefined): { style: KeptStyle; direction: KeptDirection; classic: KeptClassic | null } | null {
  if (!layout || layout.kind !== "kept_style") return null;
  const style = KEPT_STYLES.find((s) => s === layout.style);
  if (!style) return null;
  // A layout without a direction keeps the kind's: shown as Automatic, the hub applies the kind's.
  const direction = KEPT_DIRECTIONS.find((d) => d === layout.orientation) ?? "auto";
  const classic = layout.classic && typeof layout.classic === "object" ? (layout.classic as KeptClassic) : null;
  return { style, direction, classic };
}

/** Whether a stored layout names a direction; one that does not leaves it to the kind (the hub applies the kind's). */
export const keptDirectionOf = (layout: Record<string, unknown> | null | undefined): KeptDirection | null => KEPT_DIRECTIONS.find((d) => d === layout?.orientation) ?? null;

/** A JSON header of an answer, or `null` when it is missing or not what this build knows. */
function jsonHeader<T>(headers: Headers, name: string, ok: (value: unknown) => value is T): T | null {
  const raw = headers.get(name);
  if (raw === null) return null;
  try {
    const value: unknown = JSON.parse(raw);
    return ok(value) ? value : null;
  } catch {
    return null;
  }
}
const isObject = (v: unknown): v is Record<string, unknown> => v !== null && typeof v === "object";
const isVariant = (v: unknown): v is KeptVariant => isObject(v) && typeof v.style === "string" && (v.direction === "across" || v.direction === "along");
const isDirections = (v: unknown): v is KeptDirections => isObject(v) && isObject(v.across) && isObject(v.along);

/** The variant and the directions a preview answered in its two headers. */
export function readKeptAnswer(headers: Headers): { variant: KeptVariant | null; directions: KeptDirections | null } {
  return { variant: jsonHeader(headers, "X-Labelyard-Variant", isVariant), directions: jsonHeader(headers, "X-Labelyard-Directions", isDirections) };
}

/** The names of the six styles, as the cards, the select and the summary say them. */
export function useKeptStyleNames(): Record<KeptStyle, string> {
  const { t } = useLingui();
  return { kept: t`Kept style`, name_first: t`Name first`, headline: t`Headline`, kind_bar: t`Kind bar`, tower: t`Tower`, classic: t`Classic` };
}

/** One line on what each style looks like. */
export function useKeptStyleDescriptions(): Record<KeptStyle, string> {
  const { t } = useLingui();
  return {
    kept: t`QR code left, the code in bold, the name and the place path, as Kept draws its own label.`,
    name_first: t`The name leads, large. QR code, code and path sit below it or beside it.`,
    headline: t`The name across the whole width, the QR code and the small lines under it.`,
    kind_bar: t`A black bar with a symbol for the kind and the code, then QR code and name.`,
    tower: t`Portrait: QR code on top, name, path and code centred below. Always stacked.`,
    classic: t`The label of version 1.9.0-rc.2: QR code, name, a place or brand line, “Kept” and the code.`,
  };
}

/** The six styles as select options, in the order every list shows them. */
export function useKeptStyleOptions(): Option[] {
  const names = useKeptStyleNames();
  const descriptions = useKeptStyleDescriptions();
  return KEPT_STYLES.map((id) => ({ id, label: names[id], description: descriptions[id] }));
}

export function useDirectionNames(): Record<KeptDirection, string> {
  const { t } = useLingui();
  return { auto: t`Automatic`, across: t`Across`, along: t`Along` };
}

/** Classic's content types and presets as select options; the lists come from the hub's answer when there is one. */
export function useClassicOptions(contentTypes?: readonly string[], presets?: readonly string[]): { contentTypes: Option[]; presets: Option[] } {
  const { t } = useLingui();
  const typeLabel = (id: string): string => {
    switch (id) {
      case "qr_three_lines":
        return t`QR code with three lines`;
      case "qr_two_lines":
        return t`QR code with two lines`;
      case "qr_one_line":
        return t`QR code with one line`;
      case "qr_only":
        return t`QR code only`;
      default:
        return id;
    }
  };
  const presetLabel = (id: string): string => {
    switch (id) {
      case "compact":
        return t`Compact`;
      case "small_qr":
        return t`Small QR code`;
      case "standard":
        return t`Standard`;
      default:
        return id;
    }
  };
  return {
    contentTypes: (contentTypes && contentTypes.length > 0 ? contentTypes : CLASSIC_CONTENT_TYPES).map((id) => ({ id, label: typeLabel(id) })),
    presets: (presets && presets.length > 0 ? presets : CLASSIC_PRESETS).map((id) => ({ id, label: presetLabel(id) })),
  };
}

/**
 * Classic's content types and presets as the rules read names them (`classic_content_types`, `classic_presets`); that read
 * is for admins, so any other key starts from the values the hub accepts.
 */
export function useClassicChoices(): { contentTypes: Option[]; presets: Option[] } {
  const admin = useIsAdmin();
  const rules = usePrintRules(admin);
  const kept = rules.data?.integrations.find((i) => i.integration === "kept");
  return useClassicOptions(kept?.classic_content_types, kept?.classic_presets);
}

/** What the hub's reason key for an unavailable direction says, in words. */
export function useKeptReasonText(): (reason: string | null | undefined) => string {
  const { t } = useLingui();
  return (reason) => {
    switch (reason) {
      case "tower_is_stacked":
        return t`The Tower always stands across.`;
      case "tape_too_narrow_for_across":
        return t`This tape is too narrow for an across label.`;
      case "ql29_across_tower_only":
        return t`QL 29 prints across for the Tower only.`;
      case "ql62_across_only":
        return t`The 62 mm roll prints Kept labels across only.`;
      case "tape_has_no_across_layout":
        return t`This tape has no across layout.`;
      case "classic_cell_is_not_turned":
        return t`Classic is not turned in a sheet cell.`;
      case "cell_too_small":
        return t`The label does not fit this cell.`;
      default:
        return t`Not available on this tape.`;
    }
  };
}

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/**
 * The direction of a Kept label (mockups P5b-3 and P5b-4): Automatic, Across, Along. A direction the medium cannot print
 * is disabled and the hub's reason stands under the control; a saved one that cannot be printed stays shown as chosen.
 *
 * `towerFixed`: the Tower is stacked by nature (the hub names `tower_is_stacked` for Along), so where it is chosen Across
 * is shown as fixed and Automatic and Along are disabled. Without an answer from the hub every direction is enabled.
 * `automaticOnly` is for the rule editor, which knows no medium (see the prop).
 */
export function KeptDirectionControl({
  value,
  onChange,
  directions,
  towerFixed = false,
  automaticOnly = false,
  inherit = false,
  hint,
  headingClass = LABEL,
  isDisabled = false,
}: {
  value: KeptDirection;
  onChange: (direction: KeptDirection) => void;
  directions: KeptDirections | null;
  towerFixed?: boolean;
  /**
   * The style is the Tower and no medium is asked (a rule): only Automatic can be chosen, since it draws the Tower on
   * every medium that has one. A direction stored with the rule stays shown as it is.
   */
  automaticOnly?: boolean;
  /** No direction is chosen: the kind's applies, so no choice is shown as made. */
  inherit?: boolean;
  hint?: string;
  headingClass?: string;
  isDisabled?: boolean;
}) {
  const { t } = useLingui();
  const names = useDirectionNames();
  const reasonText = useKeptReasonText();
  const subs: Record<KeptDirection, string> = { auto: t`the medium decides`, across: t`QR code on top`, along: t`QR code on the left` };
  const off = (d: KeptDirection): string | null => (d === "auto" || !directions ? null : directions[d].available ? null : (directions[d].reason ?? ""));
  const fixed = towerFixed && directions !== null && directions.across.available && directions.along.reason === "tower_is_stacked";
  const shown = fixed ? "across" : inherit ? "" : value;
  const disabled = (d: KeptDirection) => isDisabled || (automaticOnly ? d !== "auto" && d !== shown : fixed ? d !== "across" : off(d) !== null);
  const reasons = [...new Set((fixed ? (["along"] as const) : (["across", "along"] as const)).flatMap((d) => (off(d) === null ? [] : [reasonText(off(d))])))];
  return (
    <RadioGroup value={shown} onChange={(v) => onChange(v as KeptDirection)} orientation="horizontal" className="flex flex-col gap-2">
      <Label className={headingClass}>{t`Direction`}</Label>
      {hint ? <p className={`${HINT} m-0`}>{hint}</p> : null}
      <div className="grid grid-cols-3 overflow-hidden rounded-r2 border border-line-strong bg-sunken">
        {KEPT_DIRECTIONS.map((d) => (
          <Radio
            key={d}
            value={d}
            isDisabled={disabled(d)}
            aria-label={names[d]}
            className={`press group flex min-h-14 min-w-0 cursor-default flex-col justify-center px-3 py-2 text-left transition-colors duration-150 not-last:border-r not-last:border-line-strong data-[selected]:bg-accent-soft data-[selected]:shadow-[inset_0_0_0_2px_var(--color-accent)] ${FOCUS}`}
          >
            <span className="font-bold group-data-[disabled]:opacity-60">{names[d]}</span>
            <span className="text-small text-ink-2">{subs[d]}</span>
          </Radio>
        ))}
      </div>
      {reasons.length > 0 ? (
        <p role="note" className={`${HINT} m-0 flex gap-1.5`}>
          <span aria-hidden="true">⚠</span>
          <span>{reasons.join(" ")}</span>
        </p>
      ) : null}
    </RadioGroup>
  );
}

/** "Drawn as Tower, across": the variant the hub drew (or, while it has not answered, the choice). */
export function useDrawnAs(variant: KeptVariant | null, style: KeptStyle, direction: KeptDirection): string {
  const { t } = useLingui();
  const names = useKeptStyleNames();
  const drawnStyle = variant ? (names[variant.style as KeptStyle] ?? variant.style) : names[style];
  const drawnDirection = variant ? variant.direction : direction;
  return drawnDirection === "auto" ? t`${drawnStyle}, automatic direction` : drawnDirection === "across" ? t`${drawnStyle}, across` : t`${drawnStyle}, along`;
}

/** "side by side" or "stacked": how the variant lays the QR code and the text out. */
export function useArrangementText(variant: KeptVariant | null): string | null {
  const { t } = useLingui();
  if (!variant) return null;
  return variant.arrangement === "stacked" ? t`stacked` : t`side by side`;
}

/** The size the hub drew the label at, or `null`. */
export function useDrawnSize(variant: KeptVariant | null): string | null {
  const { t } = useLingui();
  return variant?.width_mm != null && variant.height_mm != null ? t`${variant.width_mm} × ${variant.height_mm} mm` : null;
}

function Note({ tone, title, children }: { tone: "warn" | "info"; title: string; children: string }) {
  const colour = tone === "warn" ? "border-warn bg-accent-soft" : "border-transparent bg-info-soft";
  return (
    <div role="status" className={`flex flex-col gap-0.5 rounded-r2 border p-3 text-small ${colour}`}>
      <strong>{title}</strong>
      <span>{children}</span>
    </div>
  );
}

/**
 * What the hub changed for this medium, in words: the style it fell back to, the direction it printed instead, and what
 * the QR code holds on the narrowest tapes. Each note is the hub's answer, never worked out here.
 */
export function KeptVariantNotes({ variant }: { variant: KeptVariant | null }) {
  const { t } = useLingui();
  const names = useKeptStyleNames();
  const reasonText = useKeptReasonText();
  if (!variant) return null;
  const from = variant.fallback_from ? (names[variant.fallback_from as KeptStyle] ?? variant.fallback_from) : null;
  const drawnStyle = names[variant.style as KeptStyle] ?? variant.style;
  const turned = variant.direction_note ? reasonText(variant.direction_note) : null;
  const printedAs = variant.direction === "along" ? t`Printed along.` : t`Printed across.`;
  return (
    <>
      {from ? (
        <Note tone="warn" title={t`Style changed`}>
          {t`${from} is not available on this tape. Drawn as ${drawnStyle}.`}
        </Note>
      ) : null}
      {turned ? (
        <Note tone="warn" title={t`Direction changed`}>
          {`${turned} ${printedAs}`}
        </Note>
      ) : null}
      {variant.short_code_qr ? (
        <Note tone="info" title={t`The QR code holds the short code, not the web address.`}>
          {t`On 9 mm and 6 mm tape the full address does not fit. A phone camera shows the code as text; type the code into Kept or Labelyard to open the item.`}
        </Note>
      ) : null}
    </>
  );
}
