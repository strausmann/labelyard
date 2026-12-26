// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useImperativeHandle, useRef, useState, type RefObject } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import type { Connection, SeriesRow } from "../../asn/api";
import { useAsnErrorText } from "../../asn/errors";
import { Callout, LINK_LINE } from "../../asn/parts";
import { NEW_SERIES, parseWhole, seriesBody, seriesChanged, seriesDraftOf, seriesPatch, shapeChanged, validateMarker, type SeriesDraft } from "../../asn/seriesDraft";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { useCreateSeries, useProbeConnection, useUpdateSeries } from "../api";
import { ConflictNote, LostAnswer } from "./ConnectionEditor";
import { EditorBar, ProbeLine, type ProbeResult } from "./EditorBar";
import { NOTE_BOX, revealPanel, useEditorEntry, useFocusFirstError, useShowNote, type EditorHandle, type EditorState, type Saved } from "./editorKit";
import { EditorField, NotSaved, TextChange } from "./fields";
import { hubText } from "./hubText";
import { answerLost, changedMeanwhile, conflictKey, readSeriesNow, type Meanwhile } from "./saveCheck";

type Field = "name" | "marker" | "range_from" | "range_to" | "padding";

const fieldOf = (error: ApiError, fallback: Field): Field => {
  const named = error.errorDetail?.field;
  return named === "name" || named === "marker" || named === "range_from" || named === "range_to" || named === "padding" ? named : fallback;
};

interface Props {
  connection: Connection;
  /** The series to change; `null` adds a new one. */
  row: SeriesRow | null;
  handle: RefObject<EditorHandle | null>;
  onState: (state: EditorState) => void;
  onSaved: (saved?: Saved) => void;
  onCancel: () => void;
}

/**
 * Adds or changes one series. The only rule it knows is that a marker is letters (so a digit is named while it is typed);
 * the overlap, the range and the digits are the hub's, shown on their fields from its answer. Saved with the page's bar.
 */
