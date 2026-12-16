// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useId, useState } from "react";
import { Button } from "react-aria-components";
import { StatusBadge } from "../../../shell/StatusBadge";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { useAdminPrinters } from "../api";
import { type LabelPrinter } from "../grocyLabel";
import { isIntegrationApp } from "../integrations/apps";
import { findTab } from "../integrations/tabs";
import { isRulesChanged, usePatchRule, usePrintRules, useSetOrder, type IntegrationRules, type RuleRead } from "./api";
import { ArrowIcon, Breadcrumb, ChevronIcon, GripIcon, ReloadNotice, Sentence } from "./parts";
import { defaultSummary, ruleSummary, unavailablePrinters, type Words } from "./ruleSummary";
import { useRuleWords } from "./useRuleWords";

const rulesApi = getRouteApi("/settings/rules");

const ICON_BUTTON =
  "press flex size-11 shrink-0 items-center justify-center rounded-r2 text-ink-2 transition-colors duration-150 data-[disabled]:opacity-40 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link [@media(hover:hover)]:data-[hovered]:bg-sunken [@media(hover:hover)]:data-[hovered]:text-ink";
const LINK_BUTTON = `${SECONDARY_BUTTON} h-11 shrink-0`;

/** The enable switch of a row: a native checkbox (role switch), so touch, keyboard and pointer all behave the same. */
function RuleSwitch({ checked, onChange, disabled }: { checked: boolean; onChange: (value: boolean) => void; disabled: boolean }) {
  const { t } = useLingui();
  return (
    <label className="group relative flex size-11 shrink-0 items-center justify-center has-[:disabled]:opacity-60">
      <input type="checkbox" role="switch" aria-label={t`Rule enabled`} checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="peer sr-only" />
      <span
        aria-hidden="true"
        className="flex h-6 w-11 items-center rounded-full bg-line-strong px-0.5 transition-colors duration-150 peer-checked:bg-accent peer-focus-visible:outline-3 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-link"
      >
        <span className="size-5 rounded-full bg-surface transition-transform duration-150 ease-out group-has-[:checked]:translate-x-5" />
      </span>
    </label>
  );
}

function RuleRow({
  rule,
  source,
  printers,
  words,
  index,
  last,
  busy,
  dragging,
  dropTarget,
  onMove,
  onToggle,
  drag,
}: {
  rule: RuleRead;
  source: IntegrationRules;
  printers: readonly LabelPrinter[] | null;
  words: Words;
  index: number;
  last: boolean;
  busy: boolean;
  dragging: boolean;
  dropTarget: boolean;
  onMove: (from: number, to: number) => void;
  onToggle: (enabled: boolean) => void;
  drag: { start: () => void; over: () => void; drop: () => void; end: () => void };
}) {
  const { t } = useLingui();
  const sentence = ruleSummary(rule, source, printers, words);
  const missing = rule.outcome.kind === "print" ? unavailablePrinters(rule.outcome.decisions, printers) : [];
  const named = rule.name !== null && rule.name !== "";
  return (
    <li
      onDragOver={(event) => {
        event.preventDefault();
        drag.over();
      }}
      onDrop={(event) => {
        event.preventDefault();
        drag.drop();
      }}
      onDragEnd={drag.end}
      className={`grid grid-cols-[auto_auto_minmax(0,1fr)] items-start gap-x-1 gap-y-1 rounded-r2 border border-line px-2 py-2 transition-colors duration-150 md:grid-cols-[auto_auto_minmax(0,1fr)_auto] md:items-center ${rule.enabled ? "bg-surface" : "bg-sunken"} ${dragging ? "opacity-60" : ""} ${dropTarget ? "border-accent bg-accent-soft" : ""}`}
    >
      {/* Only the grip drags, so the text of the row can be selected; the move buttons are the keyboard's way. */}
      <span
        role="img"
        aria-label={t`Drag to reorder`}
        draggable
        onDragStart={(event) => {
          drag.start();
          event.dataTransfer?.setData?.("text/plain", rule.id);
          if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
          // The whole row follows the pointer, not just the grip.
          const row = event.currentTarget.closest("li");
          if (row) event.dataTransfer?.setDragImage?.(row, 16, 16);
        }}
        className="flex size-11 cursor-grab items-center justify-center text-ink-3 active:cursor-grabbing"
      >
        <GripIcon />
      </span>
      <RuleSwitch checked={rule.enabled} disabled={busy} onChange={onToggle} />
      <div className="flex min-w-0 flex-col gap-1.5 py-2">
        {named ? (
          <>
            <b className="break-words">{rule.name}</b>
            <Sentence text={sentence} className="break-words text-small text-ink-2" />
          </>
        ) : (
          <Sentence text={sentence} className="break-words font-bold" />
        )}
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {rule.source === "migration" ? <StatusBadge state="idle" label={t`Migrated from ${source.display_name} label settings`} /> : null}
          {rule.source === "preset" ? <StatusBadge state="idle" label={t`Preset`} /> : null}
          {rule.outcome.kind === "skip" ? <StatusBadge state="idle" label={t`Do not print`} /> : null}
          {rule.unreachable ? <StatusBadge state="warn" label={t`Never reached`} /> : null}
          {missing.length > 0 ? <StatusBadge state="warn" label={t`Printer not available`} /> : null}
        </div>
      </div>
      <div className="col-span-3 flex items-center justify-end gap-1 md:col-span-1">
        <Button aria-label={t`Move up`} isDisabled={busy || index === 0} onPress={() => onMove(index, index - 1)} className={ICON_BUTTON}>
          <ArrowIcon up />
        </Button>
        <Button aria-label={t`Move down`} isDisabled={busy || last} onPress={() => onMove(index, index + 1)} className={ICON_BUTTON}>
          <ArrowIcon up={false} />
        </Button>
        <Link to="/settings/rules/$integration/$rule" params={{ integration: source.integration, rule: rule.id }} aria-label={t`Edit rule`} className={LINK_BUTTON}>
          {t`Edit`}
        </Link>
      </div>
    </li>
  );
}

