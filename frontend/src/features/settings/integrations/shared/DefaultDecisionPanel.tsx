// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { useSheetTypes, type SheetTypeRead } from "../../../archive/api";
import { NoTypesInstalled } from "../../../archive/NoTypesInstalled";
import { useContentTypeLabel } from "../../../lookup/apps";
import type { ContentType } from "../../../lookup/cart";
import { typeLabel } from "../../../sheets/typeLabel";
import { PANEL } from "../../../ui";
import { HINT, LABEL, SelectField } from "../../controls";
import {
  KEEP_LAYOUT,
  MAX_DEFAULT_COPIES,
  defaultIssue,
  defaultNeedsSheetType,
  labelPrinterOptions,
  sameDraft,
  type GrocyDefaultDraft,
  type LabelPrinter,
} from "../../grocyLabel";
import type { IntegrationRules } from "../../rules/api";
import { Segmented } from "../../rules/RuleEditor";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const ICON_STEP = `press flex size-11 items-center justify-center rounded-r2 border border-line-strong bg-surface text-lg font-bold text-ink data-[disabled]:opacity-40 ${FOCUS}`;

/** What the panel says about its integration; the caller words it, so each integration keeps its own sentences. */
export interface DefaultDecisionTexts {
  title: string;
  description: string;
  /** Shown while the integration has no saved default (a preset one): until you save one, what happens to a label. */
  presetHint: string;
  /** The refusal sentence under a sheet type that is archived or gone: what the source's labels then meet. */
  sheetTypeUnavailable: string;
  /** A source that sets the copies itself (Kept): what the locked Copies field says and the sentence under it. */
  copiesFromSource?: { value: string; hint: string };
}

