// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button, Label, Radio, RadioGroup, Text } from "react-aria-components";
import { apiFetchWithHeaders } from "../../../api/client";
import type { components } from "../../../api/schema.gen";
import { KEPT_STYLES, type KeptStyle } from "../../lookup/apps";
import { MAX_COPIES } from "../../lookup/cart";
import { PREVIEW_DEBOUNCE_MS, toDataUrl } from "../../lookup/api";
import { LabelPreview } from "../../lookup/LabelPreview";
import { tapeMmOfStatus, useDebounced } from "../../layout/ql";
import { usePrinters, usePrinterStatuses } from "../../printers/api";
import { HINT, LABEL, SelectField, type Option } from "../controls";
import type { SettingsDraft } from "../draft";
import { ICON_STEP } from "../rules/RuleEditor";

const KINDS = ["thing", "container", "place"] as const;
type Kind = (typeof KINDS)[number];
const FIELDS = ["style", "orientation", "classic_content_type", "classic_layout_preset", "copies"] as const;
const keyOf = (kind: string, field: string) => `integrations.kept.label.${kind}.${field}`;
const REFERENCE_TAPE_MM = 62;
/** A label is white paper with black print whatever the theme: the drawings do not follow dark mode. */
const PAPER = "#fff";
const INK = "#161616";
const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/** The settings of the Kept label per kind (style, direction, Classic's two values, copies): saved on the Label format tab. */
export const KEPT_LABEL_KEYS: readonly string[] = KINDS.flatMap((kind) => FIELDS.map((field) => keyOf(kind, field)));

type Direction = "auto" | "across" | "along";
const DIRECTIONS: readonly Direction[] = ["auto", "across", "along"];

/** The names of the six styles as the cards and the summary say them. */
function useStyleNames(): Record<KeptStyle, string> {
  const { t } = useLingui();
  return { kept: t`Kept style`, name_first: t`Name first`, headline: t`Headline`, kind_bar: t`Kind bar`, tower: t`Tower`, classic: t`Classic` };
}

/** A drawing of what the style looks like: blocks, not the real label (the real one is the preview). */
function StyleThumb({ style }: { style: KeptStyle }) {
  const qr = (x: number, y: number, s: number) => (
    <g>
      <rect x={x} y={y} width={s} height={s} rx="1" />
      <rect x={x + s * 0.18} y={y + s * 0.18} width={s * 0.64} height={s * 0.64} fill={PAPER} />
      <rect x={x + s * 0.34} y={y + s * 0.34} width={s * 0.32} height={s * 0.32} />
    </g>
  );
  const bar = (x: number, y: number, w: number, h = 2.6) => <rect x={x} y={y} width={w} height={h} rx="1" />;
  const wide = style !== "tower";
  return (
    <svg viewBox={wide ? "0 0 96 40" : "0 0 48 48"} aria-hidden="true" className={wide ? "h-12 w-28" : "h-14 w-14"} fill={INK}>
      <rect x="1" y="1" width={wide ? 94 : 46} height={wide ? 38 : 46} rx="2" fill={PAPER} stroke="#b9b2a6" />
      {style === "kept" ? (
        <>
          {qr(6, 7, 26)}
          {bar(38, 9, 40, 4.5)}
          {bar(38, 19, 34)}
          {bar(38, 25, 26)}
        </>
      ) : style === "name_first" ? (
        <>
          {bar(6, 6, 64, 6)}
          {qr(6, 17, 17)}
          {bar(28, 20, 34)}
          {bar(28, 26, 26)}
        </>
      ) : style === "headline" ? (
        <>
          {bar(6, 5, 84, 6)}
          {qr(6, 15, 19)}
          {bar(30, 18, 40)}
          {bar(30, 24, 30)}
          {bar(30, 30, 20)}
        </>
      ) : style === "kind_bar" ? (
        <>
          <rect x="1" y="1" width="94" height="9" rx="2" />
          <rect x="5" y="3.5" width="5" height="4" fill={PAPER} />
          {bar(66, 4, 24, 2.6)}
          {qr(6, 14, 22)}
          {bar(34, 17, 40, 4.5)}
          {bar(34, 26, 30)}
        </>
      ) : style === "tower" ? (
        <>
          {qr(14, 4, 20)}
          {bar(10, 29, 28, 3)}
          {bar(14, 35, 20)}
          {bar(17, 41, 14, 2)}
        </>
      ) : (
        <>
          {qr(6, 7, 26)}
          {bar(38, 10, 46)}
          {bar(38, 17, 40)}
          {bar(38, 24, 44)}
        </>
      )}
    </svg>
  );
}

