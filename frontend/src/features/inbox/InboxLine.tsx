// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { RelativeTime } from "../../shell/RelativeTime";
import { useDebounced } from "../layout/ql";
import { useAppName, useContentTypeLabel, useIsLookupApp } from "../lookup/apps";
import { MAX_COPIES, type ContentType } from "../lookup/cart";
import { refOf } from "./refOf";
import { SECONDARY_BUTTON } from "../ui";
import type { InboxLine } from "./api";
import { KeptLayoutChip, KeptLayoutPanel, type KeptEditorProps } from "./KeptLayoutSelect";

/** A line shows "Expires in N days" as a badge from this many days on; further away it is plain text. */
export const EXPIRY_BADGE_DAYS = 3;
/** The copies are sent this long after the last change: a run of clicks on "+" is one request. */
export const COPIES_DEBOUNCE_MS = 400;

const clamp = (n: number) => Math.min(MAX_COPIES, Math.max(1, Math.round(n)));
const FIELD_CLASS = "h-11 w-16 rounded-r2 border border-line-strong bg-sunken px-2 text-center text-ink code data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const STEP = "grid size-11 shrink-0 place-items-center rounded-r2 border border-line-strong bg-surface text-ink transition-colors duration-150 hover:bg-sunken";

export interface InboxLineViewProps {
  line: InboxLine;
  selected: boolean;
  readOnly: boolean;
  /** The one row of the list that is in the tab order (roving focus); the others take arrow keys. */
  tabbable: boolean;
  /** What is wrong with this line for the chosen printer, in words, or null. */
  flag: string | null;
  /** The layouts this line can switch to; null: it has no choice (a manual or image line, or a Kept line: it has `keptEditor`). */
  layouts: readonly ContentType[] | null;
  /** A Kept line chooses a style and a direction instead of a generic layout; null for every other line. */
  keptEditor?: KeptEditorProps | null;
  /** Another device holds this line while it prints. */
  claimed: boolean;
  /** What the last refresh found out about this line; null when there is none (or the change is decided). */
  refreshed?: "changed" | "unavailable" | "ambiguous" | "too_broad" | "deleted" | null;
  /** Opens the changes of a `changed` line. */
  onOpenChanges?: () => void;
  onToggle: () => void;
  onFocusRow: () => void;
  onCopies: (copies: number) => Promise<void>;
  onLayout: (contentType: ContentType) => void;
  onRemove: () => void;
  onError: (error: unknown) => void;
}

function Badge({ tone, children }: { tone: "info" | "warn" | "bad"; children: ReactNode }) {
  const colour = tone === "warn" ? "bg-accent-soft text-ink" : tone === "bad" ? "bg-bad/15 text-ink" : "bg-info-soft text-link";
  return <span className={`inline-flex min-h-6 items-center gap-1 rounded-full px-2.5 text-small font-bold ${colour}`}>{children}</span>;
}