export function SeriesEditor({ connection, row, handle, onState, onSaved, onCancel }: Props) {
  const { t, i18n } = useLingui();
  const asnError = useAsnErrorText();
  const panel = useEditorEntry();
  const headingId = useId();
  const [initial] = useState<SeriesDraft>(() => (row ? seriesDraftOf(row) : NEW_SERIES));
  const [draft, setDraft] = useState<SeriesDraft>(initial);
  const [refusal, setRefusal] = useState<ApiError | null>(null);
  const [result, setResult] = useState<ProbeResult | null>(null);
  // A save whose answer was lost: not known whether it was saved. A second Save asks the list first and never adds a second copy by itself.
  const [outcome, setOutcome] = useState<"unknown" | "not_saved" | null>(null);
  const uncertain = useRef(false);
  const [conflict, setConflict] = useState<Meanwhile[] | null>(null);
  const seen = useRef<string | null>(null);
  const [gone, setGone] = useState(false);
  const notes = useShowNote(outcome ?? conflict ?? gone);
  const create = useCreateSeries(connection.id);
  const update = useUpdateSeries(connection.id);
  const probe = useProbeConnection();
  const saving = create.isPending || update.isPending;
  useFocusFirstError(panel, refusal);

  const changed = seriesChanged(draft, initial);
  const markerProblem = validateMarker(draft.marker);
  const wholeProblem = (text: string) => text.trim() !== "" && parseWhole(text) === null;
  const body = seriesBody(draft);
  const canSave = !gone && changed && body !== null && markerProblem === null;

  const set = (patch: Partial<SeriesDraft>) => {
    // A refusal belongs to the value it refused; typing again takes it away.
    setRefusal(null);
    setResult(null);
    setOutcome(null);
    setConflict(null);
    // The person edited after the note: what the next Save would overwrite is a new question, so the note comes again.
    seen.current = null;
    setDraft((current) => ({ ...current, ...patch }));
  };

  /** The fields this save would send, with what each was when the form opened, is now on the server, and is typed. */
  const outgoing = (fresh: SeriesRow) => {
    const now = seriesDraftOf(fresh);
    const labels: Record<keyof SeriesDraft, string> = { name: t`Name`, marker: t`Marker`, rangeFrom: t`Numbers from`, rangeTo: t`Numbers to`, padding: t`Digits` };
    return (Object.keys(labels) as (keyof SeriesDraft)[])
      .filter((key) => draft[key] !== initial[key])
      .map((key) => ({ field: labels[key], was: initial[key], now: now[key], typed: key === "marker" ? draft[key].toUpperCase() : key === "name" ? hubText(draft[key]) : draft[key].trim() }));
  };

  /** A created series is in the list with what was typed (the marker is kept in capitals, the name as the hub cleans it). */
  const created = (rows: readonly SeriesRow[]) =>
    body !== null && rows.some((r) => r.name === hubText(body.name) && r.marker === body.marker.toUpperCase() && r.range_from === body.range_from && r.range_to === body.range_to && r.padding === body.padding);

  const doSave = async (): Promise<boolean> => {
    if (!canSave || saving || body === null) return false;
    setRefusal(null);
    setOutcome(null);
    try {
      if (row) {
        const found = await readSeriesNow(connection.id);
        if (found.kind === "found") {
          const fresh = found.value.find((r) => r.id === row.id);
          if (!fresh) {
            setGone(true);
            return false;
          }
          const meanwhile = changedMeanwhile(outgoing(fresh));
          if (meanwhile.length > 0 && seen.current !== conflictKey(meanwhile)) {
            seen.current = conflictKey(meanwhile);
            setConflict(meanwhile);
            return false;
          }
        }
        await update.mutateAsync({ id: row.id, body: seriesPatch(draft, initial) });
      } else {
        if (uncertain.current) {
          // The first attempt may have been saved: look before a second copy is sent.
          const found = await readSeriesNow(connection.id);
          if (found.kind === "found" && created(found.value)) {
            onSaved({ verified: true });
            return true;
          }
          if (found.kind === "unknown") {
            setOutcome("unknown");
            return false;
          }
        }
        await create.mutateAsync(body);
      }
      onSaved();
      return true;
    } catch (error) {
      if (error instanceof ApiError && !answerLost(error)) {
        setRefusal(error);
        return false;
      }
      // The answer never came: the list says whether it was saved.
      uncertain.current = true;
      const found = await readSeriesNow(connection.id);
      if (found.kind === "found") {
        const fresh = row ? found.value.find((r) => r.id === row.id) : undefined;
        const saved = row ? fresh !== undefined && outgoing(fresh).every((f) => f.now === f.typed) : created(found.value);
        if (saved) {
          onSaved({ verified: true });
          return true;
        }
      }
      setOutcome(found.kind === "unknown" ? "unknown" : "not_saved");
      return false;
    } finally {
      create.reset();
      update.reset();
    }
  };
  useImperativeHandle(handle, () => ({ save: doSave, reveal: () => revealPanel(panel) }));
  useEffect(() => onState({ dirty: changed, canSave }), [changed, canSave, onState]);

  // The words for what the hub refused, on the field it names. A code that has no field of its own is a line of its own.
  const errors: Partial<Record<Field, string>> = {};
  let overlap = false;
  let outside = false;
  if (markerProblem === "digit") errors.marker = t`Letters only: remove the digit.`;
  else if (markerProblem === "not_letter") errors.marker = t`Letters only: A to Z, no spaces or signs.`;
  if (wholeProblem(draft.rangeFrom)) errors.range_from = t`Whole numbers only.`;
  if (wholeProblem(draft.rangeTo)) errors.range_to = t`Whole numbers only.`;
  if (wholeProblem(draft.padding)) errors.padding = t`Whole numbers only.`;
  let line: string | null = null;
  if (refusal) {
    const range = fieldOf(refusal, "range_from");
    switch (refusal.code) {
      case "asn_marker_has_digits":
        errors.marker = t`Letters only: remove the digit.`;
        break;
      case "asn_marker_invalid":
        errors.marker = t`Letters only, A to Z, up to 8.`;
        break;
      case "asn_series_overlap": {
        overlap = true;
        const other = refusal.errorDetail?.overlaps as { name?: unknown; range_from?: unknown; range_to?: unknown } | undefined;
        const name = typeof other?.name === "string" ? other.name : null;
        const from = typeof other?.range_from === "number" ? i18n.number(other.range_from) : null;
        const to = typeof other?.range_to === "number" ? i18n.number(other.range_to) : null;
        errors.range_to =
          name !== null && from !== null && to !== null
            ? t`This range overlaps the series “${name}” (${from}–${to}) on the same connection. Choose numbers that no other series of ${connection.name} uses.`
            : t`This range overlaps another series on the same connection. Choose numbers that no other series of ${connection.name} uses.`;
        break;
      }
      case "asn_series_range_invalid":
        errors[range === "range_to" ? "range_to" : "range_from"] = t`Check the range: its start is 1 or more, its end is not below its start, and both stay within the largest number an ASN can have.`;
        break;
      case "asn_series_range_excludes_reservations":
        outside = true;
        errors.range_to = t`This range would leave numbers of this series outside it: printed labels that were not released, numbers of a running job, lost numbers or numbers that Paperless has assigned. Keep them inside the range. Release the ones you can on the numbers page first.`;
        break;
      case "asn_series_padding_invalid":
        errors.padding = t`Digits must be between 3 and 10.`;
        break;
      case "asn_invalid_value":
        if (fieldOf(refusal, "name") === "name") errors.name = t`Enter a name of 1 to 64 characters.`;
        else line = asnError(refusal);
        break;
      case "asn_series_limit":
        line = t`This connection holds the most series it can. Delete one you no longer use, then add this one.`;
        break;
      default:
        line = asnError(refusal);
    }
  }
  // A range error stands under the end of the range and marks both ends; the overlap and the outside case say so for the pair.
  const rangeMarked = overlap || outside;
  const shown = Object.values(errors).length;

  const runTest = () =>
    probe.mutate(
      { id: connection.id },
      { onSuccess: (answer) => setResult(answer) },
    );

  return (
    <>
      <section ref={panel} aria-labelledby={headingId} className={`${PANEL} flex flex-col gap-4`}>
        <h3 id={headingId} className="text-section font-bold [overflow-wrap:anywhere]">
          {row ? t`Edit series “${row.name}”` : t`Add series to ${connection.name}`}
        </h3>
        <EditorField label={t`Name`} value={draft.name} onChange={(name) => set({ name })} error={errors.name} />
        <EditorField
          label={t`Marker`}
          value={draft.marker}
          onChange={(marker) => set({ marker })}
          mono
          error={errors.marker}
          hint={t`Letters only, up to 8. Digits would be read by Paperless as part of the number.`}
        />
        <EditorField label={t`Numbers from`} value={draft.rangeFrom} onChange={(rangeFrom) => set({ rangeFrom })} mono inputMode="numeric" error={rangeMarked ? undefined : errors.range_from} invalidMark={rangeMarked || Boolean(errors.range_from)} />
        <EditorField
          label={t`Numbers to`}
          value={draft.rangeTo}
          onChange={(rangeTo) => set({ rangeTo })}
          mono
          inputMode="numeric"
          error={errors.range_to}
          invalidMark={rangeMarked || Boolean(errors.range_to)}
          hint={
            row ? (
              <>
                {t`Numbers that were already printed from this series have to stay inside the range.`}
                {outside ? (
                  <span className="block">
                    <Link to="/asn" className={LINK_LINE}>
                      {t`Open the ASN numbers`}
                    </Link>
                  </span>
                ) : null}
              </>
            ) : undefined
          }
        />
        <EditorField label={t`Digits`} value={draft.padding} onChange={(padding) => set({ padding })} mono inputMode="numeric" error={errors.padding} hint={t`Zero padding, 3 to 10.`} />
        {row && shapeChanged(draft, initial) ? <TextChange /> : null}
        <div ref={notes} className={`flex flex-col gap-4 empty:hidden ${NOTE_BOX}`}>
          {gone ? (
            <Callout tone="bad" alert title={t`This series was removed`}>
              {t`Someone else deleted this series while you were editing it, so your entries cannot be saved. Cancel to close the form.`}
            </Callout>
          ) : null}
          {conflict ? <ConflictNote found={conflict} kind="series" /> : null}
          {outcome ? <LostAnswer outcome={outcome} /> : null}
        </div>
        {line ? (
          <p role="alert" className="text-ink">
            {line}
          </p>
        ) : null}
        {refusal && shown > 0 ? <NotSaved count={shown} /> : null}
        {result ? <ProbeLine result={result} listVisibility={connection.visibility} /> : null}
        {probe.isError ? <p role="alert">{asnError(probe.error, t`The test could not be run.`)}</p> : null}
        <div>
          <Button onPress={onCancel} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
        </div>
      </section>
      <EditorBar dirty={changed} canSave={canSave} saving={saving} onSave={() => void doSave()} onTest={runTest} testing={probe.isPending} />
    </>
  );
}
