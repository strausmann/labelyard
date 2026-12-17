// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Button, Label, Radio, RadioGroup, Text, TextArea, TextField } from "react-aria-components";
import { useContentTypeLabel } from "../../lookup/apps";
import type { ContentType } from "../../lookup/cart";
import { keptChoiceOf, KeptVariantNotes, useArrangementText, useDrawnAs, useDrawnSize, type KeptStyleLayout } from "../../lookup/keptStyle";
import { StatusBadge } from "../../../shell/StatusBadge";
import { tapeMmOfStatus } from "../../layout/ql";
import { LabelPreview } from "../../lookup/LabelPreview";
import { usePrinterStatus } from "../../printers/api";
import { useAdminPrinters } from "../api";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON } from "../../ui";
import { FIELD } from "../../../shell/SignIn";
import { HINT, LABEL, SelectField, TextInput } from "../controls";
import { isIntegrationApp } from "../integrations/apps";
import { ACTION_BAR } from "../integrations/styles";
import {
  fetchWebhookCall,
  refusalText,
  usePrintRules,
  useRuleTest,
  useLabelDataPreview,
  useWebhookCalls,
  type Decision,
  type IntegrationRules,
  type PropertyRead,
  type RuleRead,
  type TesterDecision,
  type TesterLabel,
  type TesterResult,
  type TesterRule,
  type TesterWarning,
  type WebhookCallSummary,
} from "./api";
import { Breadcrumb, Sentence } from "./parts";
import { ICON_STEP, Segmented } from "./RuleEditor";
import { formOfSample, KEPT_TEXT_FIELDS, payloadOfForm, type KeptForm } from "./keptSample";
import { MAX_COPIES } from "./ruleDraft";
import { conditionText, copiesFromOf, decisionText, plainText, ruleSummary, type Words } from "./ruleSummary";
import { useChoiceName, useOutcomeName, usePropertyName, useRuleWords } from "./useRuleWords";

type Mode = "sample" | "paste" | "log";

/** What the pasted text may hold at most before the hub's own limit (64 KiB) is even asked: the server still has the last word. */
const MAX_PASTE = 60_000;
const RECORDED_CALLS = 20;

const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const sampleValue = (property: PropertyRead, value: string): unknown => {
  if (property.type === "bool") return value === "yes";
  if (property.type === "number") return Number.isFinite(Number(value)) ? Number(value) : value;
  return value;
};

/** The sample form sends only the fields that were filled in. */
function samplePropertiesOf(properties: readonly PropertyRead[], values: Record<string, string>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const property of properties) {
    const value = values[property.name] ?? "";
    if (value.trim() !== "") out[property.name] = sampleValue(property, value.trim());
  }
  return out;
}

function SampleField({ integration, property, value, onChange, placeholder }: { integration: string; property: PropertyRead; value: string; onChange: (value: string) => void; placeholder?: string }) {
  const { t } = useLingui();
  const propertyName = usePropertyName();
  const choice = useChoiceName();
  const label = propertyName(property.name, property.label, false, integration);
  if (property.type === "enum" || property.type === "bool") {
    const options =
      property.type === "bool"
        ? [{ id: "", label: t`Not set` }, { id: "yes", label: t`Yes` }, { id: "no", label: t`No` }]
        : [{ id: "", label: t`Not set` }, ...property.choices.map((c) => ({ id: c, label: choice(c, true) }))];
    return <SelectField label={label} value={value} options={options} onChange={onChange} />;
  }
  return <TextInput label={label} value={value} onChange={onChange} placeholder={placeholder} inputMode={property.type === "number" ? "decimal" : undefined} maxLength={property.type === "number" ? 40 : 200} />;
}

function SampleFields({ source, values, onChange }: { source: IntegrationRules; values: Record<string, string>; onChange: (name: string, value: string) => void }) {
  const { t } = useLingui();
  return (
    <div role="group" aria-label={t`Sample values`} className="grid gap-4 md:grid-cols-2">
      {source.properties.map((property) => (
        <SampleField key={property.name} integration={source.integration} property={property} value={values[property.name] ?? ""} onChange={(v) => onChange(property.name, v)} />
      ))}
    </div>
  );
}

