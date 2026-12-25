// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useAsnSheetTypes } from "./sheetType";
import { useSheet } from "../sheets/api";
import { formatMm, remainingMargins } from "../sheets/cellState";
import { typeLabel } from "../sheets/typeLabel";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { usePrinters } from "../printers/api";
import { useAsnPreview, useAsnSheets, type AsnPreviewIn } from "./api";
import { AsnSheetMap, planCells } from "./AsnSheetMap";
import { useSeriesEntries } from "./entries";
import { capacityOf } from "./job";
import { Button } from "react-aria-components";
import { useCanPrint } from "../integrations/api";
import { Callout, Crumbs, LINK, LoadFailure, NeedsPrintKey } from "./parts";
import { QrCode } from "./QrCode";
import { labelText } from "./text";

const labelRoute = getRouteApi("/asn/label");

/** Screen pixels per millimetre of the close-up and of the true-size row (96 dpi is 3.78 px per mm); the text says the ratio, rounded. */
const CLOSE_UP_UNIT = 12;
const TRUE_SIZE_UNIT = 3.78;
const zoom = Math.round(CLOSE_UP_UNIT / TRUE_SIZE_UNIT);

/** One label at the proportions of the real one: the QR code with the label text, and the same text beside it. */
function TrueLabel({ text, unit, width, height }: { text: string; unit: number; width: number; height: number }) {
  const { t } = useLingui();
  return (
    <div
      className="flex shrink-0 items-center overflow-hidden border border-line-strong bg-surface"
      style={{ width: width * unit, height: height * unit, gap: unit * 1.2, paddingInline: unit }}
    >
      <QrCode text={text} size={Math.min(height - 2, 8) * unit} label={t`QR code of ${text}`} />
      <b className="whitespace-nowrap font-mono leading-none tracking-tight" style={{ fontSize: unit * 2.55 }}>
        {text}
      </b>
    </div>
  );
}

/**
 * One ASN label close up, at true size on the screen, the values of the sheet and the sheet map (mockup p4-07c). The numbers
 * are examples: the first free ones of the series. The page asks the hub for nothing it does not already show elsewhere.
 */
export function AsnLabelPage() {
  return useCanPrint() ? <LabelPage /> : <NeedsPrintKey />;
}

