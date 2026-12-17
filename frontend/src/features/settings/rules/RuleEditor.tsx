// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { getRouteApi, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button, Checkbox, CheckboxGroup, Label, Radio, RadioGroup, TextArea, TextField } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { NotFoundPage } from "../../../pages/placeholders";
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from "../../ui";
import { useSheetTypes } from "../../archive/api";
import { useContentTypeLabel } from "../../lookup/apps";
import type { ContentType } from "../../lookup/cart";
import { typeLabel } from "../../sheets/typeLabel";
import { useAdminPrinters } from "../api";
import { FIELD } from "../../../shell/SignIn";
import { HINT, LABEL, ModalDialog, SelectField, TextInput } from "../controls";
import { labelPrinterOptions, type LabelPrinter } from "../grocyLabel";
import { CopiesFromSource } from "../integrations/shared/CopiesFromSource";
import { ACTION_BAR } from "../integrations/styles";
import { useUnsavedGuard } from "../integrations/useUnsavedGuard";
import {
  errorFields,
  isRulesChanged,
  printRulesKey,
  useCreateRule,
  useDeleteRule,
  usePatchRule,
  usePrintRules,
  type IntegrationRules,
  type PrintRules,
  type PropertyRead,
  type RuleRead,
} from "./api";
import { KeptLayoutDetails, KeptStyleField } from "./KeptDecisionLayout";
import { Breadcrumb, ReloadNotice, Sentence } from "./parts";
import {
  draftFromRule,
  emptyDraft,
  fingerprint,
  MAX_CONDITIONS,
  MAX_COPIES,
  MAX_DECISIONS,
  needsSheetType,
  newCondition,
  newDecision,
  operatorShape,
  placeServerFields,
  problems,
  toBody,
  type ConditionDraft,
  type DecisionDraft,
  type RuleDraft,
  type ValueError,
} from "./ruleDraft";
import { ruleSummary } from "./ruleSummary";
import { useChoiceName, useOperatorName, usePropertyHint, usePropertyName, usePropertyTypeName, useRuleWords } from "./useRuleWords";

const route = getRouteApi("/settings/rules/$integration/$rule");

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
const CHIP = `press flex min-h-11 cursor-default items-center rounded-r2 border border-line-strong bg-surface px-4 font-bold text-ink transition-colors duration-150 data-[selected]:border-accent data-[selected]:bg-accent-soft ${FOCUS}`;
const SEGMENT = `press flex min-h-11 min-w-0 flex-1 cursor-default items-center justify-center px-2 text-center font-bold text-ink-2 transition-colors duration-150 sm:px-4 first:rounded-l-r2 last:rounded-r-r2 data-[selected]:bg-accent data-[selected]:text-accent-ink ${FOCUS}`;
export const ICON_STEP = `press flex size-11 items-center justify-center rounded-r2 border border-line-strong bg-surface text-ink text-lg font-bold data-[disabled]:opacity-40 ${FOCUS}`;
const DANGER_BUTTON = `press inline-flex h-11 items-center justify-center rounded-r2 border border-bad bg-surface px-4 text-small font-bold text-bad transition-colors duration-150 data-[disabled]:opacity-60 ${FOCUS}`;

/** A choice between a few words as one joined control (the mockups' segmented control). */
export function Segmented({ label, value, onChange, options }: { label: string; value: string; onChange: (value: string) => void; options: { id: string; label: string }[] }) {
  return (
    <RadioGroup value={value} onChange={onChange} className="flex flex-col gap-1.5">
      <Label className={LABEL}>{label}</Label>
      <div className="flex rounded-r2 border border-line-strong bg-sunken">
        {options.map((o) => (
          <Radio key={o.id} value={o.id} className={SEGMENT}>
            {o.label}
          </Radio>
        ))}
      </div>
    </RadioGroup>
  );
}

function useValueError(): (error: ValueError) => string {
  const { t } = useLingui();
  return (error) => {
    switch (error) {
      case "choose_one":
        return t`Choose a value.`;
      case "choose_some":
        return t`Choose at least one value.`;
      case "enter_text":
        return t`Enter a value. An empty text would fit every label.`;
      case "enter_number":
        return t`Enter a number.`;
      case "enter_numbers":
        return t`Enter at least one number, one per line.`;
      case "enter_lines":
        return t`Enter at least one value, one per line.`;
      case "too_long":
        return t`A value is longer than 120 characters.`;
      case "too_many":
        return t`At most 50 values.`;
      case "choose_yes_no":
        return t`Choose yes or no.`;
    }
  };
}

