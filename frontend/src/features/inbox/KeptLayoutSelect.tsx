// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { KEPT_STYLES, useContentTypeLabel, type KeptStyle } from "../lookup/apps";
import type { ContentType } from "../lookup/cart";
import {
  keptChoiceOf,
  KeptDirectionControl,
  keptStyleLayout,
  KeptVariantNotes,
  useClassicChoices,
  useDirectionNames,
  useArrangementText,
  useDrawnAs,
  useDrawnSize,
  useKeptStyleNames,
  useKeptStyleOptions,
  type KeptClassic,
  type KeptDirection,
  type KeptStyleLayout,
} from "../lookup/keptStyle";
import { LabelPreview } from "../lookup/LabelPreview";
import { HINT, LABEL, SelectField } from "../settings/controls";
import type { InboxLine } from "./api";
import type { InboxCheckResult } from "./useInboxCheck";
import { useInboxPreview } from "./useInboxPreview";

/** What a Kept line's layout editor needs from the page: the chosen printer's medium, the hub's verdict, and the save. */
export interface KeptEditorProps {
  /** The printer the label is drawn for (a tape printer once its tape is known, a page printer once a sheet type is); `null` draws nothing. */
  printerKey: string | null;
  tape: string | number | null;
  sheetType: string | null;
  /** What the check said about this line on this printer: the variant and the directions, also for a line that will not print. */
  verdict: InboxCheckResult | undefined;
  /** Saves the layout of the line; resolves `false` when the hub refused it (the page shows why). */
  onChange: (layout: KeptStyleLayout) => Promise<boolean>;
}

/** The entry that stands for a layout stored before Kept styles existed: shown, never offered again. */
const PREVIOUS = "__previous_layout";

/** What the editor shows: the stored layout, or the one just chosen while its save is on its way. */
function useChoice(line: InboxLine) {
  const stored = keptChoiceOf(line.layout);
  // A choice belongs to the version of the line it was made on: a saved line (a new version) is the truth again, and
  // a refused save clears it (`change`), so no effect has to reset it.
  const [draft, setDraft] = useState<{ layout: KeptStyleLayout; version: number } | null>(null);
  const live = draft !== null && draft.version === line.version ? draft.layout : null;
  const choice = live ? { style: live.style, direction: live.orientation, classic: live.classic ?? null } : stored;
  return { choice, stored, setDraft: (layout: KeptStyleLayout | null) => setDraft(layout ? { layout, version: line.version } : null) };
}

/** The line's layout as one touch target under its facts: "Label: Kept style · Automatic". */
export function KeptLayoutChip({ line, name, open, onToggle, panelId }: { line: InboxLine; name: string; open: boolean; onToggle: () => void; panelId: string }) {
  const { t } = useLingui();
  const styles = useKeptStyleNames();
  const directions = useDirectionNames();
  const contentLabel = useContentTypeLabel();
  const { choice } = useChoice(line);
  const previousName = line.layout?.kind === "content_type" ? contentLabel(String(line.layout.content_type) as ContentType) : "";
  const text = choice ? `${styles[choice.style]} · ${directions[choice.direction]}` : line.layout?.kind === "content_type" ? t`Previous layout (${previousName})` : t`The default of its kind`;
  return (
    <button
      type="button"
      data-no-toggle
      aria-expanded={open}
      aria-controls={open ? panelId : undefined}
      aria-label={t`Label layout of ${name}: ${text}`}
      className="press inline-flex min-h-11 items-center gap-1.5 self-start text-left text-small font-bold text-link focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link"
      onClick={onToggle}
    >
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" className="shrink-0 fill-none stroke-current stroke-[1.5]">
        <path d="M2 4.5h7M12 4.5h2M2 11.5h2M7 11.5h7" />
        <circle cx="10.5" cy="4.5" r="1.5" />
        <circle cx="5.5" cy="11.5" r="1.5" />
      </svg>
      <span>{t`Label: ${text}`}</span>
      <span aria-hidden="true" className="text-ink-3">
        {open ? "▴" : "▾"}
      </span>
    </button>
  );
}

/**
 * The editor under a Kept line (mockup P5b-4): the style (six, Classic with its content type and preset), the direction
 * with every state the hub names, and the label as the hub draws it for the chosen printer with what it changed.
 * The choice is saved at once as `{"kind": "kept_style", …}`; size and variant are never stored, the hub resolves them
 * for the medium when it prints.
 */
