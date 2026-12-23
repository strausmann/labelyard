// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useMemo, useState } from "react";
import { Radio, RadioGroup } from "react-aria-components";
import { useSheetTypes } from "../../archive/api";
import { usePrinterStatus, type Printer } from "../../printers/api";
import { HINT, LABEL, SelectField } from "../../settings/controls";
import { useNextCode, useSheet, useSheets } from "../api";
import type { GridCell } from "../cellState";
import { SheetGrid } from "../SheetGrid";
import { SheetTypeCombobox } from "../SheetTypeCombobox";
import { typeLabel } from "../typeLabel";
import { lastType } from "./lastType";
import { fittingFirst, freeOf, judgeSheet, pickTray, type Fill, type Target } from "./plan";
import { SheetPicker } from "./SheetPicker";

const NO_CELLS: readonly number[] = [];

export const toggleCell = (list: readonly number[], cell: number, limit = Infinity) =>
  list.includes(cell) ? list.filter((n) => n !== cell) : list.length < limit ? [...list, cell].sort((a, b) => a - b) : list;

export interface SheetChoiceInput {
  printer: Printer;
  /** How many labels the run has to place. */
  needed: number;
  /** A sheet code from `/inbox?sheet=<code>`. */
  preselectedSheet?: string | undefined;
  /** A tray key from `/inbox?tray=<key>`. */
  preselectedTray?: string | undefined;
  /** Called when a choice changes what a shown error, change note or override was about. */
  onReset: () => void;
}

/**
 * Which sheet type, which sheet, which cells and which tray: the choices both sheet sections (the item view and the
 * print inbox) make before they ask the hub for a preview. A null choice means "the default derived here".
 */