/** The copies of one line: a stepper and a number field. What is typed stays on screen while the change is on its way and when it failed. */
function Copies({ line, name, onCopies, onError }: { line: InboxLine; name: string; onCopies: (copies: number) => Promise<void>; onError: (error: unknown) => void }) {
  const { t } = useLingui();
  const [draft, setDraft] = useState<string | null>(null);
  const settled = useDebounced(draft, COPIES_DEBOUNCE_MS);
  // The text of the last request: a failed one is not repeated by itself, the next edit is a new one.
  const asked = useRef<string | null>(null);
  useEffect(() => {
    if (draft === null || settled !== draft || draft.trim() === "" || !Number.isFinite(Number(draft))) return;
    const copies = clamp(Number(draft));
    if (copies === line.copies) return;
    if (asked.current === draft) return;
    asked.current = draft;
    onCopies(copies).then(
      () => {
        asked.current = null;
        setDraft(null);
      },
      onError,
    );
    // The request is for the text that settled; a later render must not repeat it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settled, draft]);
  const shown = draft ?? String(line.copies);
  const step = (by: number) => setDraft(String(clamp((Number.isFinite(Number(shown)) ? Number(shown) : line.copies) + by)));
  return (
    <div role="group" aria-label={t`Copies`} className="flex items-center gap-1.5" data-no-toggle>
      <Button className={`${STEP} press`} aria-label={t`Fewer copies of ${name}`} isDisabled={Number(shown) <= 1} onPress={() => step(-1)}>
        <span aria-hidden="true">−</span>
      </Button>
      <input
        type="number"
        inputMode="numeric"
        min={1}
        max={MAX_COPIES}
        value={shown}
        aria-label={t`Copies of ${name}`}
        className={FIELD_CLASS}
        onChange={(e) => setDraft(e.target.value)}
        // A typed number the server already has needs no request: show the server's value again (another device may change it).
        onBlur={() => draft !== null && Number(draft) === line.copies && setDraft(null)}
      />
      <Button className={`${STEP} press`} aria-label={t`More copies of ${name}`} isDisabled={Number(shown) >= MAX_COPIES} onPress={() => step(1)}>
        <span aria-hidden="true">+</span>
      </Button>
    </div>
  );
}

/** One line of the print inbox. Upstream text (title, ids, origin) is rendered as text only. */
export function InboxLineView({ line, selected, readOnly, tabbable, flag, layouts, keptEditor = null, claimed, refreshed = null, onOpenChanges, onToggle, onFocusRow, onCopies, onLayout, onRemove, onError }: InboxLineViewProps) {
  const { t } = useLingui();
  const appName = useAppName();
  const isLookupApp = useIsLookupApp();
  const contentLabel = useContentTypeLabel();
  const panelId = useId();
  const [layoutOpen, setLayoutOpen] = useState(false);
  const isImage = line.kind === "image";
  // The reference as a person reads it; a Kept database id is not one (the link still carries it).
  const ref = refOf(line);
  const name = line.title ?? line.snapshot?.title ?? ref ?? t`Untitled`;
  const flagId = `inbox-flag-${line.id}`;
  const app = isLookupApp(line.source_app) ? appName(line.source_app) : line.source_app === "manual" ? t`Manual` : line.source_app;
  const originApp = line.origin_detail ?? line.source_app;
  const originName = isLookupApp(originApp) ? appName(originApp) : originApp;
  const keyName = line.origin_detail ?? "";
  const origin = line.origin === "webhook" ? t`from ${originName}` : line.origin === "api" && keyName !== "" ? t`from ${keyName}` : null;
  const width = line.image?.width_px ?? 0;
  const height = line.image?.height_px ?? 0;
  const days = line.expires_in_days;
  const stored = line.layout?.kind === "content_type" ? String(line.layout.content_type) : null;
  const options = layouts !== null && !readOnly && !isImage ? layouts : null;
  const keptEdit = keptEditor !== null && !readOnly && !isImage && line.has_kept_facts ? keptEditor : null;
  // A Kept line without facts: stored-only (cannot look them up) or refreshable under the snapshot setting; the note names which.
  const keptWithoutFacts = keptEditor !== null && !readOnly && !isImage && line.source_app === "kept" && !line.has_kept_facts;
  const base = selected ? "bg-info-soft" : isImage ? "bg-sunken" : "bg-surface";
  const edge = refreshed === "deleted" ? "border-bad" : refreshed === "unavailable" || refreshed === "ambiguous" || refreshed === "too_broad" ? "border-warn" : selected || refreshed === "changed" ? "border-link" : "border-line";
  const tone = `${edge} ${base}`;

  return (
    // The row's click is a mouse shortcut for its checkbox (arrow keys, Space and Tab live on the checkbox itself).
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <li
      aria-describedby={flag ? flagId : undefined}
      className={`grid grid-cols-[2.75rem_minmax(0,1fr)] gap-x-1 gap-y-3 rounded-r3 border p-2 pr-3 transition-colors duration-150 sm:grid-cols-[2.75rem_minmax(0,1fr)_auto] sm:items-center ${tone} ${isImage ? "" : "cursor-pointer"}`}
      onClick={(e) => {
        // The name link, the copies field, a button or the layout choice do their own thing; the rest of the row ticks it.
        if (isImage || (e.target as HTMLElement).closest("a, button, input, select, label, [data-no-toggle]")) return;
        // Dragging across the title to select text ends in a click on the row: that is not a tick.
        if (window.getSelection()?.toString().trim()) return;
        onToggle();
      }}
    >
      <span className="grid size-11 place-items-center self-start">
        <input
          type="checkbox"
          data-row-check
          checked={selected}
          disabled={isImage}
          tabIndex={tabbable ? 0 : -1}
          aria-label={t`Select ${name}`}
          className="size-5 accent-[var(--link)]"
          onChange={onToggle}
          onFocus={onFocusRow}
        />
      </span>

      <div className="flex min-w-0 items-start gap-3">
        {isImage && (
          <img
            src={`/api/v1/inbox/items/${encodeURIComponent(line.id)}/image`}
            alt={t`Thumbnail of the line`}
            loading="lazy"
            className="h-12 w-[4.5rem] shrink-0 rounded-r2 border border-line bg-white object-contain"
          />
        )}
        <div className="flex min-w-0 flex-col gap-1">
          {line.item_ref !== null && line.refreshable && !isImage ? (
            // Only a line with a lookup identity links to the item view; a Grocy webhook line carries a
            // reference the lookup would read as a barcode ("not found").
            <Link to="/lookup/$app/$id" params={{ app: line.source_app, id: line.item_ref }} className="break-words font-bold text-link underline underline-offset-2 [overflow-wrap:anywhere]">
              {name}
            </Link>
          ) : (
            <span className="break-words font-bold [overflow-wrap:anywhere]">{name}</span>
          )}
          <span className="text-small text-ink-2">
            {isImage ? (
              t`Image`
            ) : (
              <>
                {ref !== null && <code className="break-all text-ink">{ref}</code>}
                {ref !== null && " · "}
                {app}
              </>
            )}
            {" · "}
            <RelativeTime iso={line.created_at} />
            {days > EXPIRY_BADGE_DAYS && <> · {plural(days, { one: "expires in # day", other: "expires in # days" })}</>}
          </span>
          {(origin !== null || !line.snapshot_complete || (days <= EXPIRY_BADGE_DAYS) || isImage || claimed || refreshed !== null) && (
            <span className="flex flex-wrap items-center gap-1.5">
              {refreshed === "changed" && (
                <button
                  type="button"
                  aria-label={t`Show changes: ${name}`}
                  data-show-changes={line.id}
                  className="inline-flex min-h-11 items-center gap-1 rounded-full bg-info-soft px-2.5 text-small font-bold text-link focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link"
                  onClick={onOpenChanges}
                >
                  <span aria-hidden="true">✎</span> {t`Show changes`}
                </button>
              )}
              {refreshed === "unavailable" && <Badge tone="warn">{t`Source unreachable`}</Badge>}
              {refreshed === "ambiguous" && <Badge tone="warn">{t`Several matches`}</Badge>}
              {refreshed === "too_broad" && <Badge tone="warn">{t`Code too short`}</Badge>}
              {refreshed === "deleted" && <Badge tone="bad">{t`Deleted at source`}</Badge>}
              {origin !== null && <Badge tone="info">{origin}</Badge>}
              {isImage && line.image && <Badge tone="info">{t`Image ${width} × ${height} px`}</Badge>}
              {!line.snapshot_complete && !isImage && <Badge tone="warn">{t`Incomplete`}</Badge>}
              {days <= EXPIRY_BADGE_DAYS && <Badge tone="warn">{plural(days, { one: "Expires in # day", other: "Expires in # days" })}</Badge>}
              {claimed && <Badge tone="warn">{t`Printing on another device`}</Badge>}
            </span>
          )}
          {isImage && <span className="text-small text-ink-2">{t`Printing images arrives with the compatible endpoint.`}</span>}
          {flag && (
            <span id={flagId} className="text-small text-bad">
              {flag}
            </span>
          )}
          {keptWithoutFacts && (
            <span className="text-small text-ink-2">
              {line.refreshable
                ? t`This line has no Kept details stored, and the inbox prints from stored data. Refresh the line, or let the inbox look items up again in the inbox settings, to choose a style.`
                : t`This line was parked without the item's Kept details and cannot look them up again, so it prints its generic label. Park it again from Kept to choose a style.`}
            </span>
          )}
          {keptEdit && <KeptLayoutChip line={line} name={name} open={layoutOpen} onToggle={() => setLayoutOpen((v) => !v)} panelId={panelId} />}
          {options && (
            <label className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small" data-no-toggle>
              <span>{t`Layout`}</span>
              <select
                value={stored ?? ""}
                aria-label={t`Layout of ${name}`}
                // min-w-0 below sm: the row's text column is about 220 px wide at 320 px, narrower than the 15 rem the select keeps from sm up.
                className="h-11 min-w-0 max-w-full flex-1 rounded-r2 border border-line-strong bg-sunken px-3 text-ink sm:min-w-60 sm:max-w-72"
                onChange={(e) => onLayout(e.target.value as ContentType)}
              >
                {stored === null && <option value="" disabled />}
                {options.map((c) => (
                  <option key={c} value={c}>
                    {contentLabel(c)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </div>

      {!readOnly && !isImage && (
        <div className="col-start-2 flex flex-wrap items-center gap-2 sm:col-start-3">
          <Copies line={line} name={name} onCopies={onCopies} onError={onError} />
          <Button className={SECONDARY_BUTTON} aria-label={t`Remove ${name}`} onPress={onRemove}>
            {t`Remove`}
          </Button>
        </div>
      )}
      {!readOnly && isImage && (
        <div className="col-start-2 sm:col-start-3">
          <Button className={SECONDARY_BUTTON} aria-label={t`Remove ${name}`} onPress={onRemove}>
            {t`Remove`}
          </Button>
        </div>
      )}
      {keptEdit && layoutOpen && <KeptLayoutPanel line={line} name={name} editor={keptEdit} panelId={panelId} />}
    </li>
  );
}