function useServerMessage(): (code: string, field: string) => string {
  const { t } = useLingui();
  return (code, field) => {
    switch (code) {
      case "unknown_printer":
        return t`This printer does not exist any more. Choose another one.`;
      case "unknown_sheet_type":
        return t`This sheet type does not exist any more. Choose another one.`;
      case "sheet_type_archived":
        return t`This sheet type is archived. Choose another one.`;
      case "sheet_type_required":
        return t`Choose a sheet type.`;
      default:
        return field === "layout" ? t`This integration does not offer this layout.` : t`The server did not accept this. Check the field and try again.`;
    }
  };
}

function ConditionRow({
  index,
  condition,
  source,
  error,
  serverError,
  onChange,
  onRemove,
}: {
  index: number;
  condition: ConditionDraft;
  source: IntegrationRules;
  error: ValueError | null;
  serverError: string | null;
  onChange: (next: ConditionDraft) => void;
  onRemove: () => void;
}) {
  const { t } = useLingui();
  const propertyName = usePropertyName();
  const propertyHint = usePropertyHint();
  const typeName = usePropertyTypeName();
  const operatorName = useOperatorName();
  const choiceName = useChoiceName();
  const valueError = useValueError();
  const property: PropertyRead | undefined = source.properties.find((p) => p.name === condition.property);
  const shape = operatorShape(property, condition.op);
  const message = error ? valueError(error) : serverError;
  const invalid = message !== null;
  const describe = message ? <span className="font-bold text-bad">{message}</span> : undefined;

  const setProperty = (name: string) => {
    const next = source.properties.find((p) => p.name === name);
    onChange({ ...condition, property: name, op: next?.operators[0]?.name ?? "is", text: "", choices: [], bool: null });
  };
  const setOp = (op: string) => {
    const was = operatorShape(property, condition.op);
    const now = operatorShape(property, op);
    // Between a single value and a list the value stays where it makes sense: the first one, or the same text.
    const choices = now === "list" ? condition.choices : condition.choices.slice(0, 1);
    const text = was === "list" && now === "one" ? (condition.text.split("\n")[0] ?? "") : condition.text;
    onChange({ ...condition, op, choices, text });
  };

  let valueControl: ReactNode = null;
  if (shape !== "none") {
    if (property?.type === "enum") {
      const options = property.choices.map((c) => ({ id: c, label: choiceName(c, true) }));
      valueControl =
        shape === "list" ? (
          <CheckboxGroup value={condition.choices} onChange={(choices) => onChange({ ...condition, choices })} isInvalid={invalid} className="flex flex-col gap-1.5">
            <Label className={LABEL}>{t`Value`}</Label>
            <div className="flex flex-wrap gap-2">
              {options.map((o) => (
                <Checkbox key={o.id} value={o.id} className={CHIP}>
                  {o.label}
                </Checkbox>
              ))}
            </div>
            {describe}
          </CheckboxGroup>
        ) : (
          <RadioGroup value={condition.choices[0] ?? null} onChange={(choice) => onChange({ ...condition, choices: [choice] })} isInvalid={invalid} className="flex flex-col gap-1.5">
            <Label className={LABEL}>{t`Value`}</Label>
            <div className="flex flex-wrap gap-2">
              {options.map((o) => (
                <Radio key={o.id} value={o.id} className={CHIP}>
                  {o.label}
                </Radio>
              ))}
            </div>
            {describe}
          </RadioGroup>
        );
    } else if (property?.type === "bool") {
      valueControl = (
        <RadioGroup value={condition.bool === null ? null : String(condition.bool)} onChange={(v) => onChange({ ...condition, bool: v === "true" })} isInvalid={invalid} className="flex flex-col gap-1.5">
          <Label className={LABEL}>{t`Value`}</Label>
          <div className="flex flex-wrap gap-2">
            <Radio value="true" className={CHIP}>
              {t`Yes`}
            </Radio>
            <Radio value="false" className={CHIP}>
              {t`No`}
            </Radio>
          </div>
          {describe}
        </RadioGroup>
      );
    } else if (shape === "list") {
      valueControl = (
        <TextField value={condition.text} onChange={(text) => onChange({ ...condition, text })} isInvalid={invalid} className="flex min-w-0 flex-col gap-1.5">
          <Label className={LABEL}>{t`Values, one per line`}</Label>
          <TextArea rows={3} spellCheck={false} className={`${FIELD} h-auto py-2 data-[invalid]:border-bad`} />
          {describe ? <span className={HINT}>{describe}</span> : null}
        </TextField>
      );
    } else {
      valueControl = (
        <TextInput
          label={t`Value`}
          value={condition.text}
          onChange={(text) => onChange({ ...condition, text })}
          inputMode={property?.type === "number" ? "decimal" : undefined}
          invalid={invalid}
          description={describe}
          maxLength={property?.type === "number" ? 40 : undefined}
        />
      );
    }
  }

  return (
    <div role="group" aria-label={t`Condition ${index + 1}`} className="grid gap-3 rounded-r2 border border-line p-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.4fr)_auto] md:items-start">
      <SelectField label={t`Property`} wideList={source.properties.some((p) => propertyHint(p.name, source.integration) !== null)} value={condition.property} options={source.properties.map((p) => {
          const hint = propertyHint(p.name, source.integration);
          return hint === null ? { id: p.name, label: propertyName(p.name, p.label, false, source.integration) } : { id: p.name, label: propertyName(p.name, p.label, false, source.integration), description: hint, badge: typeName(p.type) };
        })} onChange={setProperty} />
      <SelectField label={t`Operator`} value={condition.op} options={(property?.operators ?? []).map((o) => ({ id: o.name, label: operatorName(o.name) }))} onChange={setOp} />
      <div className="min-w-0">{valueControl}</div>
      <Button aria-label={t`Remove condition ${index + 1}`} onPress={onRemove} className={`${SECONDARY_BUTTON} justify-self-start md:mt-6`}>
        {t`Remove`}
      </Button>
    </div>
  );
}