function LabelPage() {
  const { t, i18n } = useLingui();
  const search = labelRoute.useSearch();
  const series = useSeriesEntries();
  const { entries } = series;
  const entry = entries.find((e) => e.connection.id === search.connection && e.series.id === search.series) ?? entries[0] ?? null;
  const { type, status: typeStatus, retry: retryTypes } = useAsnSheetTypes(search.type ?? null);
  const started = useAsnSheets(type?.key ?? null).data ?? [];
  const startedSheet = started.find((s) => s.id === search.sheet) ?? null;
  const sheet = useSheet(startedSheet?.code ?? "");
  const printer = (usePrinters().data ?? []).find((p) => p.backend === "ipp" && p.enabled) ?? null;
  const exampleRequest: AsnPreviewIn | null =
    entry && type && printer
      ? { connection: entry.connection.id, series: entry.series.id, sheet_type: type.key, printer_id: printer.id, mode: "new", number_mode: "fill_gaps", complete: false, count: 3, sheet_id: null }
      : null;
  const examples = useAsnPreview(exampleRequest).data ?? { kind: "none" as const };

  if (!entry || !type) {
    // Nothing to show yet: still on its way, or a read failed. A failed read says so; "Loading…" for ever helps nobody.
    return (
      <div className="flex flex-col gap-4">
        <Crumbs here={t`Label`} via={{ label: t`Print ASN labels`, to: "/asn/print" }} />
        {series.errorKind !== null && !entry ? (
          <LoadFailure kind={series.errorKind} error={series.error} onRetry={series.retry} />
        ) : typeStatus === "failed" ? (
          <Callout tone="warn" alert title={t`The sheet types could not be read.`}>
            <Button className={`${SECONDARY_BUTTON} mt-2`} onPress={retryTypes}>
              {t`Try again`}
            </Button>
          </Callout>
        ) : typeStatus === "none" ? (
          <Callout tone="info" title={t`No sheet type can carry a QR code`}>
            {t`An ASN label needs a sheet type whose labels are big enough for a QR code, not round and not archived. ASN labels print on sheets, never on tape or QL rolls.`}
          </Callout>
        ) : (
          <p role="status" className="text-ink-2">{t`Loading…`}</p>
        )}
      </div>
    );
  }
  const g = type.geometry;
  const first = entry.summary?.next_free ?? entry.series.range_from;
  // The numbers the next three labels would really get: the numbers after the first free one are not necessarily free (gaps),
  // so they come from the same preview the job page shows. Without it only the first free number is an honest example.
  const sampled = examples.kind === "ready" ? examples.preview.numbers.slice(0, 3) : [];
  const samples = sampled.length > 0 ? sampled : [first];
  const text = (n: number) => labelText(entry.head, entry.series.padding, n);
  const total = g.cols * g.rows;
  const capacity = capacityOf(g);
  const used = startedSheet && sheet.data ? sheet.data.cells.map((c) => c.cell) : [];
  const count = startedSheet ? startedSheet.free_cells : Math.min(search.count ?? capacity, capacity);
  const idCell = type.id_cell !== null && type.id_cell >= 1 && type.id_cell <= total ? type.id_cell : 1;
  const map = planCells(total, used, count, startedSheet ? null : idCell);
  const firstCell = map.fresh[0] ?? null;
  const margins = remainingMargins(g);
  const digits = entry.series.padding;
  const prefix = entry.connection.prefix;

  return (
    <div className="flex flex-col gap-6">
      <Crumbs here={t`Label`} via={{ label: t`Print ASN labels`, to: "/asn/print", search: { connection: entry.connection.id, series: entry.series.id } }} />
      {series.errorKind !== null ? <LoadFailure kind={series.errorKind} error={series.error} onRetry={series.retry} /> : null}
      <header className="flex flex-col gap-1">
        <h1 className="text-title font-bold">{t`ASN label`}</h1>
        <p className="text-ink-2 [overflow-wrap:anywhere]">
          {t`Sheet type ${typeLabel(type)} · ${formatMm(g.label_w, i18n.locale)} × ${formatMm(g.label_h, i18n.locale)} · ${total} per sheet · prefix ${prefix}, ${digits} digits`}
        </p>
      </header>
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
        <div className="flex min-w-0 flex-col gap-4">
          <section aria-labelledby="asn-close-h" className={`${PANEL} flex flex-col gap-3`}>
            <h2 id="asn-close-h" className={SECTION_HEADING}>
              {t`Close-up`}
            </h2>
            <div className="max-w-full overflow-x-auto">
              <TrueLabel text={text(samples[0] ?? first)} unit={CLOSE_UP_UNIT} width={g.label_w} height={g.label_h} />
            </div>
            <p className="text-small text-ink-2">
              {t`The QR code carries the whole label text, the prefix and the number, as Paperless reads it. The same text stands beside it at a readable size. This is about ${zoom} times true size.`}
            </p>
          </section>
          <section aria-labelledby="asn-true-h" className={`${PANEL} flex flex-col gap-3`}>
            <h2 id="asn-true-h" className={SECTION_HEADING}>
              {t`True size on screen`}
            </h2>
            <div className="flex flex-wrap items-center gap-4">
              {samples.map((n) => (
                <TrueLabel key={n} text={text(n)} unit={TRUE_SIZE_UNIT} width={g.label_w} height={g.label_h} />
              ))}
            </div>
            <p className="text-small text-ink-2">
              {t`Screens vary slightly in size: check the real size with the calibration sheet.`} <Link to="/calibration" className={LINK}>{t`Open the calibration`}</Link>
            </p>
          </section>
          <section aria-labelledby="asn-values-h" className={`${PANEL} flex flex-col gap-2`}>
            <h2 id="asn-values-h" className={SECTION_HEADING}>
              {t`Sheet values`}
            </h2>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
              <dt className="text-ink-2">{t`Margins`}</dt>
              <dd className="m-0">
                {t`${formatMm(g.margin_top, i18n.locale)} top · ${formatMm(margins.bottom, i18n.locale)} bottom · ${formatMm(g.margin_left, i18n.locale)} left · ${formatMm(margins.right, i18n.locale)} right`}
              </dd>
              <dt className="text-ink-2">{t`Gaps`}</dt>
              <dd className="m-0">{t`${formatMm(g.pitch_x - g.label_w, i18n.locale)} across · ${formatMm(g.pitch_y - g.label_h, i18n.locale)} down`}</dd>
              <dt className="text-ink-2">{t`Layout`}</dt>
              <dd className="m-0">{t`${g.cols} across × ${g.rows} down, pitch ${formatMm(g.pitch_x, i18n.locale)} × ${formatMm(g.pitch_y, i18n.locale)}`}</dd>
            </dl>
          </section>
        </div>
        <section aria-labelledby="asn-map-h" className={`${PANEL} flex min-w-0 flex-col gap-3`}>
          <h2 id="asn-map-h" className={SECTION_HEADING}>
            {t`Sheet`}
          </h2>
          <AsnSheetMap geometry={g} state={map} label={startedSheet ? startedSheet.code : t`New sheet`} />
          <p className="text-small text-ink-2">
            {firstCell === null
              ? t`This sheet has no free cell.`
              : startedSheet
                ? t`The first label goes into cell ${firstCell} (outlined), the first free cell. Used cells stay as they were.`
                : t`The first label goes into cell ${firstCell} (outlined). The sheet code takes cell ${idCell}. The rest stays free for later.`}
          </p>
        </section>
      </div>
      <Callout tone="info" title={t`The numbers on this page are examples`}>
        {t`The real numbers come from the preview of the job, which asks Paperless right before they are chosen.`}
      </Callout>
    </div>
  );
}