/**
 * The Kept sample: one of the invented deliveries as a form. Every field can be changed; the tester sends the delivery
 * the form describes, so the label can be drawn from it. The copies are the number Kept sends, not a rule's.
 */
function KeptSampleFields({ source, active, onPick, form, onChange }: { source: IntegrationRules; active: string; onPick: (key: string) => void; form: KeptForm; onChange: (next: KeptForm) => void }) {
  const { t } = useLingui();
  const choice = useChoiceName();
  const places: Record<string, string> = { place_kind: t`Places only`, params: t`name=value; name=value` };
  const name = source.display_name;
  return (
    <>
      <Segmented label={t`Start from a ${name} sample`} value={active} onChange={onPick} options={(source.samples ?? []).map((s) => ({ id: s.key, label: choice(s.key, true) }))} />
      <p className={HINT}>{t`Invented data, one per kind. Change any value below.`}</p>
      <div role="group" aria-label={t`Sample values`} className="grid gap-4 md:grid-cols-2">
        {source.properties
          .filter((p) => (KEPT_TEXT_FIELDS as readonly string[]).includes(p.name))
          .map((property) => (
            <SampleField key={property.name} integration={source.integration} property={property} value={form.values[property.name] ?? ""} placeholder={places[property.name]} onChange={(v) => onChange({ ...form, values: { ...form.values, [property.name]: v } })} />
          ))}
        <div role="group" aria-label={t`Copies as sent by ${name}`} className="flex flex-col gap-1.5">
          <span className={LABEL} aria-hidden="true">
            {t`Copies as sent by ${name}`}
          </span>
          <div className="flex items-center gap-2">
            <Button aria-label={t`Fewer copies`} isDisabled={form.copies <= 1} onPress={() => onChange({ ...form, copies: form.copies - 1 })} className={ICON_STEP}>
              −
            </Button>
            <span className="min-w-8 text-center font-bold tabular-nums">{`${form.copies}×`}</span>
            <Button aria-label={t`More copies`} isDisabled={form.copies >= MAX_COPIES} onPress={() => onChange({ ...form, copies: form.copies + 1 })} className={ICON_STEP}>
              +
            </Button>
          </div>
          <p className={HINT}>{t`1 to 10. ${name}'s number wins; a rule cannot change it.`}</p>
        </div>
        <TextInput label={t`Name on the label`} value={form.name} onChange={(name) => onChange({ ...form, name })} maxLength={200} description={t`Only for the preview. Rules cannot test the name.`} />
      </div>
    </>
  );
}

const CALL_ROW =
  "press flex min-h-11 cursor-default items-start gap-3 rounded-r2 border border-line px-3 py-2 text-ink transition-colors duration-150 data-[selected]:border-accent data-[selected]:bg-accent-soft data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

function CallRow({ call }: { call: WebhookCallSummary }) {
  const outcome = useOutcomeName();
  return (
    <Radio value={call.id} className={CALL_ROW}>
      <span aria-hidden="true" className="mt-1 size-4 shrink-0 rounded-full border-2 border-line-strong group-data-[selected]:border-accent" />
      <span className="flex min-w-0 flex-col">
        <b className="break-words">{new Date(call.received_at).toLocaleString()}</b>
        <span className="break-words text-small text-ink-2">
          {call.route} · {outcome(call.outcome)}
        </span>
      </span>
    </Radio>
  );
}