function DecisionCard({
  index,
  decision,
  source,
  printers,
  sheetTypes,
  missingSheetType,
  serverFields,
  canRemove,
  migrated,
  onChange,
  onRemove,
}: {
  index: number;
  decision: DecisionDraft;
  source: IntegrationRules;
  printers: readonly LabelPrinter[] | null;
  sheetTypes: { key: string; vendor: string | null; product_codes: string[] }[];
  missingSheetType: boolean;
  serverFields: Map<string, string> | undefined;
  canRemove: boolean;
  /** The layout is still the one the update wrote from an rc.2 rule. */
  migrated: boolean;
  onChange: (next: DecisionDraft) => void;
  onRemove: () => void;
}) {
  const { t } = useLingui();
  const contentType = useContentTypeLabel();
  const serverMessage = useServerMessage();
  const sourceName = source.display_name;
  const printerName = printers?.find((p) => p.slug === decision.printer)?.name ?? decision.printer;
  const defaultPrinter = source.default.printer ? (printers?.find((p) => p.slug === source.default.printer)?.name ?? source.default.printer) : null;
  // A source of styles (Kept) has the Style field and the direction instead of the generic layouts.
  const styled = source.layout_kind === "kept_style";
  const defaultLayout = typeof source.default.layout?.content_type === "string" ? contentType(source.default.layout.content_type as ContentType) : null;
  const printerOptions = labelPrinterOptions(
    printers,
    decision.printer,
    defaultPrinter ? t`Integration default (${defaultPrinter})` : t`Integration default`,
    (slug) => t`${slug} (not available)`,
    { tape: t`Tape printers`, page: t`Page printers` },
  );
  const layoutOptions = [
    { id: "", label: defaultLayout ? t`Integration default (${defaultLayout})` : t`Integration default` },
    ...source.layouts.map((l) => ({ id: l, label: contentType(l as ContentType) })),
  ];
  const typeOptions = sheetTypes.map((s) => ({ id: s.key, label: typeLabel(s), description: s.key }));
  if (decision.sheetType !== "" && !typeOptions.some((o) => o.id === decision.sheetType)) typeOptions.push({ id: decision.sheetType, label: decision.sheetType, description: decision.sheetType });
  const serverText = (field: string) => (serverFields?.has(field) ? serverMessage(serverFields.get(field)!, field) : undefined);
  const showSheetType = needsSheetType(decision, printers);
  // A refusal for a field that has no control on screen (the target, the cut, the decision as a whole, or a printer or
  // sheet type that is hidden for this target) is said here, so it is never silent.
  const shownFields = new Set(["layout", "copies", ...(decision.target === "print_now" ? ["printer"] : []), ...(showSheetType ? ["sheet_type"] : [])]);
  const unplaced = [...(serverFields?.keys() ?? [])].filter((field) => !shownFields.has(field));
  const sheetTypeMessage = missingSheetType ? t`Choose a sheet type. ${printerName} prints onto sheets.` : serverText("sheet_type");

  return (
    <div role="group" aria-label={t`Decision ${index + 1}`} className="flex flex-col gap-4 rounded-r3 border border-line bg-sunken p-4">
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-bold">{t`Decision ${index + 1}`}</h4>
        {migrated && decision.keptLayout?.style === "classic" ? <span className="rounded-full bg-info-soft px-3 py-0.5 text-small font-bold">{t`Migrated: Classic`}</span> : null}
        {canRemove ? (
          <Button aria-label={t`Remove decision ${index + 1}`} onPress={onRemove} className={SECONDARY_BUTTON}>
            {t`Remove`}
          </Button>
        ) : null}
      </div>
      <Segmented
        label={t`What happens`}
        value={decision.target}
        onChange={(target) => onChange({ ...decision, target: target as DecisionDraft["target"] })}
        options={[
          { id: "print_now", label: t`Print now` },
          { id: "inbox", label: t`Print in the inbox` },
        ]}
      />
      <div className="grid gap-4 md:grid-cols-2">
        {decision.target === "print_now" ? (
          <SelectField
            label={t`Printer`}
            value={decision.printer}
            options={printerOptions}
            onChange={(printer) => onChange({ ...decision, printer, sheetType: "" })}
            isInvalid={serverText("printer") !== undefined}
            errorMessage={serverText("printer")}
          />
        ) : null}
        {showSheetType ? (
          <SelectField
            label={t`Sheet type`}
            value={decision.sheetType}
            options={typeOptions}
            onChange={(sheetType) => onChange({ ...decision, sheetType })}
            placeholder={t`Choose a sheet type`}
            isInvalid={sheetTypeMessage !== undefined}
            errorMessage={sheetTypeMessage}
          />
        ) : null}
        {styled ? (
          <KeptStyleField source={source} layout={decision.keptLayout} onChange={(keptLayout) => onChange({ ...decision, keptLayout })} errorMessage={serverText("layout")} />
        ) : (
          <SelectField
            label={t`Layout`}
            value={decision.layout}
            options={layoutOptions}
            onChange={(layout) => onChange({ ...decision, layout })}
            isInvalid={serverText("layout") !== undefined}
            errorMessage={serverText("layout")}
          />
        )}
        {source.copies_from_source ? (
          <CopiesFromSource id={`decision-${decision.id}`} value={t`As chosen in ${sourceName}`} hint={t`${sourceName}'s print dialog sets the number. A rule cannot change it.`} />
        ) : (
          <div role="group" aria-label={t`Copies`} className="flex flex-col gap-1.5">
            <span className={LABEL} aria-hidden="true">
              {t`Copies`}
            </span>
            <div className="flex items-center gap-2">
              <Button aria-label={t`Fewer copies`} isDisabled={decision.copies <= 1} onPress={() => onChange({ ...decision, copies: decision.copies - 1 })} className={ICON_STEP}>
                −
              </Button>
              <span className="min-w-8 text-center font-bold tabular-nums">{decision.copies}</span>
              <Button aria-label={t`More copies`} isDisabled={decision.copies >= MAX_COPIES} onPress={() => onChange({ ...decision, copies: decision.copies + 1 })} className={ICON_STEP}>
                +
              </Button>
            </div>
            {serverText("copies") ? <span className="text-small font-bold text-bad">{serverText("copies")}</span> : null}
          </div>
        )}
      </div>
      {styled ? <KeptLayoutDetails source={source} layout={decision.keptLayout} onChange={(keptLayout) => onChange({ ...decision, keptLayout })} migrated={migrated} /> : null}
      {unplaced.map((field) => (
        <p key={field} role="alert" className="text-small font-bold text-bad">
          {serverText(field)}
        </p>
      ))}
    </div>
  );
}