/** One kind's sample item for the preview: invented, never a real one. */
function useSample(kind: Kind) {
  const { t } = useLingui();
  const samples = {
    thing: { name: t`Cordless drill`, brand_model: t`Bosch GSR 18V`, place_path: [t`Garage`, t`Shelf 2`], code: "T7K-2QX" },
    container: { name: t`Christmas decorations`, brand_model: t`IKEA SAMLA 22 l`, place_path: [t`Cellar`, t`Shelf 3`], code: "B4N-9TW" },
    place: { name: t`Shelf 3`, brand_model: null, place_path: [t`Cellar`], code: "P4D-8MW" },
  };
  return samples[kind];
}

type Variant = components["schemas"]["KeptVariantRead"];
type Directions = components["schemas"]["KeptDirectionsRead"];

/** A JSON header of the preview answer, or `null` when it is missing or not what this build knows. */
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
const isVariant = (v: unknown): v is Variant => isObject(v) && typeof v.style === "string" && (v.direction === "across" || v.direction === "along");
const isDirections = (v: unknown): v is Directions => isObject(v) && isObject(v.across) && isObject(v.along);

/**
 * The label drawn by the hub's own preview route for the choice as it stands (saved or not): no item is looked up and
 * nothing is printed. The sample facts are invented; the style, the direction and the tape are the person's. The
 * answer also names the variant that was drawn (with its size) and what each direction does on the tape: the hub's
 * own rule, read here and never worked out.
 */
function useStylePreview(body: Record<string, unknown> | null) {
  const wanted = JSON.stringify(body);
  const settled = useDebounced(wanted, PREVIEW_DEBOUNCE_MS);
  const query = useQuery({
    queryKey: ["kept-style-preview", settled],
    queryFn: async () => {
      const { data, headers } = await apiFetchWithHeaders<Blob>("/api/v1/render/preview", { method: "POST", as: "blob", json: JSON.parse(settled) });
      return {
        url: await toDataUrl(data),
        variant: jsonHeader(headers, "X-Labelyard-Variant", isVariant),
        directions: jsonHeader(headers, "X-Labelyard-Directions", isDirections),
      };
    },
    retry: false,
    staleTime: 60_000,
    enabled: body !== null && settled === wanted,
    placeholderData: keepPreviousData,
  });
  return {
    url: query.data?.url ?? null,
    variant: query.data?.variant ?? null,
    directions: query.data?.directions ?? null,
    isPending: query.isPending,
    isError: query.isError,
    error: query.error,
    isRefreshing: query.isPlaceholderData,
  };
}

/** What the hub's reason key for an unavailable direction says, in words. */
function useReasonText(): (reason: string | null | undefined) => string {
  const { t } = useLingui();
  return (reason) => {
    switch (reason) {
      case "tower_is_stacked":
        return t`Tower is always across`;
      case "tape_too_narrow_for_across":
        return t`The tape is too narrow for across`;
      case "ql29_across_tower_only":
        return t`On this roll only Tower runs across`;
      case "tape_has_no_across_layout":
        return t`This tape has no across layout`;
      case "cell_too_small":
        return t`The cell is too small`;
      default:
        return t`Not available on this tape`;
    }
  };
}

/** The tape printers the preview can be drawn for, with the tape each reports (a reference roll when there is none). */
function useMediumOptions(): Option[] {
  const { t } = useLingui();
  const printers = usePrinters();
  const tape = (printers.data ?? []).filter((p) => p.enabled && p.backend !== "ipp");
  const statuses = usePrinterStatuses(tape);
  if (tape.length === 0) return [{ id: "reference", label: t`Reference roll · ${REFERENCE_TAPE_MM} mm` }];
  return tape.map((p) => {
    const s = statuses.get(p.id);
    const mm = s ? tapeMmOfStatus(s) : REFERENCE_TAPE_MM;
    return { id: `${mm}:${p.id}`, label: t`${p.name} · ${mm} mm` };
  });
}