export function useSheetChoice({ printer, needed, preselectedSheet, preselectedTray, onReset }: SheetChoiceInput) {
  const status = usePrinterStatus(printer.id);
  // Archived types are asked for too: their existing sheets keep printing, only new sheets are refused.
  const types = useSheetTypes({ include_archived: true });
  const sheetsQuery = useSheets({ state: "active" });
  const linked = useSheet(preselectedSheet ?? "");

  // An archived type is offered only while one of its active sheets still has a free cell; active types come first.
  const typeList = useMemo(() => {
    const roomy = (key: string) => (sheetsQuery.data ?? []).some((s) => s.type_key === key && s.state === "active" && !s.asn && freeOf(s) > 0);
    const offered = (types.data ?? []).filter((x) => !x.archived_at || roomy(x.key));
    return [...offered.filter((x) => !x.archived_at), ...offered.filter((x) => x.archived_at)];
  }, [types.data, sheetsQuery.data]);

  const [typeChoice, setTypeChoice] = useState<string | null>(null);
  const [targetChoice, setTargetChoice] = useState<Target | null>(null);
  const [trayChoice, setTrayChoice] = useState<string | null>(null);
  const [fillMode, setFillModeState] = useState<Fill["mode"]>("first_free");
  // Chosen and skipped cells are cells of one sheet; they are read back only while that sheet is the target.
  const [cellState, setCellState] = useState<{ sheet: string; chosen: readonly number[]; skipped: readonly number[] } | null>(null);

  // --- the sheet of the link, if any ---
  const linkedSheet = linked.data;
  const linkedVerdict = linkedSheet ? judgeSheet(linkedSheet, linkedSheet.type_key) : null;
  const linkedUsable = linkedSheet && linkedVerdict?.kind === "ok" ? linkedSheet : null;
  const { t } = useLingui();
  const linkNote = !preselectedSheet
    ? null
    : linked.isError
      ? t`The hub does not know a sheet ${preselectedSheet}.`
      : linkedVerdict?.kind === "discarded"
        ? t`${preselectedSheet} is discarded and cannot take labels any more.`
        : linkedVerdict?.kind === "asn"
          ? t`${preselectedSheet} is reserved for ASN labels and takes no other label.`
          : linkedVerdict?.kind === "full"
            ? t`${preselectedSheet} has no free cell left.`
            : null;

  // --- type ---
  const remembered = lastType.get(printer.id);
  const rememberedType = typeList.find((x) => x.key === remembered)?.key ?? null;
  // Nothing chosen or remembered: a type that has a sheet with room, else the first.
  const typeWithRoom = typeList.find((x) => (sheetsQuery.data ?? []).some((s) => s.type_key === x.key && s.state === "active" && !s.asn && freeOf(s) > 0))?.key ?? null;
  // A hand-made choice holds only while its type is still offered: a sheet.updated event can take the last
  // free cell of an archived type, and the picker then stops listing it. The choice gives way to the same
  // default as when nothing was chosen, instead of keeping a type that can neither be listed nor get a new sheet.
  const choiceOffered = typeChoice !== null && typeList.some((x) => x.key === typeChoice);
  const typeKey = (choiceOffered ? typeChoice : null) ?? linkedUsable?.type_key ?? rememberedType ?? typeWithRoom ?? typeList[0]?.key ?? null;
  const type = typeList.find((x) => x.key === typeKey) ?? null;
  // The short name (vendor and code): it goes into one-line sentences ("New {name} sheet, becomes {code}") that cannot wrap.
  const typeName = type ? typeLabel(type) : (typeKey ?? "");
  // An archived type offers no new sheet: neither as target, nor as the place for a rest.
  // Asked of the complete list, not of `typeList`, which leaves out an archived type without room.
  const archivedType = !!(types.data ?? []).find((x) => x.key === typeKey)?.archived_at;

  // --- sheets of the type ---
  const usable = useMemo(
    // A sheet the ASN job printed takes no other label, so it is never one of the sheets to choose from.
    () => (sheetsQuery.data ?? []).filter((s) => s.type_key === typeKey && s.state === "active" && !s.asn && freeOf(s) > 0),
    [sheetsQuery.data, typeKey],
  );
  const nextCode = useNextCode(archivedType ? null : typeKey);
  const ranked = fittingFirst(usable, needed);
  const linkedHere = linkedUsable && linkedUsable.type_key === typeKey ? linkedUsable.code : null;
  const defaultTarget: Target | null = !typeKey
    ? null
    : linkedHere
      ? { kind: "sheet", code: linkedHere }
      : ranked[0]?.fits
        ? { kind: "sheet", code: ranked[0].sheet.code }
        : archivedType
          ? ranked[0]
            ? { kind: "sheet", code: ranked[0].sheet.code }
            : null
          : sheetsQuery.isPending || types.isPending
            ? null
            : { kind: "new" };
  // A picked target counts only while it is valid for the CURRENT type, however the type came about: a sheet must
  // still be one of the type's sheets with a free cell, a new sheet only for a type that is not archived.
  const targetValid =
    targetChoice !== null && (targetChoice.kind === "sheet" ? usable.some((s) => s.code === targetChoice.code) : !archivedType);
  const target = (targetValid ? targetChoice : null) ?? defaultTarget;
  const sheetCode = target?.kind === "sheet" ? target.code : null;
  // Chosen and skipped cells belong to the sheet they were made on. When the target moves to another sheet by itself (the
  // labels no longer fit, the list changed), they are dropped for good: they are not brought back when it moves back (267-13).
  if (cellState && cellState.sheet !== sheetCode) setCellState(null);
  const mine = cellState && sheetCode !== null && cellState.sheet === sheetCode ? cellState : null;
  const chosen = mine?.chosen ?? NO_CELLS;
  const skipped = mine?.skipped ?? NO_CELLS;

  // --- tray ---
  const trays = (status.data?.trays ?? []).filter((x) => x.enabled);
  const tray = pickTray(trays, trayChoice, preselectedTray);

  const fill: Fill = { mode: sheetCode ? fillMode : "first_free", chosen, skipped };
  // Chosen cells take one label each; a sheet with fewer free cells than labels takes what it has (#277).
  const targetSheet = usable.find((s) => s.code === sheetCode);
  const chooseLimit = Math.min(needed, targetSheet ? freeOf(targetSheet) : needed);
  const chosenReady = fill.mode !== "choose" || (chosen.length > 0 && chosen.length === chooseLimit);

  const chooseType = (key: string) => {
    lastType.set(printer.id, key);
    setTypeChoice(key);
    setTargetChoice(null);
    setCellState(null);
    onReset();
  };
  const chooseTarget = (next: Target) => {
    setTargetChoice(next);
    setCellState(null);
    onReset();
  };
  const setFillMode = (mode: Fill["mode"]) => {
    setFillModeState(mode);
    onReset();
  };

  return {
    status,
    typeList,
    typeKey,
    typeName,
    archivedType,
    usable,
    nextCode,
    target,
    sheetCode,
    fillMode,
    setFillMode,
    fill,
    chosen,
    skipped,
    setCellState,
    trays,
    tray,
    setTrayChoice,
    linkNote,
    chooseType,
    chooseTarget,
    chooseLimit,
    chosenReady,
  };
}