function CallPicker({ integration, selected, onSelect, grouped }: { integration: string; selected: string; onSelect: (id: string) => void; grouped: boolean }) {
  const { t } = useLingui();
  const calls = useWebhookCalls(integration, RECORDED_CALLS);
  // A rejected call kept no readable payload: there is nothing to try.
  const usable: WebhookCallSummary[] = (calls.data ?? []).filter((c) => c.outcome !== "rejected");
  if (calls.isPending) return <p role="status">{t`Loading…`}</p>;
  if (calls.isError) return <p role="alert" className="text-small font-bold text-bad">{t`The recorded calls could not be loaded.`}</p>;
  // A source with test deliveries (Kept) lists them first: pressing Test webhook there is the quickest way to try a rule.
  const tests = grouped ? usable.filter((c) => c.outcome === "test") : [];
  const others = grouped ? usable.filter((c) => c.outcome !== "test") : usable;
  return (
    <div className="flex flex-col gap-3">
      {usable.length === 0 ? (
        <p className={HINT}>{t`No recorded calls yet. Send a label from the app, or use sample values.`}</p>
      ) : (
        <RadioGroup aria-label={t`Recorded calls`} value={selected} onChange={onSelect} className="flex flex-col gap-3">
          {grouped && tests.length > 0 ? (
            <div className="flex flex-col gap-2">
              <h4 className="text-small font-bold text-ink-2">{t`Test webhooks`}</h4>
              {tests.map((call) => (
                <CallRow key={call.id} call={call} />
              ))}
            </div>
          ) : null}
          <div className="flex flex-col gap-2">
            {grouped && others.length > 0 ? <h4 className="text-small font-bold text-ink-2">{t`Deliveries`}</h4> : null}
            {others.map((call) => (
              <CallRow key={call.id} call={call} />
            ))}
          </div>
        </RadioGroup>
      )}
      <p className={HINT}>{t`Recorded calls come from the webhook log. A rejected call has no readable payload and is not listed.`}</p>
      {grouped ? <p className={HINT}>{t`The log keeps no parameters of a call, so a rule on Parameters cannot be tested from it. Use sample values or paste the body.`}</p> : null}
    </div>
  );
}

/** How a rule's conditions read at the start of a sentence: "Label type is stock entry and name contains milk". */
function conditionsText(source: IntegrationRules, rule: RuleRead, words: Words): string {
  return upper(plainText(rule.conditions.map((c) => conditionText(source, c, words)).join(words.and)));
}

function useReason(source: IntegrationRules, words: Words) {
  const { t } = useLingui();
  const choice = useChoiceName();
  return (rule: RuleRead | undefined, tested: TesterRule, properties: Record<string, unknown>): string => {
    if (!rule) return "";
    if (!tested.enabled) return t`Switched off.`;
    if (rule.conditions.length === 0) return t`No conditions: fits every label.`;
    const all = conditionsText(source, rule, words);
    if (tested.first_failing === null) return t`${all}: yes.`;
    const condition = rule.conditions[tested.first_failing.index];
    if (!condition) return "";
    const head = upper(plainText(conditionText(source, condition, words)));
    const raw = properties[condition.property];
    const property = source.properties.find((p) => p.name === condition.property);
    const empty = raw === undefined || raw === null || raw === "";
    const actual = empty ? t`not set` : typeof raw === "boolean" ? (raw ? words.yes : words.no) : property?.type === "enum" ? choice(String(raw)) : String(raw);
    if (condition.op === "is_set") return t`${head}: it is not set.`;
    if (condition.op === "is_not_set") return t`${head}: it is set.`;
    if (!empty && (condition.op === "contains" || condition.op === "starts_with")) return t`${head}: “${actual}” does not.`;
    return t`${head}: it is ${actual}.`;
  };
}

function RuleRow({
  index,
  tested,
  rule,
  source,
  words,
  winner,
  reason,
}: {
  index: number;
  tested: TesterRule;
  rule: RuleRead | undefined;
  source: IntegrationRules;
  words: Words;
  winner: boolean;
  reason: string;
}) {
  const { t } = useLingui();
  const sentence = rule ? ruleSummary(rule, source, null, words) : "";
  const named = tested.name !== null && tested.name !== "";
  const tone = winner ? "border-ok bg-surface" : tested.matched ? "border-line bg-surface" : "border-line bg-sunken";
  return (
    <li className={`grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2 rounded-r2 border px-3 py-3 md:grid-cols-[auto_minmax(0,1fr)_auto] ${tone}`}>
      <span aria-hidden="true" className="flex size-7 items-center justify-center rounded-full bg-sunken text-small font-bold text-ink-2">
        {index + 1}
      </span>
      <div className="flex min-w-0 flex-col gap-1">
        {named ? (
          <>
            <b className="break-words">{tested.name}</b>
            <Sentence text={sentence} className="break-words text-small text-ink-2" />
          </>
        ) : (
          <Sentence text={sentence} className="break-words font-bold" />
        )}
        <span className={`break-words text-small ${tested.matched ? "text-ink" : "text-ink-2"}`}>{reason}</span>
      </div>
      <div className="col-span-2 flex flex-wrap items-start gap-x-4 gap-y-1 md:col-span-1 md:flex-col">
        {winner ? <StatusBadge state="ok" label={t`Wins`} /> : tested.matched ? <StatusBadge state="idle" label={t`Fits, but a rule above wins`} /> : <StatusBadge state="idle" label={tested.enabled ? t`Does not fit` : t`Switched off`} />}
        {tested.unreachable ? <StatusBadge state="warn" label={t`Never reached`} /> : null}
      </div>
    </li>
  );
}