function DefaultRow({ source, printers, words, never }: { source: IntegrationRules; printers: readonly LabelPrinter[] | null; words: Words; never: boolean }) {
  const { t } = useLingui();
  const missing = unavailablePrinters([source.default], printers);
  const app = source.integration;
  return (
    <li className="grid grid-cols-[minmax(0,1fr)] items-center gap-2 rounded-r2 border border-dashed border-line bg-sunken px-3 py-3 md:grid-cols-[minmax(0,1fr)_auto]">
      <div className="flex min-w-0 flex-col gap-1.5">
        <Sentence text={defaultSummary(source.default, printers, words, source)} className="break-words font-bold" />
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          <StatusBadge state="idle" label={source.preset ? t`Integration default (preset)` : t`Integration default`} />
          {never ? <StatusBadge state="warn" label={t`Never reached`} /> : null}
          {missing.length > 0 ? <StatusBadge state="warn" label={t`Printer not available`} /> : null}
        </div>
      </div>
      {isIntegrationApp(app) && findTab(app, "labels") ? (
        <Link to="/settings/integrations/$app/$tab" params={{ app, tab: "labels" }} aria-label={t`Edit the default`} className={LINK_BUTTON}>
          {t`Edit default`}
        </Link>
      ) : null}
    </li>
  );
}