/** The default decision: what happens to a label that no rule picks. */
function DefaultFields({
  source,
  draft,
  onChange,
  printers,
  types,
  texts,
}: {
  source: IntegrationRules;
  draft: GrocyDefaultDraft;
  onChange: (next: GrocyDefaultDraft) => void;
  printers: readonly LabelPrinter[] | null;
  types: readonly SheetTypeRead[] | null;
  texts: DefaultDecisionTexts;
}) {
  const copiesFromSource = texts.copiesFromSource;
  const { t } = useLingui();
  const contentType = useContentTypeLabel();
  const issue = defaultIssue(draft, printers, types);
  const showSheetType = defaultNeedsSheetType(draft, printers);
  const active = (types ?? []).filter((type) => type.archived_at === null);
  const typeOptions = active.map((type) => ({ id: type.key, label: typeLabel(type), description: type.key }));
  // A stored type that is archived or gone stays visible as it is: no silent fallback.
  if (draft.sheetType !== "" && !active.some((type) => type.key === draft.sheetType)) typeOptions.push({ id: draft.sheetType, label: draft.sheetType, description: draft.sheetType });
  const printerOptions = labelPrinterOptions(printers, draft.printer, t`First enabled tape printer`, (slug) => t`${slug} (not available)`, { tape: t`Tape printers`, page: t`Page printers` });
  const layouts = source.layouts.map((l) => ({ id: l, label: contentType(l as ContentType) }));
  if (draft.layout === KEEP_LAYOUT) layouts.push({ id: KEEP_LAYOUT, label: t`Stored layout (kept as it is)` });
  else if (draft.layout !== "" && !source.layouts.includes(draft.layout)) layouts.push({ id: draft.layout, label: draft.layout });
  const layoutOptions = [{ id: "", label: t`Hub default` }, ...layouts];
  return (
    <div className="flex flex-col gap-4">
      <Segmented
        label={t`What happens`}
        value={draft.target}
        onChange={(target) => onChange({ ...draft, target: target as GrocyDefaultDraft["target"] })}
        options={[
          { id: "print_now", label: t`Print now` },
          { id: "inbox", label: t`Print in the inbox` },
        ]}
      />
      <div className="grid gap-4 md:grid-cols-2">
        {draft.target === "print_now" ? (
          <SelectField
            label={t`Printer`}
            value={draft.printer}
            options={printerOptions}
            // A printer change drops the sheet type unless the new printer needs one: a type belongs to a page printer.
            onChange={(printer) => onChange({ ...draft, printer, sheetType: printer === draft.printer ? draft.sheetType : "" })}
          />
        ) : null}
        {showSheetType ? (
          <div className="flex min-w-0 flex-col gap-2">
            <SelectField
              label={t`Sheet type`}
              value={draft.sheetType}
              options={typeOptions}
              onChange={(sheetType) => onChange({ ...draft, sheetType })}
              placeholder={t`Choose a sheet type`}
              isInvalid={issue !== undefined}
              errorMessage={issue === "sheet_type_unavailable" ? texts.sheetTypeUnavailable : t`Choose a sheet type for this page printer.`}
            />
            <p className={HINT}>{t`A label takes the next free cell of the fullest started sheet of this type, else a new sheet.`}</p>
            {types !== null && types.length === 0 ? <NoTypesInstalled /> : null}
          </div>
        ) : null}
        <SelectField label={t`Layout`} value={draft.layout} options={layoutOptions} onChange={(layout) => onChange({ ...draft, layout })} />
        {source.copies_from_source && copiesFromSource ? (
          <div className="flex flex-col gap-1.5">
            <span id={`${source.integration}-copies-label`} className={LABEL}>
              {t`Copies`}
            </span>
            <span aria-labelledby={`${source.integration}-copies-label`} aria-describedby={`${source.integration}-copies-hint`} className="flex min-h-11 items-center rounded-r2 border border-line bg-sunken px-3 text-ink-2">
              {copiesFromSource.value}
            </span>
            <p id={`${source.integration}-copies-hint`} className={HINT}>
              {copiesFromSource.hint}
            </p>
          </div>
        ) : (
          <div role="group" aria-label={t`Copies`} className="flex flex-col gap-1.5">
            <span className={LABEL} aria-hidden="true">
              {t`Copies`}
            </span>
            <div className="flex items-center gap-2">
              <Button aria-label={t`Fewer copies`} isDisabled={draft.copies <= 1} onPress={() => onChange({ ...draft, copies: draft.copies - 1 })} className={ICON_STEP}>
                −
              </Button>
              <span className="min-w-8 text-center font-bold tabular-nums">{draft.copies}</span>
              <Button aria-label={t`More copies`} isDisabled={draft.copies >= MAX_DEFAULT_COPIES} onPress={() => onChange({ ...draft, copies: draft.copies + 1 })} className={ICON_STEP}>
                +
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/** The sheet types a default decision may name, archived ones too: a stored type that is archived must be told apart from one that is gone. */
export const useDefaultSheetTypes = () => {
  const query = useSheetTypes({ include_archived: true });
  const types: readonly SheetTypeRead[] | null = query.isSuccess ? query.data : null;
  return types;
};

/**
 * The default panel of one integration: the decision for a label no rule picks. The Save bar is not in it unless the
 * caller passes a `footer` (Grocy's sits at the end of the tab, see its root).
 */
export function DefaultDecisionPanel({
  source,
  draft,
  stored,
  onChange,
  printers,
  types,
  printersFailed,
  texts,
  footer,
}: {
  source: IntegrationRules;
  draft: GrocyDefaultDraft;
  stored: GrocyDefaultDraft;
  onChange: (next: GrocyDefaultDraft) => void;
  printers: readonly LabelPrinter[] | null;
  types: readonly SheetTypeRead[] | null;
  printersFailed: boolean;
  texts: DefaultDecisionTexts;
  footer?: ReactNode;
}) {
  const { t } = useLingui();
  const heading = `${source.integration}-default-heading`;
  return (
    <section aria-labelledby={heading} className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-col gap-1">
        <h3 id={heading} className="text-section font-bold">
          {texts.title}
        </h3>
        <p className="text-ink-2">{texts.description}</p>
        {source.preset && sameDraft(draft, stored) ? <p className={HINT}>{texts.presetHint}</p> : null}
      </div>
      <DefaultFields source={source} draft={draft} onChange={onChange} printers={printers} types={types} texts={texts} />
      {printersFailed ? <p className={HINT}>{t`The printers could not be loaded. A saved printer is shown by its short name.`}</p> : null}
      {footer}
    </section>
  );
}