function DecisionSentence({ decision, words, copiesFrom }: { decision: TesterDecision; words: Words; copiesFrom?: string }) {
  const { t } = useLingui();
  const asDecision: Decision = { target: decision.target, printer: decision.printer, sheet_type: decision.sheet_type, layout: decision.layout, cut: decision.cut, copies: decision.copies };
  const printers = decision.printer ? [{ slug: decision.printer, name: decision.printer_name ?? decision.printer, enabled: true }] : null;
  // A source whose sender chooses the copies (Kept) says so; the others name the number, "1 copy" included.
  const text = `${decisionText(asDecision, printers, words, copiesFrom)}${copiesFrom !== undefined || decision.copies > 1 ? "" : `, ${t`1 copy`}`}.`;
  const hint =
    decision.target === "inbox"
      ? t`Nothing prints until a person chooses it.`
      : decision.sheet_type
        ? t`The label takes the next free cell of the fullest started sheet of that type, else a new sheet.`
        : "";
  return (
    <div className="rounded-r2 bg-sunken p-3">
      <Sentence text={text} />
      {hint ? <> {hint}</> : null}
    </div>
  );
}

function useWarningText(result: TesterResult, rules: RuleRead[] | undefined) {
  const { t } = useLingui();
  return (warning: TesterWarning): string => {
    const decision = warning.decision_index === null || warning.decision_index === undefined ? undefined : result.decisions[warning.decision_index];
    const printer = decision?.printer_name ?? decision?.printer ?? "";
    const number = (warning.decision_index ?? 0) + 1;
    const missing = decision?.printer ?? "";
    switch (warning.code) {
      case "printer_disabled":
        return t`${printer} is switched off in Printers. A print now there would be refused.`;
      case "printer_missing":
        return t`The printer ${missing} does not exist any more.`;
      case "sheet_type_unavailable":
        return t`The sheet type of decision ${number} is archived or missing. A print now there would be refused.`;
      case "layout_unknown":
        return t`The layout of decision ${number} is not one this integration offers.`;
      case "rule_unevaluable": {
        const place = (rules?.findIndex((r) => r.id === warning.rule_id) ?? -1) + 1;
        return place > 0 ? t`Rule ${place} has a condition its property no longer supports, so it is skipped.` : t`A rule has a condition its property no longer supports, so it is skipped.`;
      }
      case "rule_unreachable": {
        const place = (rules?.findIndex((r) => r.id === warning.rule_id) ?? -1) + 1;
        return place > 0 ? t`Rule ${place} is never reached.` : t`A rule is never reached.`;
      }
    }
  };
}

const TEXT_LAYOUT: Record<string, string> = { qr_one_line: "text_one_line", qr_two_lines: "text_two_lines", qr_three_lines: "text_two_lines" };

/** What a sheet decision (an inbox line or a page printer) is drawn on: the roll the QL labels are drawn for by default. */
const REFERENCE_TAPE_MM = 62;

/**
 * The label the first decision would print, drawn by the hub's own preview. A tape decision is drawn for the tape the
 * printer reports (or, when it cannot say, a stated guess); a decision that prints on sheets or waits in the inbox is
 * drawn on a 62 mm reference roll, with no printer asked. Without a web address the QR code cannot be printed: a text
 * layout of the same lines is drawn and the captions say what is and is not shown.
 */