/**
 * The label format of Kept (mockup P5b-2): per kind a style (six cards) and a direction, Classic's two values while
 * Classic is chosen, the copies, and a preview the hub draws. No rule about which style fits a medium lives here: the
 * hub picks the variant and the size when it prints, and the preview is its own drawing.
 */
export function KeptLabelFormat({ draft }: { draft: SettingsDraft }) {
  const { t } = useLingui();
  const styleNames = useStyleNames();
  const reasonText = useReasonText();
  const [kind, setKind] = useState<Kind>("container");
  const [mediumId, setMediumId] = useState<string | null>(null);
  const mediums = useMediumOptions();
  const medium = mediums.find((m) => m.id === mediumId) ?? mediums[0]!;
  const sample = useSample(kind);

  const kindNames: Record<Kind, string> = { thing: t`Thing`, container: t`Container`, place: t`Place` };
  const styleView = draft.view(keyOf(kind, "style"));
  const style = (draft.valueOf(keyOf(kind, "style")) as KeptStyle) || "kept";
  const direction = ((draft.valueOf(keyOf(kind, "orientation")) as Direction) || "auto") as Direction;
  const contentType = String(draft.valueOf(keyOf(kind, "classic_content_type")) || "qr_three_lines");
  const preset = String(draft.valueOf(keyOf(kind, "classic_layout_preset")) || "compact");
  const copies = Number(draft.valueOf(keyOf(kind, "copies"))) || 1;
  const setCopies = (n: number) => draft.set(keyOf(kind, "copies"), String(Math.min(MAX_COPIES, Math.max(1, n))));

  const tapeMm = Number(medium.id.split(":")[0]) || REFERENCE_TAPE_MM;
  const classic = style === "classic" ? { content_type: contentType, layout_preset: preset } : null;
  const preview = useStylePreview(
    styleView
      ? {
          content_type: "kept_label",
          tape_mm: tapeMm,
          ...(direction !== "auto" ? { orientation: direction } : {}),
          ...(classic ? { layout_preset: preset } : {}),
          data: {
            qr_payload: `https://kept.example.invalid/l/${sample.code.replace("-", "")}`,
            kept: { kind, code: sample.code, name: sample.name, place_path: sample.place_path, brand_model: sample.brand_model, style, orientation: direction === "auto" ? null : direction, classic },
          },
        }
      : null,
  );
  if (!styleView) return null;

  const saved = KINDS.map((k) => `${kindNames[k]}: ${styleNames[(draft.view(keyOf(k, "style"))?.value as KeptStyle) ?? "kept"]}`).join(" · ");
  const styleDescriptions: Record<KeptStyle, string> = {
    kept: t`QR code left, the code in bold, the name and the place path, as Kept draws its own label.`,
    name_first: t`The name leads, large. QR code, code and path sit below it or beside it.`,
    headline: t`The name across the whole width, the QR code and the small lines under it.`,
    kind_bar: t`A black bar with a symbol for the kind and the code, then QR code and name.`,
    tower: t`Portrait: QR code on top, name, path and code centred below. Always across.`,
    classic: t`The label of version 1.9.0-rc.2: QR code, name, a place or brand line, “Kept” and the code.`,
  };
  const directionNames: Record<Direction, [string, string]> = {
    auto: [t`Automatic`, t`the medium decides`],
    across: [t`Across`, t`QR code on top`],
    along: [t`Along`, t`QR code on the left`],
  };
  // What is drawn is the hub's answer; until it has one (or for a tape that keeps the plain label) the choice is named.
  const variant = preview.variant;
  const drawnStyle = variant ? styleNames[variant.style as KeptStyle] ?? variant.style : styleNames[style];
  const drawnDirection = variant ? variant.direction : direction;
  const drawnAs = drawnDirection === "auto" ? t`${drawnStyle}, automatic direction` : drawnDirection === "across" ? t`${drawnStyle}, across` : t`${drawnStyle}, along`;
  const size = variant?.width_mm != null && variant.height_mm != null ? t`${variant.width_mm} × ${variant.height_mm} mm` : null;
  const fellBack = variant?.fallback_from ? (styleNames[variant.fallback_from as KeptStyle] ?? variant.fallback_from) : null;
  const directions = preview.directions;
  const directionOff = (d: Direction) => (d === "auto" || !directions ? null : directions[d].available ? null : (directions[d].reason ?? ""));
  const contentTypes: Option[] = [
    { id: "qr_three_lines", label: t`QR code with three lines` },
    { id: "qr_two_lines", label: t`QR code with two lines` },
    { id: "qr_one_line", label: t`QR code with one line` },
    { id: "qr_only", label: t`QR code only` },
  ];
  const presets: Option[] = [
    { id: "compact", label: t`Compact` },
    { id: "small_qr", label: t`Small QR code` },
    { id: "standard", label: t`Standard` },
  ];

  return (
    <div className="flex flex-col gap-6">
      <p className={`${HINT} m-0 max-w-prose`}>{t`Choose how a Kept label looks, for each kind. The label follows the roll, tape or sheet cell it is printed on: you choose the style and the direction, and Labelyard picks the size.`}</p>
      <div className="flex flex-col gap-1.5">
        <RadioGroup value={kind} onChange={(v) => setKind(v as Kind)} orientation="horizontal" className="flex flex-col gap-1.5">
          <Label className={LABEL}>{t`Kind of item`}</Label>
          <div className="grid w-full auto-cols-fr grid-flow-col gap-1 rounded-r2 border border-line-strong bg-surface p-1 sm:w-fit">
            {KINDS.map((k) => (
              <Radio
                key={k}
                value={k}
                className={`press flex min-h-11 min-w-0 cursor-default items-center justify-center rounded-r1 px-5 text-center font-bold text-ink-2 transition-colors duration-150 data-[selected]:bg-ink data-[selected]:text-surface ${FOCUS}`}
              >
                {kindNames[k]}
              </Radio>
            ))}
          </div>
        </RadioGroup>
        <p className={`${HINT} m-0`}>{t`Saved: ${saved}`}</p>
      </div>

      <RadioGroup value={style} onChange={(v) => draft.set(keyOf(kind, "style"), v)} className="@container flex flex-col gap-3">
        <Label className="text-section font-bold">{t`Style`}</Label>
        <div className="grid gap-3 @md:grid-cols-2 @2xl:grid-cols-3">
          {KEPT_STYLES.map((s) => (
            <Radio
              key={s}
              value={s}
              aria-label={styleNames[s]}
              aria-describedby={`kept-style-${s}`}
              className={`press group flex cursor-default items-center gap-3 rounded-r3 border border-line-strong bg-surface p-3 text-left transition-colors duration-150 data-[selected]:border-accent data-[selected]:bg-accent-soft @md:flex-col @md:items-stretch ${FOCUS}`}
            >
              <span className="grid min-h-20 shrink-0 place-items-center rounded-r2 bg-sunken p-2 @md:w-full">
                <StyleThumb style={s} />
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="flex items-center justify-between gap-2 font-bold">
                  {styleNames[s]}
                  <span aria-hidden="true" className="grid size-5 shrink-0 place-items-center rounded-full border-2 border-line-strong group-data-[selected]:border-accent">
                    <span className="size-2.5 rounded-full bg-accent opacity-0 transition-opacity duration-150 group-data-[selected]:opacity-100" />
                  </span>
                </span>
                <span id={`kept-style-${s}`} className="text-small text-ink-2">
                  {styleDescriptions[s]}
                </span>
                {s === style && fellBack && variant ? <span className="text-small font-bold text-ink">{t`Drawn like ${drawnStyle} for this printer.`}</span> : null}
              </span>
            </Radio>
          ))}
        </div>
      </RadioGroup>

      {style === "classic" ? (
        <div role="group" aria-labelledby="kept-classic-heading" className="flex flex-col gap-3 rounded-r3 border border-line bg-sunken p-4">
          <h4 id="kept-classic-heading" className="text-section font-bold">
            {t`Classic settings`}
          </h4>
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <SelectField label={t`Content type`} value={contentType} options={contentTypes} onChange={(v) => draft.set(keyOf(kind, "classic_content_type"), v)} />
              <span className={HINT}>{t`How many lines sit beside the QR code.`}</span>
            </div>
            <div className="flex flex-col gap-1.5">
              <SelectField label={t`Layout preset`} value={preset} options={presets} onChange={(v) => draft.set(keyOf(kind, "classic_layout_preset"), v)} />
              <span className={HINT}>{t`The size of the label and its QR code on the roll.`}</span>
            </div>
          </div>
          <p className={`${HINT} m-0`}>{t`Classic keeps the choices of version 1.9.0-rc.2. It is not available on QL 29 rolls and on P-touch tape of 9 mm and narrower; there it is drawn as Kept style.`}</p>
        </div>
      ) : null}

      <RadioGroup value={direction} onChange={(v) => draft.set(keyOf(kind, "orientation"), v)} orientation="horizontal" className="flex flex-col gap-2">
        <Label className="text-section font-bold">{t`Direction`}</Label>
        <Text slot="description" className={HINT}>
          {t`Across puts the QR code above the content, along puts it to the left. Automatic lets the medium decide.`}
        </Text>
        <div className="grid grid-cols-3 overflow-hidden rounded-r2 border border-line-strong bg-sunken">
          {DIRECTIONS.map((d) => (
            <Radio
              key={d}
              value={d}
              isDisabled={directionOff(d) !== null}
              aria-label={directionNames[d][0]}
              aria-describedby={`kept-direction-${d}`}
              className={`press group flex min-h-14 min-w-0 cursor-default flex-col justify-center px-3 py-2 text-left transition-colors duration-150 not-last:border-r not-last:border-line-strong data-[selected]:bg-accent-soft data-[selected]:shadow-[inset_0_0_0_2px_var(--color-accent)] ${FOCUS}`}
            >
              <span className="font-bold group-data-[disabled]:opacity-60">{directionNames[d][0]}</span>
              <span id={`kept-direction-${d}`} className="text-small text-ink-2">
                {directionOff(d) !== null ? reasonText(directionOff(d)) : directionNames[d][1]}
              </span>
            </Radio>
          ))}
        </div>
      </RadioGroup>

      <section aria-labelledby="kept-preview-heading" className="flex flex-col gap-3">
        <h4 id="kept-preview-heading" className="text-section font-bold">
          {t`Preview`}
        </h4>
        <SelectField label={t`Preview for`} value={medium.id} options={mediums} onChange={setMediumId} />
        <LabelPreview preview={preview} layout={direction !== "auto" ? { orientation: direction } : undefined} />
        <p className="m-0 text-small text-ink-2">
          {t`Drawn as`} <strong className="text-ink">{drawnAs}</strong>
          {size ? <> · {size}</> : null}
        </p>
        {fellBack && variant ? <p className={`${HINT} m-0`}>{t`${fellBack} is not drawn on this tape: the hub draws it as ${drawnStyle}.`}</p> : null}
        <p className={`${HINT} m-0`}>{t`The hub draws this preview from an invented item; the size comes from the tape or roll.`}</p>
      </section>

      <div role="group" aria-label={t`Copies`} className="flex flex-col gap-1.5">
        <span className={LABEL} aria-hidden="true">
          {t`Copies`}
        </span>
        <div className="flex items-center gap-2">
          <Button aria-label={t`Fewer copies`} isDisabled={copies <= 1} onPress={() => setCopies(copies - 1)} className={ICON_STEP}>
            −
          </Button>
          <span className="min-w-8 text-center font-bold tabular-nums">{copies}</span>
          <Button aria-label={t`More copies`} isDisabled={copies >= MAX_COPIES} onPress={() => setCopies(copies + 1)} className={ICON_STEP}>
            +
          </Button>
        </div>
        <span className={HINT}>{t`How many labels a print from Labelyard makes. A label sent from Kept brings its own number.`}</span>
      </div>
    </div>
  );
}