function EditorForm({ source, existing }: { source: IntegrationRules; existing: RuleRead | null }) {
  const { t } = useLingui();
  const navigate = useNavigate();
  const client = useQueryClient();
  const words = useRuleWords();
  const adminPrinters = useAdminPrinters();
  const sheetTypes = useSheetTypes({ include_archived: true });
  const printers: readonly LabelPrinter[] | null = adminPrinters.isSuccess ? adminPrinters.data : null;
  const create = useCreateRule();
  const patch = usePatchRule();
  const remove = useDeleteRule();
  const initial = useMemo(() => (existing ? draftFromRule(source, existing) : emptyDraft()), []); // eslint-disable-line react-hooks/exhaustive-deps
  const [draft, setDraft] = useState<RuleDraft>(initial);
  // The layouts the update wrote into a migrated rule, by decision: shown as stored with the rule until one is changed.
  const migratedLayouts = useMemo(() => new Map(existing?.source === "migration" ? initial.decisions.map((d) => [d.id, JSON.stringify(d.keptLayout ?? null)]) : []), []); // eslint-disable-line react-hooks/exhaustive-deps
  const [baseline, setBaseline] = useState(() => fingerprint(initial));
  // The version this edit started from: a rule set that moved on since is refused, never overwritten.
  const [baseVersion, setBaseVersion] = useState(source.version);
  const [done, setDone] = useState(false);
  // The rule is not on the server any more (deleted elsewhere, seen after a reload): nothing here can be saved.
  const [gone, setGone] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const leaving = useRef(false);
  const write = existing ? patch : create;
  const error = write.error ?? remove.error;
  const conflict = isRulesChanged(error);

  const found = useMemo(() => problems(draft, source, printers), [draft, source, printers]);
  const dirty = fingerprint(draft) !== baseline;
  const canSave = found.count === 0 && (existing === null || dirty) && !write.isPending && !conflict && !gone;
  const errorCode = error instanceof ApiError ? error.code : null;
  const server = useMemo(() => (conflict || !error ? null : placeServerFields(errorFields(error), errorCode, draft)), [error, errorCode, conflict, draft]);

  useEffect(() => {
    if (done && !leaving.current) void navigate({ to: "/settings/rules" });
  }, [done, navigate]);

  const edit = (next: (d: RuleDraft) => RuleDraft) => {
    // An edit answers a refusal of the server (the fields say what was wrong); a conflict stays until it is reloaded.
    if (!conflict) {
      write.reset();
      remove.reset();
    }
    setDraft(next);
  };
  const setCondition = (id: number, next: ConditionDraft) => edit((d) => ({ ...d, conditions: d.conditions.map((c) => (c.id === id ? next : c)) }));
  const setDecision = (id: number, next: DecisionDraft) => edit((d) => ({ ...d, decisions: d.decisions.map((x) => (x.id === id ? next : x)) }));

  const save = (leave: boolean) =>
    new Promise<boolean>((resolve) => {
      const body = toBody(draft, source, printers);
      const done_ = { onSuccess: () => ((leaving.current = leave), setDone(true), resolve(true)), onError: () => resolve(false) };
      if (existing) patch.mutate({ integration: source.integration, id: existing.id, version: baseVersion, rule: body }, done_);
      else create.mutate({ integration: source.integration, version: baseVersion, rule: body }, done_);
    });
  const guard = useUnsavedGuard(dirty && !done && !gone, { save: () => save(true), canSave });

  const reload = () => {
    write.reset();
    remove.reset();
    // What the server holds now (the reload has just fetched it), not what this render was drawn from.
    const fresh = client.getQueryData<PrintRules>(printRulesKey)?.integrations.find((i) => i.integration === source.integration) ?? source;
    setBaseVersion(fresh.version);
    const live = existing ? fresh.rules.find((r) => r.id === existing.id) : null;
    // A rule that was edited elsewhere starts over from what the server holds; a new one keeps what was typed.
    if (existing && live) {
      const next = draftFromRule(fresh, live);
      setDraft(next);
      setBaseline(fingerprint(next));
    } else if (existing) setGone(true);
  };

  const sentence = ruleSummary(toBody(draft, source, printers), source, printers, words);
  const title = existing ? (existing.name ? t`Rule: ${existing.name}` : t`Edit rule`) : t`New rule`;
  const reason = found.count > 0 ? plural(found.count, { one: "# field needs attention", other: "# fields need attention" }) : existing && !dirty ? t`Nothing changed yet.` : null;
  const decisionProblems = server?.decisions;
  const types = (sheetTypes.data ?? []).filter((s) => s.archived_at === null);
  const sourceName = source.display_name;
  // The server's own reason, when it names one field only: with several fields it would be one reason for all of them.
  const reasonOfServer = error instanceof ApiError && errorFields(error).length === 1 && error.detail ? error.detail : null;
  const generic = error && !conflict && server && (server.elsewhere || (server.conditions.size === 0 && server.decisions.size === 0 && server.name === null));

  return (
    <div className="flex flex-col gap-5">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Print rules`, to: "/settings/rules" }, { label: source.display_name, to: "/settings/rules" }, { label: existing ? (existing.name ?? t`Edit rule`) : t`New rule` }]} />
      <div className="flex flex-col gap-6 rounded-r3 border border-line bg-surface p-4">
        <header className="flex flex-col gap-1">
          <h2 className="text-title font-bold">{title}</h2>
          <span className="text-small text-ink-2">{source.display_name}</span>
        </header>
        <TextInput
          label={t`Name (optional)`}
          value={draft.name}
          onChange={(name) => edit((d) => ({ ...d, name }))}
          maxLength={80}
          description={t`Empty: the rule is shown as a sentence.`}
        />

        <section aria-labelledby="rule-when" className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <h3 id="rule-when" className="text-section font-bold">
              {t`When`}
            </h3>
            <p className="text-small text-ink-2">{t`All conditions must be true. For “or”, make two rules. No conditions: the rule fits every label.`}</p>
          </div>
          {draft.conditions.length > 0 ? (
            <ul className="flex flex-col gap-3">
              {draft.conditions.map((c, i) => (
                <li key={c.id}>
                  <ConditionRow
                    index={i}
                    condition={c}
                    source={source}
                    error={found.conditions.get(c.id) ?? null}
                    serverError={server?.conditions.has(c.id) ? (reasonOfServer ? t`The server did not accept this condition: ${reasonOfServer}` : t`The server did not accept this condition. Check it and try again.`) : null}
                    onChange={(next) => setCondition(c.id, next)}
                    onRemove={() => edit((d) => ({ ...d, conditions: d.conditions.filter((x) => x.id !== c.id) }))}
                  />
                </li>
              ))}
            </ul>
          ) : null}
          <div>
            <Button isDisabled={draft.conditions.length >= MAX_CONDITIONS} onPress={() => edit((d) => ({ ...d, conditions: [...d.conditions, newCondition(source)] }))} className={SECONDARY_BUTTON}>
              {t`Add condition`}
            </Button>
          </div>
        </section>

        <Segmented
          label={t`Outcome`}
          value={draft.kind}
          onChange={(kind) => edit((d) => ({ ...d, kind: kind as RuleDraft["kind"] }))}
          options={[
            { id: "print", label: t`Print` },
            { id: "skip", label: t`Do not print` },
          ]}
        />

        {draft.kind === "print" ? (
          <section aria-labelledby="rule-then" className="flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <h3 id="rule-then" className="text-section font-bold">
                {t`Then`}
              </h3>
              <p className="text-small text-ink-2">
                {source.copies_from_source
                  ? t`One decision per label to make: two decisions make two labels. Up to 4. Copies are not part of a ${sourceName} decision.`
                  : t`One decision per label to make: two decisions make two labels. Up to 4.`}
              </p>
            </div>
            <ul className="flex flex-col gap-3">
              {draft.decisions.map((d, i) => (
                <li key={d.id}>
                  <DecisionCard
                    index={i}
                    decision={d}
                    source={source}
                    printers={printers}
                    sheetTypes={types}
                    missingSheetType={found.sheetTypes.has(d.id)}
                    serverFields={decisionProblems?.get(d.id)}
                    canRemove={draft.decisions.length > 1}
                    migrated={migratedLayouts.get(d.id) === JSON.stringify(d.keptLayout ?? null)}
                    onChange={(next) => setDecision(d.id, next)}
                    onRemove={() => edit((x) => ({ ...x, decisions: x.decisions.filter((y) => y.id !== d.id) }))}
                  />
                </li>
              ))}
            </ul>
            <div>
              <Button isDisabled={draft.decisions.length >= MAX_DECISIONS} onPress={() => edit((d) => ({ ...d, decisions: [...d.decisions, newDecision()] }))} className={SECONDARY_BUTTON}>
                {t`Add decision`}
              </Button>
            </div>
          </section>
        ) : null}

        <div role="status" aria-label={t`This rule says`} aria-live="polite" className="rounded-r2 bg-sunken p-3">
          <span className="block text-small text-ink-2" aria-hidden="true">
            {t`This rule says`}
          </span>
          <Sentence text={sentence} className="break-words" />
        </div>

        {conflict ? <ReloadNotice onReload={reload} /> : null}
        {generic ? (
          <p role="alert" className="text-small font-bold text-bad">
            {errorCode === "too_many_rules" ? t`An integration holds at most 100 rules.` : t`The rule could not be saved.`}
          </p>
        ) : null}
        {gone ? (
          <p role="alert" className="text-small font-bold text-bad">
            {t`This rule was deleted elsewhere, so your changes cannot be saved. Go back to the rules.`}
          </p>
        ) : null}
        {existing && !gone ? (
          <div>
            <Button onPress={() => setConfirmDelete(true)} className={DANGER_BUTTON}>
              {t`Delete rule`}
            </Button>
          </div>
        ) : null}
      </div>

      <div className={ACTION_BAR}>
        <Button isDisabled={!canSave} aria-describedby={reason ? "rule-save-reason" : undefined} onPress={() => void save(false)} className={PRIMARY_BUTTON}>
          {t`Save rule`}
        </Button>
        <Link to="/settings/rules" className={SECONDARY_BUTTON}>
          {t`Cancel`}
        </Link>
        <Link to="/settings/rules/test" className={SECONDARY_BUTTON}>
          {t`Test this rule`}
        </Link>
        {reason ? (
          <span id="rule-save-reason" className="text-small font-bold text-ink-2">
            {reason}
          </span>
        ) : null}
      </div>
      {guard}
      <ModalDialog title={t`Delete this rule?`} alert isOpen={confirmDelete} onClose={() => setConfirmDelete(false)}>
        <p>{t`The rule stops deciding. Labels it caught fall through to the next rule that fits, or to the default.`}</p>
        <div className="flex flex-wrap gap-3">
          <Button onPress={() => setConfirmDelete(false)} className={SECONDARY_BUTTON}>
            {t`Keep it`}
          </Button>
          <Button
            onPress={() => {
              setConfirmDelete(false);
              if (existing) remove.mutate({ integration: source.integration, id: existing.id, version: baseVersion }, { onSuccess: () => ((leaving.current = false), setDone(true)) });
            }}
            className={DANGER_BUTTON}
          >
            {t`Delete rule`}
          </Button>
        </div>
      </ModalDialog>
    </div>
  );
}

/** `/settings/rules/$integration/$rule`: `new` creates a rule, an id edits it; an integration or rule that is not there is not found. */
export function RuleEditor() {
  const { integration, rule } = route.useParams();
  const rules = usePrintRules();
  const [remembered, setRemembered] = useState<RuleRead | null>(null);
  const { t } = useLingui();
  if (rules.isPending) return <p role="status">{t`Loading…`}</p>;
  if (rules.isError || !rules.data) return <p role="alert">{t`The rules could not be loaded.`}</p>;
  const source = rules.data.integrations.find((i) => i.integration === integration);
  if (!source) return <NotFoundPage />;
  const found = rule === "new" ? null : (source.rules.find((r) => r.id === rule) ?? null);
  // After a delete the rule is gone from the list while the form still shows it, until the form has left the page.
  if (found && found !== remembered) setRemembered(found);
  const existing = found ?? (rule === "new" ? null : remembered);
  if (rule !== "new" && !existing) return <NotFoundPage />;
  return <EditorForm key={`${integration}/${rule}`} source={source} existing={existing} />;
}
