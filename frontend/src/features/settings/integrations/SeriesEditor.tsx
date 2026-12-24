// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useImperativeHandle, useState, type RefObject } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import type { Connection, SeriesRow } from "../../asn/api";
import { useAsnErrorText } from "../../asn/errors";
import { LINK_LINE } from "../../asn/parts";
import { NEW_SERIES, parseWhole, seriesBody, seriesChanged, seriesDraftOf, seriesPatch, shapeChanged, validateMarker, type SeriesDraft } from "../../asn/seriesDraft";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { useCreateSeries, useProbeConnection, useUpdateSeries } from "../api";
import { EditorBar, ProbeLine, type ProbeResult } from "./EditorBar";
import { useEditorEntry, type EditorHandle, type EditorState } from "./editorKit";
import { EditorField, NotSaved, TextChange } from "./fields";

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
  onSaved: () => void;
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
  const create = useCreateSeries(connection.id);
  const update = useUpdateSeries(connection.id);
  const probe = useProbeConnection();
  const saving = create.isPending || update.isPending;

  const changed = seriesChanged(draft, initial);
  const markerProblem = validateMarker(draft.marker);
  const wholeProblem = (text: string) => text.trim() !== "" && parseWhole(text) === null;
  const body = seriesBody(draft);
  const canSave = changed && body !== null && markerProblem === null;

  const set = (patch: Partial<SeriesDraft>) => {
    // A refusal belongs to the value it refused; typing again takes it away.
    setRefusal(null);
    setResult(null);
    setDraft((current) => ({ ...current, ...patch }));
  };

  const doSave = async (): Promise<boolean> => {
    if (!canSave || saving || body === null) return false;
    setRefusal(null);
    try {
      if (row) await update.mutateAsync({ id: row.id, body: seriesPatch(draft, initial) });
      else await create.mutateAsync(body);
      onSaved();
      return true;
    } catch (error) {
      setRefusal(error instanceof ApiError ? error : new ApiError(0, "network_error", ""));
      return false;
    }
  };
  useImperativeHandle(handle, () => ({ save: doSave }));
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
        if (fieldOf(refusal, "name") === "name") errors.name = t`Enter a name.`;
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
                  <>
                    {" "}
                    <Link to="/asn" className={LINK_LINE}>
                      {t`Open the ASN numbers`}
                    </Link>
                  </>
                ) : null}
              </>
            ) : undefined
          }
        />
        <EditorField label={t`Digits`} value={draft.padding} onChange={(padding) => set({ padding })} mono inputMode="numeric" error={errors.padding} hint={t`Zero padding, 3 to 10.`} />
        {row && shapeChanged(draft, initial) ? <TextChange /> : null}
        {line ? (
          <p role="alert" className="text-ink">
            {line}
          </p>
        ) : null}
        {refusal && shown > 0 ? <NotSaved count={shown} /> : null}
        {result ? <ProbeLine result={result} /> : null}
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