function LabelBlock({ result, source }: { result: TesterResult; source: IntegrationRules }) {
  const { t } = useLingui();
  const contentType = useContentTypeLabel();
  const printers = useAdminPrinters();
  const blocked = result.label_blocked === "web_address_required";
  const label: TesterLabel | null = result.label ?? null;
  // The decision the label is drawn for: the first print now (the hub fits `label_content_type` to it), else the first.
  const drawnIndex = Math.max(0, result.decisions.findIndex((d) => d.target === "print_now"));
  const decision = result.decisions[drawnIndex];
  const tapeList = (printers.data ?? []).filter((p) => p.backend !== "ipp");
  // A tape decision names a tape printer, or none (the first enabled tape printer prints it).
  const named = decision?.target === "print_now" && decision.printer !== null ? (printers.data ?? []).find((p) => p.slug === decision.printer) : undefined;
  const onTape = decision?.target === "print_now" && (decision.printer === null || named?.backend !== "ipp");
  const printer = !onTape ? null : (named ?? tapeList.find((p) => p.enabled) ?? null);
  const status = usePrinterStatus(printer?.id ?? "", printer !== null, { retry: false });
  const settled = printers.isPending ? false : !onTape || printer === null || !status.isPending;
  const known = onTape && status.data !== undefined;
  const guess = printer?.backend === "brother_ql" ? REFERENCE_TAPE_MM : printer ? 12 : REFERENCE_TAPE_MM;
  const tapeMm = !onTape ? REFERENCE_TAPE_MM : known ? tapeMmOfStatus(status.data) : guess;
  const ct = result.label_content_type ?? null;
  const drawn = ct !== null && blocked ? (TEXT_LAYOUT[ct] ?? null) : ct;
  // A Kept decision names a style and a direction: the hub draws that, and says which variant it drew. Without the code
  // the text layout is drawn instead, which is no variant of a style, so the layout is not sent.
  const choice = keptChoiceOf(decision?.layout);
  const keptLayout = !blocked && choice ? (decision?.layout as unknown as KeptStyleLayout) : undefined;
  const picture = useLabelDataPreview(label === null ? null : blocked ? { ...label, qr_payload: null } : label, drawn, tapeMm, settled, keptLayout);
  const drawnAs = useDrawnAs(picture.variant, choice?.style ?? "kept", choice?.direction ?? "auto");
  const arrangement = useArrangementText(picture.variant);
  const size = useDrawnSize(picture.variant);
  if (label === null || ct === null) return null;
  const name = source.display_name;
  const layout = drawn === null ? "" : contentType(drawn as ContentType);
  // A source of styles names no generic layout: the line under the picture says which variant was drawn instead.
  const styled = source.layout_kind === "kept_style" && !blocked;
  const number = drawnIndex + 1;
  return (
    <div className="flex flex-col gap-2">
      <h4 className="font-bold">{result.decisions.length > 1 ? t`The label of decision ${number}` : t`The label this decision would print`}</h4>
      {blocked ? (
        <div role="note" aria-label={t`A web address is needed`} className="flex flex-col items-start gap-2 rounded-r2 border border-warn bg-sunken p-3">
          <p>{t`${name} has no web address yet, so the QR code of this label cannot be printed: a print now on a tape printer would be refused. The picture shows the label without the code.`}</p>
          {isIntegrationApp(source.integration) ? (
            <Link to="/settings/integrations/$app/$tab" params={{ app: source.integration, tab: "connection" }} className={SECONDARY_BUTTON}>
              {t`Set the web address`}
            </Link>
          ) : null}
        </div>
      ) : null}
      {drawn === null ? null : <LabelPreview preview={picture} />}
      {drawn === null ? null : (
        <p className="text-small text-ink-2">
          {styled
            ? !onTape
              ? t`Shown on a ${tapeMm} mm roll as a reference; the sheet or the tape decides the real size.`
              : known
                ? t`Drawn for the ${tapeMm} mm tape the printer reports.`
                : t`The printer did not report its tape, so ${tapeMm} mm is assumed.`
            : !onTape
              ? t`Shown on a ${tapeMm} mm roll as a reference; the sheet or the tape decides the real size. Layout: ${layout}.`
              : known
                ? t`Drawn for the ${tapeMm} mm tape the printer reports. Layout: ${layout}.`
                : t`The printer did not report its tape, so ${tapeMm} mm is assumed. Layout: ${layout}.`}
        </p>
      )}
      {drawn !== null && picture.variant ? (
        <p className="text-small text-ink-2">
          {t`Drawn as`} <strong className="text-ink">{drawnAs}</strong>
          {arrangement ? <> · {arrangement}</> : null}
          {size ? <> · {size}</> : null}
        </p>
      ) : null}
      {drawn !== null ? <KeptVariantNotes variant={picture.variant} /> : null}
      {drawn !== null && blocked ? <p className="text-small text-ink-2">{t`Not what a delivery prints: it would be refused until a web address is set. A text layout has no QR code and no third line.`}</p> : null}
    </div>
  );
}