export function KeptLayoutPanel({ line, name, editor, panelId }: { line: InboxLine; name: string; editor: KeptEditorProps; panelId: string }) {
  const { t } = useLingui();
  const styleOptions = useKeptStyleOptions();
  const contentLabel = useContentTypeLabel();
  const classicChoices = useClassicChoices();
  const { choice, stored, setDraft } = useChoice(line);
  const preview = useInboxPreview(line, editor.printerKey, undefined, editor.tape, editor.sheetType);
  const variant = preview.variant ?? editor.verdict?.variant ?? null;
  const directions = preview.directions ?? editor.verdict?.directions ?? null;
  const style: KeptStyle = choice?.style ?? "kept";
  const direction: KeptDirection = choice?.direction ?? "auto";
  const classic: KeptClassic | null = choice?.classic ?? null;
  const drawnAs = useDrawnAs(variant, style, direction);
  const size = useDrawnSize(variant);
  const arrangement = useArrangementText(variant);
  const previous = stored === null;
  const previousName = line.layout?.kind === "content_type" ? contentLabel(String(line.layout.content_type) as ContentType) : null;

  const change = (next: KeptStyleLayout) => {
    setDraft(next);
    void editor.onChange(next).then((ok) => {
      if (!ok) setDraft(null);
    });
  };
  const pickStyle = (id: string) => {
    const picked = KEPT_STYLES.find((s) => s === id);
    if (picked) change(keptStyleLayout(picked, direction, picked === "classic" ? (classic ?? undefined) : undefined));
  };

  return (
    <div id={panelId} role="group" aria-label={t`Label layout for ${name}`} data-no-toggle className="col-span-full flex flex-col gap-4 rounded-r3 border border-link bg-sunken p-4">
      <h3 className="m-0 font-bold [overflow-wrap:anywhere]">{t`Label layout for ${name}`}</h3>
      {previous ? (
        <div role="note" className="flex flex-col gap-0.5 rounded-r2 bg-info-soft p-3 text-small">
          <strong>{t`This line keeps its old layout.`}</strong>
          <span>{t`It was parked before Kept styles existed and prints as stored. Choose a style to change it; a refresh from Kept does not change the layout.`}</span>
        </div>
      ) : null}

      <div className="flex flex-col gap-1.5">
        <SelectField
          label={t`Style`}
          wideList
          value={previous ? PREVIOUS : style}
          options={[
            ...(previous
              ? [{ id: PREVIOUS, label: previousName ? t`Previous layout: ${previousName}` : t`Previous layout`, description: t`Keeps printing as stored. Read-only: it cannot be chosen again.` }]
              : []),
            ...styleOptions,
          ]}
          disabledIds={previous ? [PREVIOUS] : undefined}
          onChange={pickStyle}
        />
        <span className={HINT}>{t`Applies to this line only. The default per kind is in Settings › Integrations › Kept › Label format.`}</span>
      </div>

      {style === "classic" && !previous ? (
        <div className="grid items-start gap-3 sm:grid-cols-2">
          <SelectField
            label={t`Content type`}
            value={classic?.content_type ?? classicChoices.contentTypes[0]!.id}
            options={classicChoices.contentTypes}
            onChange={(v) => change(keptStyleLayout("classic", direction, { ...classic, content_type: v }))}
          />
          <SelectField
            label={t`Layout preset`}
            value={classic?.layout_preset ?? classicChoices.presets[0]!.id}
            options={classicChoices.presets}
            onChange={(v) => change(keptStyleLayout("classic", direction, { content_type: classic?.content_type ?? classicChoices.contentTypes[0]!.id, layout_preset: v }))}
          />
        </div>
      ) : null}

      {previous ? null : directions?.hidden ? (
        <p className={`${HINT} m-0`}>{t`Direction does not apply to a die-cut roll: the die fixes width and length.`}</p>
      ) : (
        <KeptDirectionControl value={direction} onChange={(d) => change(keptStyleLayout(style, d, style === "classic" ? (classic ?? undefined) : undefined))} directions={directions} towerFixed headingClass={LABEL} />
      )}

      {directions?.hidden ? (
        <div role="alert" className="flex flex-col gap-0.5 rounded-r2 border border-bad bg-bad/15 p-3 text-small">
          <strong>{t`Die-cut rolls are not supported.`}</strong>
          <span>{t`Labelyard prints Kept labels on continuous rolls. Load a continuous roll or choose another printer.`}</span>
        </div>
      ) : editor.printerKey !== null ? (
        <div className="flex flex-col gap-2" aria-busy={preview.isRefreshing || preview.isPending}>
          <LabelPreview preview={preview} />
          {variant ? (
            <p className="m-0 text-small text-ink-2">
              {t`Drawn as`} <strong className="text-ink">{drawnAs}</strong>
              {arrangement ? <> · {arrangement}</> : null}
              {size ? <> · {size}</> : null}
            </p>
          ) : null}
          <KeptVariantNotes variant={variant} />
        </div>
      ) : (
        <p className={`${HINT} m-0`}>{t`Choose a printer to see the label.`}</p>
      )}
    </div>
  );
}