export type SheetChoice = ReturnType<typeof useSheetChoice>;

/** The fields of the choice: type and tray, the sheet, the archived note, the link note, which cells. */
export function SheetChoiceFields({ choice, needed }: { choice: SheetChoice; needed: number }) {
  const { t } = useLingui();
  const { typeKey, tray, trays, sheetCode, fillMode, chosen, skipped } = choice;
  const trayLabel = tray?.label ?? "";
  const trayText = t`Tray: ${trayLabel}`;
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <SheetTypeCombobox label={t`Sheet type`} types={choice.typeList} value={typeKey ?? ""} onChange={choice.chooseType} />
        {tray && trays.length > 1 ? (
          <SelectField label={t`Tray`} value={tray.key} options={trays.map((x) => ({ id: x.key, label: x.label }))} onChange={choice.setTrayChoice} />
        ) : tray ? (
          <p className={`${HINT} self-end`}>{trayText}</p>
        ) : (
          <p className={`${HINT} self-end`}>{t`The printer chooses the tray itself.`}</p>
        )}
      </div>

      {typeKey && (
        <SheetPicker
          typeKey={typeKey}
          typeLabel={choice.typeName}
          sheets={choice.usable}
          needed={needed}
          value={choice.target}
          onChange={choice.chooseTarget}
          newCode={choice.nextCode.data?.code ?? null}
          allowNew={!choice.archivedType}
        />
      )}
      {choice.archivedType && (
        <p className={`${HINT} m-0`}>{t`This sheet type is archived. It offers no new sheets, but the sheets you have keep printing.`}</p>
      )}
      {choice.linkNote && <p role="alert" className="text-small font-bold">{choice.linkNote}</p>}

      {sheetCode && (
        <RadioGroup value={fillMode} onChange={(v) => choice.setFillMode(v as Fill["mode"])} className="flex flex-col gap-1">
          <span className={LABEL}>{t`Cells`}</span>
          <div className="flex flex-wrap gap-x-5">
            <FillOption value="first_free" label={t`First free cells`} />
            <FillOption value="choose" label={t`Choose cells`} />
          </div>
        </RadioGroup>
      )}

      {sheetCode && fillMode === "choose" && (
        <ChooseCells
          code={sheetCode}
          chosen={chosen}
          needed={choice.chooseLimit}
          labels={needed}
          onToggle={(cell) => choice.setCellState({ sheet: sheetCode, chosen: toggleCell(chosen, cell, choice.chooseLimit), skipped })}
        />
      )}
    </>
  );
}

const RADIO =
  "group flex min-h-11 cursor-pointer items-center gap-2 rounded-r2 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/** A radio with a visible ring and dot: the choice is never only a label. */
function FillOption({ value, label }: { value: Fill["mode"]; label: string }) {
  return (
    <Radio value={value} className={RADIO}>
      <span
        aria-hidden="true"
        className="flex size-5 shrink-0 items-center justify-center rounded-full border-2 border-line-strong bg-sunken group-data-[selected]:border-accent"
      >
        <span className="size-2.5 scale-0 rounded-full bg-accent transition-transform duration-150 ease-out group-data-[selected]:scale-100" />
      </span>
      {label}
    </Radio>
  );
}

/** The sheet's own cells to pick from: free ones can be chosen, the ones chosen read as new. */
function ChooseCells({ code, chosen, needed, labels, onToggle }: { code: string; chosen: readonly number[]; needed: number; labels: number; onToggle: (cell: number) => void }) {
  const { t } = useLingui();
  const sheet = useSheet(code);
  const cells: GridCell[] = useMemo(() => {
    const own = (sheet.data?.cells ?? []).map((c) => ({ cell: c.cell, state: c.state, ...(c.purpose ? { purpose: c.purpose } : {}) }));
    return [...own, ...chosen.map((cell) => ({ cell, state: "new" as const }))];
  }, [sheet.data, chosen]);
  if (!sheet.data) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  const count = chosen.length;
  const free = freeOf(sheet.data);
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {free < labels && (
        <p role="status" className="font-bold">
          {t`${code} has ${free} free cells: choose them for the first ${free} of ${labels} labels. The rest goes onto the next sheet.`}
        </p>
      )}
      <p className="font-bold tabular-nums">{t`${count} of ${needed} cells chosen`}</p>
      <SheetGrid
        geometry={sheet.data.geometry}
        cells={cells}
        mode="select"
        label={code}
        onToggle={onToggle}
        selectable={(c) => c.state === "free" || c.state === "new"}
      />
    </div>
  );
}