function ResultPanel({ result, source, fromTestWebhook }: { result: TesterResult; source: IntegrationRules; fromTestWebhook: boolean }) {
  const { t } = useLingui();
  const words = useRuleWords();
  const choice = useChoiceName();
  const propertyName = usePropertyName();
  const reason = useReason(source, words);
  const warningText = useWarningText(result, source.rules);
  const rules = [...result.rules].sort((a, b) => a.position - b.position);
  const name = source.display_name;
  const otherwise = t`Otherwise → the ${name} default`;
  // A source with samples (Kept) lists every property: one the hub could not read is shown as a dash, not left out.
  const copiesFrom = copiesFromOf(source);
  const read = copiesFrom !== undefined ? source.properties : source.properties.filter((p) => p.name in result.properties);
  return (
    <section aria-labelledby="tester-result-heading" className={`${PANEL} flex flex-col gap-5`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="tester-result-heading" className="text-section font-bold">
          {t`Result`}
        </h3>
        <StatusBadge state="idle" label={t`Nothing was printed or stored`} />
      </div>
      <div className="flex flex-col gap-2">
        <h4 className="font-bold">{copiesFrom !== undefined ? t`What the hub read from the delivery` : t`What the hub read from the call`}</h4>
        {read.length === 0 ? (
          <p className={HINT}>{t`Nothing could be read from this call.`}</p>
        ) : (
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-r2 bg-sunken p-3">
            {read.map((property) => {
              const raw = result.properties[property.name];
              const shown = raw === undefined || raw === null || raw === "" ? (copiesFrom !== undefined ? "—" : "") : typeof raw === "boolean" ? (raw ? words.yes : words.no) : property.type === "enum" ? choice(String(raw)) : String(raw);
              return (
                <div key={property.name} className="contents">
                  <dt className="text-ink-2" title={property.name}>
                    {propertyName(property.name, property.label, false, source.integration)}
                  </dt>
                  <dd className="break-words font-bold">{shown}</dd>
                </div>
              );
            })}
          </dl>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <h4 id="tester-rules-heading" className="font-bold">
          {t`Rules, in order`}
        </h4>
        <ul aria-labelledby="tester-rules-heading" className="flex flex-col gap-2">
          {rules.map((tested, index) => (
            <RuleRow
              key={tested.id}
              index={index}
              tested={tested}
              rule={source.rules.find((r) => r.id === tested.id)}
              source={source}
              words={words}
              winner={result.winner.kind === "rule" && result.winner.rule_id === tested.id}
              reason={reason(source.rules.find((r) => r.id === tested.id), tested, result.properties)}
            />
          ))}
          <li className={`grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 rounded-r2 border border-dashed px-3 py-3 md:grid-cols-[auto_minmax(0,1fr)_auto] ${result.winner.kind === "default" ? "border-ok" : "border-line bg-sunken"}`}>
            <span aria-hidden="true" className="size-7" />
            <div className="flex min-w-0 flex-col gap-1">
              <b>{otherwise}</b>
              {result.winner.kind === "default" ? null : <span className="text-small text-ink-2">{t`Not used: a rule fits.`}</span>}
            </div>
            {result.winner.kind === "default" ? <StatusBadge state="ok" label={t`Wins`} /> : null}
          </li>
        </ul>
      </div>
      <div className="flex flex-col gap-2">
        <h4 className="font-bold">{t`What would happen`}</h4>
        {result.outcome === "skip" ? (
          <div className="rounded-r2 bg-sunken p-3">
            <b>{t`Do not print.`}</b> {t`The label is not stored and not printed; the hub answers “skipped”. The call is still listed in the webhook log.`}
          </div>
        ) : (
          result.decisions.map((decision, index) => <DecisionSentence key={index} decision={decision} words={words} copiesFrom={copiesFrom} />)
        )}
      </div>
      {result.outcome === "skip" ? null : <LabelBlock result={result} source={source} />}
      {fromTestWebhook ? (
        <div role="note" className="rounded-r2 border border-line bg-sunken p-3">
          {t`This is ${name}'s sample from Test webhook. Testing it here prints nothing, and nothing was printed when ${name} sent it.`}
        </div>
      ) : null}
      {result.warnings.length > 0 ? (
        <div className="flex flex-col gap-2">
          <h4 className="font-bold">{t`Warnings`}</h4>
          {result.warnings.map((warning, index) => (
            <div key={index} role="note" className="flex items-start gap-3 rounded-r2 border border-warn bg-sunken p-3">
              <StatusBadge state="warn" label={warningText(warning)} />
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}

function TesterForm({ sources }: { sources: IntegrationRules[] }) {
  const { t } = useLingui();
  const [integration, setIntegration] = useState(sources[0]!.integration);
  const [mode, setMode] = useState<Mode>("sample");
  const [values, setValues] = useState<Record<string, string>>({});
  // A source with samples (Kept): the sample picked, and the form once the person has changed a value (until then it is the sample's own).
  const [sampleKey, setSampleKey] = useState("");
  const [edited, setEdited] = useState<KeptForm | null>(null);
  const [text, setText] = useState("");
  const [call, setCall] = useState("");
  const [logProblem, setLogProblem] = useState<string | null>(null);
  const [pasteProblem, setPasteProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Whether the call that was last tested is a test delivery (Kept's Test webhook): the result says what that means.
  const [ranTestWebhook, setRanTestWebhook] = useState(false);
  const test = useRuleTest();
  const source = sources.find((s) => s.integration === integration) ?? sources[0]!;
  const samples = source.samples ?? [];
  const sample = samples.find((s) => s.key === sampleKey) ?? samples[0];
  const keptForm: KeptForm | null = sample ? (edited ?? formOfSample(sample.payload)) : null;

  const pickIntegration = (next: string) => {
    setIntegration(next);
    setSampleKey("");
    setEdited(null);
    setCall("");
  };

  const run = async () => {
    setLogProblem(null);
    setPasteProblem(null);
    setRanTestWebhook(false);
    if (mode === "sample") {
      // A source with samples draws its label from a body, so the sample form is sent as the delivery it describes.
      if (sample && keptForm) return test.mutate({ integration, payload: payloadOfForm(sample.payload, keptForm) });
      return test.mutate({ integration, properties: samplePropertiesOf(source.properties, values) });
    }
    if (mode === "paste") {
      let payload: unknown;
      try {
        payload = JSON.parse(text);
      } catch {
        // Not JSON: nothing is sent; the field says so.
        return setPasteProblem(t`This is not valid JSON. Check the text you pasted.`);
      }
      return test.mutate({ integration, payload });
    }
    if (call === "") return setLogProblem(t`Choose a recorded call first.`);
    setBusy(true);
    try {
      const detail = await fetchWebhookCall(call);
      if (detail.payload === null || detail.payload === undefined) return setLogProblem(t`This call has no readable payload.`);
      // The stored payload is already the projection the log kept: it goes to the tester as the body it is.
      setRanTestWebhook(detail.outcome === "test");
      test.mutate({ integration, payload: detail.payload });
    } catch (error) {
      setLogProblem(refusalText(error) ?? t`The recorded call could not be loaded.`);
    } finally {
      setBusy(false);
    }
  };

  const refusal = pasteProblem ?? (test.isError ? (refusalText(test.error) ?? t`The hub could not be reached.`) : null);
  const pending = test.isPending || busy;
  const name = source.display_name;
  return (
    <>
      <section aria-label={t`Input`} className={`${PANEL} flex flex-col gap-4`}>
        <SelectField label={t`Integration`} value={integration} options={sources.map((s) => ({ id: s.integration, label: s.display_name }))} onChange={pickIntegration} />
        <Segmented
          label={t`Input`}
          value={mode}
          onChange={(m) => (setMode(m as Mode), setPasteProblem(null))}
          options={[
            { id: "sample", label: t`Sample values` },
            { id: "paste", label: t`Paste payload` },
            { id: "log", label: t`From call log` },
          ]}
        />
        {mode === "sample" && sample && keptForm ? (
          <KeptSampleFields
            source={source}
            active={sample.key}
            onPick={(key) => (setSampleKey(key), setEdited(null))}
            form={keptForm}
            onChange={setEdited}
          />
        ) : null}
        {mode === "sample" && !sample ? <SampleFields source={source} values={values} onChange={(field, value) => setValues((old) => ({ ...old, [field]: value }))} /> : null}
        {mode === "paste" ? (
          <TextField value={text} onChange={(v) => (setText(v), setPasteProblem(null))} validationBehavior="aria" isInvalid={refusal !== null} maxLength={MAX_PASTE} className="flex min-w-0 flex-col gap-1.5">
            <Label className={LABEL}>{t`Payload`}</Label>
            <TextArea rows={7} spellCheck={false} autoCapitalize="none" autoCorrect="off" className={`${FIELD} h-auto py-2 font-mono data-[invalid]:border-bad`} />
            <Text slot="description" className={HINT}>
              {samples.length > 0 ? t`The body ${name} sends, as JSON. Fields Labelyard does not read are ignored and not stored.` : t`The body the app sends, as JSON. Secrets in it are not stored.`}
            </Text>
            {refusal !== null ? (
              <Text slot="errorMessage" className="text-small font-bold text-bad">
                {refusal}
              </Text>
            ) : null}
          </TextField>
        ) : null}
        {mode === "log" ? <CallPicker integration={integration} selected={call} onSelect={setCall} grouped={samples.length > 0} /> : null}
        {logProblem !== null ? <p role="alert" className="text-small font-bold text-bad">{logProblem}</p> : null}
        {refusal !== null && mode !== "paste" ? <p role="alert" className="text-small font-bold text-bad">{refusal}</p> : null}
        <div className={ACTION_BAR}>
          <Button isDisabled={pending} onPress={() => void run()} className={PRIMARY_BUTTON}>
            {t`Run test`}
          </Button>
          <span className="text-small text-ink-2">{t`Prints nothing and parks nothing.`}</span>
        </div>
      </section>
      {test.data && !test.isPending ? <ResultPanel result={test.data} source={sources.find((s) => s.integration === test.data.integration) ?? source} fromTestWebhook={ranTestWebhook} /> : null}
    </>
  );
}

/** `/settings/rules/test`: try a label against the rules (sample values, a pasted body or a recorded call) without printing, parking or storing it. */
export function RuleTesterRoute() {
  const { t } = useLingui();
  const rules = usePrintRules();
  return (
    <div className="flex flex-col gap-6">
      <Breadcrumb items={[{ label: t`Settings`, to: "/settings" }, { label: t`Print rules`, to: "/settings/rules" }, { label: t`Test rules` }]} />
      <header className="flex max-w-prose flex-col gap-1">
        <h2 className="text-title font-bold">{t`Test rules`}</h2>
        <p className="text-ink-2">{t`Try a label against the rules without printing, storing or sending anything. The hub reads it the same way it reads a real call.`}</p>
      </header>
      {rules.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {rules.isError ? <p role="alert">{t`The rules could not be loaded.`}</p> : null}
      {rules.data && rules.data.integrations.length > 0 ? <TesterForm sources={rules.data.integrations} /> : null}
    </div>
  );
}