/** One integration: its rules in order, drag handle and move buttons, then the default as the last, fixed row. */
function Group({ source, printers, words }: { source: IntegrationRules; printers: readonly LabelPrinter[] | null; words: Words }) {
  const { t } = useLingui();
  const [open, setOpen] = useState(true);
  const [dragId, setDragId] = useState<string | null>(null);
  const [overId, setOverId] = useState<string | null>(null);
  const bodyId = useId();
  const order = useSetOrder();
  const patch = usePatchRule();
  const busy = order.isPending || patch.isPending;
  const rules = source.rules;
  const error = order.error ?? patch.error;
  const count = rules.length;

  const move = (from: number, to: number) => {
    if (busy || from === to || to < 0 || to >= rules.length) return;
    const ids = rules.map((r) => r.id);
    const [moved] = ids.splice(from, 1);
    ids.splice(to, 0, moved!);
    order.mutate({ integration: source.integration, version: source.version, ids });
  };
  const endDrag = () => {
    setDragId(null);
    setOverId(null);
  };

  return (
    <div role="group" aria-label={source.display_name} className={`${PANEL} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button aria-expanded={open} aria-controls={bodyId} onPress={() => setOpen(!open)} className="press flex min-h-11 items-center gap-2 rounded-r2 pr-2 text-left data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link">
          <ChevronIcon open={open} />
          <h3 className="text-section font-bold">{source.display_name}</h3>
          <span className="text-small text-ink-2">{count === 0 ? t`No rules` : plural(count, { one: "# rule", other: "# rules" })}</span>
        </Button>
        <Link to="/settings/rules/$integration/$rule" params={{ integration: source.integration, rule: "new" }} className={LINK_BUTTON}>
          {t`Add rule`}
        </Link>
      </div>
      {error && !isRulesChanged(error) ? <p role="alert" className="text-small text-bad">{t`The change could not be saved.`}</p> : null}
      {isRulesChanged(error) ? <ReloadNotice onReload={() => (order.reset(), patch.reset())} /> : null}
      <div id={bodyId} hidden={!open}>
        {open ? (
          <ul aria-label={t`${source.display_name} rules`} aria-busy={busy} className="flex flex-col gap-2">
            {rules.map((rule, index) => (
              <RuleRow
                key={rule.id}
                rule={rule}
                source={source}
                printers={printers}
                words={words}
                index={index}
                last={index === rules.length - 1}
                busy={busy}
                dragging={dragId === rule.id}
                dropTarget={dragId !== null && dragId !== rule.id && overId === rule.id}
                onMove={move}
                onToggle={(enabled) => patch.mutate({ integration: source.integration, id: rule.id, version: source.version, rule: { enabled } })}
                drag={{
                  start: () => setDragId(rule.id),
                  over: () => dragId !== null && setOverId(rule.id),
                  drop: () => {
                    const from = rules.findIndex((r) => r.id === dragId);
                    endDrag();
                    if (from >= 0) move(from, index);
                  },
                  end: endDrag,
                }}
              />
            ))}
            <DefaultRow source={source} printers={printers} words={words} never={rules.some((r) => r.enabled && r.conditions.length === 0)} />
          </ul>
        ) : null}
        {open && count === 0 ? <p className="pt-2 text-small text-ink-2">{t`Everything follows the default.`}</p> : null}
      </div>
    </div>
  );
}

/** Settings › Print rules: one ordered rule set per integration; the first rule that fits decides. */
export function RulesPage() {
  const { t } = useLingui();
  const rules = usePrintRules();
  const adminPrinters = useAdminPrinters();
  const words = useRuleWords();
  const { integration: only } = rulesApi.useSearch();
  const all = rules.data?.integrations ?? [];
  // An integration that is not there shows them all: the page is never empty because of a link.
  const filtered = only !== undefined && all.some((source) => source.integration === only);
  const shown = filtered ? all.filter((source) => source.integration === only) : all;
  // `null` while the printers are not known: nothing then says a named printer is missing.
  const printers: readonly LabelPrinter[] | null = adminPrinters.isSuccess ? adminPrinters.data : null;
  return (
    <div className="flex flex-col gap-6">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Print rules` }]} />
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex max-w-prose flex-col gap-1">
          <h2 className="text-title font-bold">{t`Print rules`}</h2>
          <p className="text-ink-2">{t`One ordered set of rules decides, for each label another app sends, whether it prints now, waits in the inbox or is not printed. The first rule that fits wins; everything else follows the integration's default.`}</p>
        </div>
        <Link to="/settings/rules/test" className={LINK_BUTTON}>
          {t`Test rules`}
        </Link>
      </header>
      {rules.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {rules.isError ? <p role="alert">{t`The rules could not be loaded.`}</p> : null}
      {shown.map((source) => <Group key={source.integration} source={source} printers={printers} words={words} />)}
      {filtered ? (
        <Link to="/settings/rules" className={`${LINK_BUTTON} self-start`}>
          {t`Show all integrations`}
        </Link>
      ) : null}
    </div>
  );
}
