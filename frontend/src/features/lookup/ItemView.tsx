// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { ambiguousLookup } from "../../api/errorDetail";
import { CandidateList } from "./CandidateList";
import { ContentTypeSelect } from "./ContentTypeSelect";
import { LocationProblemView } from "./LocationProblem";
import { useSession } from "../../app/session";
import { useIsAdmin } from "../integrations/api";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { HINT, LABEL, SelectField } from "../settings/controls";
import { PANEL } from "../ui";
import {
  contentTypesFor,
  defaultContentTypeFor,
  hasQr,
  isSpoolLabel,
  KEPT_STYLES,
  QR_PATH_APP,
  safeHref,
  useAppName,
  useLookupAppGate,
  type KeptStyle,
} from "./apps";
import { labelBlockedOf, labelDefaultsOf, swatchOf, useLookup, usePreviewImage, usePrintNow, type LookupResult } from "./api";
import { useInboxErrorText } from "../inbox/errors";
import { clampCopies, MAX_COPIES, useCart, type ContentType, type LookupApp } from "./cart";
import { LayoutPicker } from "../layout/LayoutPicker";
import { tapeMmOfStatus, useLabelLayout } from "../layout/ql";
import {
  KeptDirectionControl,
  keptStyleLayout,
  KeptVariantNotes,
  useArrangementText,
  useClassicOptions,
  useDrawnAs,
  useDrawnSize,
  useKeptStyleOptions,
  type KeptDirection,
} from "./keptStyle";
import { LabelPreview } from "./LabelPreview";
import { LabelSources } from "./LabelSources";
import { GateNotice } from "./GateNotice";
import { LocationPage } from "./LocationPage";
import { recordRecent } from "./recent";
import { shownId } from "./shownId";
import { usePrintErrorText } from "../printers/printErrorText";
import { PrinterPicker, usePrinterChoice } from "./PrinterPicker";
import { SheetSection } from "../sheets/print/SheetSection";
import { notePrintError } from "../printers/coverRefusals";
import { unsupportedRoll } from "../printers/roll";
import { linkHost } from "../archive/search";
import { ImageIcon, InfoIcon } from "../../shell/icons";
import { DetailsPanel } from "./DetailsPanel";
import { useItemDetails } from "./details";
import { ItemImage } from "./ItemImage";

const lookupRoute = getRouteApi("/lookup/$app/$id");
const STEP = "press grid size-11 shrink-0 place-items-center rounded-r2 border border-line-strong bg-surface text-ink transition-colors duration-150 hover:bg-sunken data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/** `/lookup/$app/$id` for any app; an app this build does not know reads as not found. */
export function LookupPage() {
  const { app, id } = lookupRoute.useParams();
  return <ItemRoute app={app} id={id} />;
}

const locApi = getRouteApi("/loc/$id");
const assetApi = getRouteApi("/asset/$id");
const spoolApi = getRouteApi("/spool/$id");
const productApi = getRouteApi("/product/$id");

/**
 * `/loc/<code>`, the path printed in a Snipe-IT location label: the location page with its assets (#236). The other
 * label paths below open one item.
 */
export function LocPage() {
  const gate = useLookupAppGate();
  const code = locApi.useParams().id;
  if (gate.status !== "ready") return <GateNotice status={gate.status} retry={gate.retry} />;
  // Nothing is sent without a Snipe-IT to ask: that is "not set up", not "no item has this ID".
  if (!gate.isLookupApp(QR_PATH_APP.loc)) return <LocationProblemView problem={{ kind: "not-set-up" }} code={code} retry={() => undefined} />;
  return <LocationPage code={code} />;
}

/** The paths printed in QR codes (same mapping as `backend/app/api/routes/qr.py`). */
export const AssetPage = () => <ItemRoute app={QR_PATH_APP.asset} id={assetApi.useParams().id} />;
export const SpoolPage = () => <ItemRoute app={QR_PATH_APP.spool} id={spoolApi.useParams().id} />;
export const ProductPage = () => <ItemRoute app={QR_PATH_APP.product} id={productApi.useParams().id} />;

function ItemRoute({ app, id }: { app: string; id: string }) {
  const { t } = useLingui();
  const gate = useLookupAppGate();
  if (gate.status !== "ready") return <GateNotice status={gate.status} retry={gate.retry} />;
  if (!gate.isLookupApp(app)) return <NotFound heading={t`Not found`} app={app} id={id} />;
  return <Item app={app} id={id} />;
}

function NotFound({ heading, app, id }: { heading: string; app: string; id: string }) {
  const { t } = useLingui();
  return (
    <div className="flex flex-col gap-3">
      <h1 className="text-title font-bold">{heading}</h1>
      {shownId(app, id) === null ? null : (
        <p className="text-ink-2">
          {t`No item has this ID:`} <code className="break-words text-ink [overflow-wrap:anywhere]">{id}</code>
        </p>
      )}
    </div>
  );
}

function Item({ app, id }: { app: LookupApp; id: string }) {
  const { t } = useLingui();
  const appNames = useAppName();
  const name = appNames(app);
  const lookup = useLookup(app, id);
  const found = lookup.data;
  // An item that was shown goes on the start page's "Recently opened"; a failed lookup does not.
  useEffect(() => {
    if (found) recordRecent(app, { id, name: found.name ?? id });
  }, [app, id, found]);

  if (lookup.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (lookup.isError) {
    const error = lookup.error;
    if (error instanceof ApiError && error.status === 404) {
      return <NotFound heading={t`Not found in ${name}`} app={app} id={id} />;
    }
    if (error instanceof ApiError && error.status === 503 && error.code === "integration_not_configured") {
      return (
        <div className="flex flex-col gap-3">
          <h1 className="text-title font-bold">{t`This item cannot be shown`}</h1>
          <p className="text-ink-2">{t`${name} is not set up yet, so this item cannot be shown.`}</p>
          <Link to="/settings/integrations" className="w-fit text-link underline underline-offset-2">
            {t`Open Settings › Integrations`}
          </Link>
        </div>
      );
    }
    // Two entries carry the same code: a retry cannot help, the data in the integration must change.
    const ambiguous = ambiguousLookup(error);
    if (ambiguous) {
      return (
        <div className="flex flex-col gap-3">
          <h1 className="text-title font-bold">{t`Several entries match in ${name}`}</h1>
          <p className="text-ink-2">
            {/* Snipe-IT's `loc:` codes are the only refusal today, so only its wording says "location". */}
            {app === "snipeit"
              ? t`More than one location in ${name} has this code. Rename one of them there, then scan again:`
              : t`More than one item in ${name} has this ID. Fix it there, then try again:`}{" "}
            <code className="break-words text-ink">{id}</code>
          </p>
          <CandidateList candidates={ambiguous.candidates} total={ambiguous.total} />
        </div>
      );
    }
    // The code is shorter than the hub can search for: a longer one answers.
    if (error instanceof ApiError && error.status === 422 && error.code === "app-lookup-too-broad") {
      return (
        <div className="flex flex-col gap-3">
          <h1 className="text-title font-bold">{t`The code is too short for ${name}`}</h1>
          <p className="text-ink-2">
            {t`This code matches too many entries in ${name} to tell them apart. Scan the label again or use a longer code:`} <code className="break-words text-ink">{id}</code>
          </p>
        </div>
      );
    }
    // The cause in words (newcomer walkthrough of 1.8.0-rc.1): the integration, the hub, or neither known.
    const lookupFailed = error instanceof ApiError && error.code === "integration_lookup_failed";
    const cause = lookupFailed
      ? t`${name} did not answer, or refused the request. Check its address and API key under Settings › Integrations, then try again.`
      : error instanceof ApiError && error.status === 0 && error.code === "network_error"
        ? t`The server cannot be reached.`
        : t`The item could not be loaded.`;
    return (
      <div className="flex flex-col gap-3">
        <p role="alert">{cause}</p>
        {lookupFailed ? (
          <Link to="/settings/integrations" className="w-fit text-link underline underline-offset-2">
            {t`Open Settings › Integrations`}
          </Link>
        ) : null}
        <Button className="w-fit text-link underline underline-offset-2" onPress={() => void lookup.refetch()}>
          {t`Try again`}
        </Button>
      </div>
    );
  }
  return <ItemDetail key={`${lookup.data.app}:${lookup.data.id}`} item={lookup.data} />;
}

function ItemDetail({ item }: { item: LookupResult }) {
  const { t } = useLingui();
  const appNames = useAppName();
  const errorText = usePrintErrorText();
  // A read key may look and fill the cart but not print: say so before the press, not with a 403 after it.
  const readOnly = useSession().scope === "read";
  const cart = useCart();
  const inboxErrorText = useInboxErrorText();
  // The outcome of the last "Add to print inbox": confirmed only once the hub has stored the line.
  const [addOutcome, setAddOutcome] = useState<{ ok: true } | { ok: false; text: string } | null>(null);
  const printers = usePrinters();
  const enabled = (printers.data ?? []).filter((x) => x.enabled);
  const statuses = usePrinterStatuses(enabled);
  const { usable, selected, choose } = usePrinterChoice(printers.data, statuses);
  const status = usePrinterStatus(selected?.id ?? "", !!selected);
  // The user's own pick stays; until there is one, the start layout follows the printer and tape (#346).
  const [chosen, setContentType] = useState<ContentType | null>(null);
  // What the integration wants the item printed with (Kept: two copies for a box, one for a place or a thing). The
  // server holds that rule; the dialog only starts from it, and every value stays editable.
  const defaults = labelDefaultsOf(item);
  // A Kept item prints as `kept_label`: a person chooses a style and a direction (the hub resolves the variant for the
  // tape), not a generic layout. Starts from the kind's defaults; every value stays editable.
  const isKept = item.app === "kept" && defaults !== null && defaults.hasFacts;
  const [keptStyle, setKeptStyle] = useState<KeptStyle>(defaults?.style ?? "kept");
  const [keptDirection, setKeptDirection] = useState<KeptDirection>(defaults?.orientation ?? "auto");
  const [classicType, setClassicType] = useState<string>(defaults?.contentType ?? "qr_three_lines");
  const [classicPreset, setClassicPreset] = useState<string>(defaults?.preset ?? "compact");
  const keptLayout = isKept ? keptStyleLayout(keptStyle, keptDirection, keptStyle === "classic" ? { content_type: classicType, layout_preset: classicPreset } : undefined) : undefined;
  const styleOptions = useKeptStyleOptions();
  const classicOptions = useClassicOptions();
  // An integration that cannot print the item as a QR label yet (Kept without a public web address) says why instead of
  // failing a print. Text layouts carry no QR code, so they stay available (`blocked` is set below, once the layout is known).
  const noAddress = labelBlockedOf(item) !== null;
  const [copies, setCopies] = useState(defaults?.copies ?? 1);
  // What is typed in the field while it is being edited. Only a whole number from 1 to 10 becomes the number of copies;
  // anything else ("", "0", "-1", "1.5") stays a draft that is shown, marks the field invalid and holds Print back, so
  // what is shown is never different from what prints. Leaving the field shows the number that counts again.
  const [copiesDraft, setCopiesDraft] = useState<string | null>(null);
  const copiesInvalid = copiesDraft !== null && !(/^\d+$/.test(copiesDraft.trim()) && Number(copiesDraft) >= 1);
  const admin = useIsAdmin();
  // The facts and the picture of the item (#244, #28). Neither is needed to print: a failure shows a calm note.
  const details = useItemDetails(item.app, item.id);
  const [pictureFailed, setPictureFailed] = useState(false);
  // Until the integration has said whether there is a picture, no request is made; an integration that cannot say (no
  // details) is asked for the picture anyway, and a 404 leaves the quiet placeholder.
  const pictureKnown = details.data !== undefined;
  const picturePending = !pictureKnown && details.isFetching;
  const pictureAsked = pictureKnown ? details.data.image : true;
  const actionsRef = useRef<HTMLDivElement>(null);
  // With the on-screen keyboard open the page is short. Focusing the field must leave the print buttons in sight, or
  // the number is changed and the button is out of reach; the browser only brings the field itself into view.
  const keepActionsInSight = (field: HTMLElement) =>
    requestAnimationFrame(() => {
      const bottom = actionsRef.current?.getBoundingClientRect().bottom;
      if (bottom !== undefined && bottom > (window.visualViewport?.height ?? window.innerHeight)) field.scrollIntoView({ block: "center" });
    });
  const print = usePrintNow();
  // A page printer prints onto sheets (the sheet section); only tape printers get the tape preview.
  const pagePrinter = selected?.backend === "ipp";
  // A roll the hub cannot print on: the button is off, the picker says why (the hub refuses it with 409 too).
  const rollBlocked = !pagePrinter && unsupportedRoll(selected ? status.data : undefined) !== null;
  const tapeMm = tapeMmOfStatus(selected ? status.data : null);
  const medium = { backend: selected?.backend, tapeMm, hasSwatch: swatchOf(item) !== undefined };
  const startType = defaults?.contentType ?? defaultContentTypeFor(item.app, medium);
  // A pick the printer's tape does not carry (Tower on 12 mm tape) falls back to the start layout, and the picker says so (#493).
  const pickWasDropped = chosen !== null && !contentTypesFor(item.app, medium).includes(chosen);
  const contentType: ContentType = isKept ? "kept_label" : chosen !== null && !pickWasDropped ? chosen : startType;
  // A generic layout with a QR code needs the address before anything is drawn. Only a direct tape print is blocked: a
  // sheet print lets the chosen sheet type decide (a type without QR draws the layout as text; one with QR is refused by
  // the hub, and the sheet section shows that answer). A Kept label is judged by the hub per tape: it prints on 9 and 6 mm
  // tape without the address (the code is the short code), so the preview is asked for and answers `web_address_required`
  // where the variant that prints there needs it.
  const addressBlocked = noAddress && hasQr(contentType) && !pagePrinter && !isKept;
  const layout = useLabelLayout(selected, tapeMm, defaults && !isKept ? { ...(defaults.orientation ? { orientation: defaults.orientation } : {}), preset: defaults.preset } : undefined);
  // The spool label has no direction or arrangement to pick (#346), and a Kept label takes its direction from its style.
  const swatch = isSpoolLabel(contentType);
  const layoutOptions = swatch || isKept ? undefined : layout.options;
  const preview = usePreviewImage(item, contentType, tapeMm, !printers.isPending && !pagePrinter && !addressBlocked && !(selected && status.isPending), layoutOptions, keptLayout);
  const keptNeedsAddress = isKept && noAddress && !pagePrinter && preview.error instanceof ApiError && preview.error.code === "web_address_required";
  // Until the hub has answered, a Kept item without an address is not printable either: the answer may be that it needs one.
  const keptAddressUnknown = isKept && noAddress && !pagePrinter && preview.isPending;
  const blocked = addressBlocked || keptNeedsAddress;
  const drawnAs = useDrawnAs(preview.variant, keptStyle, keptDirection);
  const drawnSize = useDrawnSize(preview.variant);
  const arrangement = useArrangementText(preview.variant);

  const appName = appNames(item.app);
  const printerName = selected?.name ?? "";
  const href = safeHref(item.url);
  const printedId = shownId(item.app, item.id);
  const title = item.name ?? printedId ?? appName;
  // The default of a box is two copies, one for each side; the hint goes once the person changes the number.
  const copiesHint = defaults?.kind === "container" && defaults.copies === 2 && copies === 2 ? t`Two labels: one for each side of the box.` : null;
  // A sheet has no style or direction choice here (the page says it follows the kind): it gets the kind's layout, not a
  // pick made for a tape printer.
  const sentLayout =
    keptLayout && pagePrinter
      ? keptStyleLayout(defaults!.style, defaults!.orientation ?? "auto", { content_type: defaults!.contentType, layout_preset: defaults!.preset })
      : keptLayout;
  const asItem = { app: item.app, id: item.id, name: title, content_type: contentType, copies, ...(sentLayout ? { layout: sentLayout } : {}) };

  return (
    <div className="flex flex-col gap-6">
      <header className="flex items-center gap-4">
        <ItemImage
          app={item.app}
          id={item.id}
          size="thumb"
          edge={72}
          alt={t`Image from ${appName}`}
          present={pictureAsked}
          pending={picturePending}
          onFailed={() => setPictureFailed(true)}
          placeholder={{ icon: <ImageIcon width={30} height={30} />, none: t`No image`, failed: t`Image could not be loaded` }}
          className="border border-line"
        />
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="break-words text-title font-bold">{title}</h1>
            {defaults?.kind && (
              <span className="inline-flex min-h-6 items-center rounded-full border border-line-strong px-2.5 text-small font-bold text-ink-2">
                {defaults.kind === "container" ? t`Container` : defaults.kind === "place" ? t`Place` : t`Thing`}
              </span>
            )}
          </div>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ink-2">
            <span>{appName}</span>
            {printedId === null ? null : <code className="min-w-0 text-ink [overflow-wrap:anywhere]">{printedId}</code>}
            {href && (
              <>
                <a href={href} target="_blank" rel="noopener noreferrer" className="text-link underline underline-offset-2">
                  {t`Open in ${appName}`}
                </a>
                {linkHost(href) ? <span className="font-mono text-small text-ink-2 [overflow-wrap:anywhere]">{linkHost(href)}</span> : null}
              </>
            )}
          </p>
        </div>
      </header>

      {pictureFailed && details.data?.image ? (
        <div role="status" className="flex items-start gap-3 rounded-r2 bg-info-soft p-3 text-small">
          <InfoIcon width={18} height={18} className="mt-0.5 shrink-0 text-link" />
          <span>{t`The image could not be loaded from ${appName}. Everything else is shown.`}</span>
        </div>
      ) : null}

      {/* Phone: Preview, Print, then the details. Wide: Preview and details on the left, Print on the right, spanning both. */}
      <div
        className={
          pagePrinter
            ? "grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]"
            : "grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] lg:grid-rows-[auto_auto_auto_1fr]"
        }
      >
        {!pagePrinter && (
        <section aria-labelledby="preview-h" className={`${PANEL} flex flex-col gap-3 lg:col-start-1`}>
          <h2 id="preview-h" className="text-section font-bold">{t`Preview`}</h2>
          {blocked ? (
            <p className="grid min-h-32 place-items-center rounded-r2 bg-sunken p-4 text-ink-2">{t`The label cannot be drawn until its QR code has an address.`}</p>
          ) : (
            <LabelPreview preview={preview} layout={layoutOptions} />
          )}
          {isKept && !blocked && preview.variant ? (
            <>
              <p className="m-0 text-small text-ink-2">
                {t`Drawn as`} <strong className="text-ink">{drawnAs}</strong>
                {arrangement ? <> · {arrangement}</> : null}
                {drawnSize ? <> · {drawnSize}</> : null}
              </p>
              <KeptVariantNotes variant={preview.variant} />
            </>
          ) : null}
        </section>
        )}

        <section aria-labelledby="print-h" className={`${PANEL} flex flex-col gap-4 ${pagePrinter ? "" : "lg:col-start-2 lg:row-span-4 lg:row-start-1 lg:self-start"}`}>
          <h2 id="print-h" className="text-section font-bold">{t`Print`}</h2>
          {blocked && (
            <div role="alert" aria-labelledby="blocked-h" className="flex flex-col gap-1 rounded-r2 border border-warn bg-warn-soft p-3">
              <p id="blocked-h" className="m-0 font-bold">{t`${appName} has no public web address yet`}</p>
              {admin ? (
                <p className="m-0 text-small">
                  {t`The QR code of a ${appName} label is that address, so no label can be printed before it is set. Set it under Settings › Integrations › ${appName}, in the field`}{" "}
                  <Link to="/settings/integrations/$app/$tab" params={{ app: item.app, tab: "connection" }} className="text-link underline underline-offset-2">
                    {t`Public web address`}
                  </Link>
                  .
                </p>
              ) : (
                <p className="m-0 text-small">{t`The QR code of a ${appName} label is that address, so no label can be printed before it is set. Ask an admin to set the public web address of ${appName}.`}</p>
              )}
            </div>
          )}
          {noAddress && (hasQr(contentType) || isKept) && pagePrinter && (
            <p role="status" className={`${HINT} m-0`}>
              {t`${appName} has no public web address yet. A sheet type without QR codes prints this label as text; a sheet type with QR codes needs the address first.`}
            </p>
          )}
          <PrinterPicker
            printers={usable}
            value={selected?.id ?? null}
            onChange={choose}
            loading={printers.isPending}
            statuses={statuses}
          />
          {isKept ? (
            pagePrinter ? (
              <p className={`${HINT} m-0`}>{t`A sheet label follows the default of its kind. Choose a style per line in the print inbox.`}</p>
            ) : (
              <>
                <div className="flex flex-col gap-1.5">
                  <SelectField label={t`Style`} wideList value={keptStyle} options={styleOptions} onChange={(id) => setKeptStyle(KEPT_STYLES.find((k) => k === id) ?? keptStyle)} />
                </div>
                {keptStyle === "classic" ? (
                  <>
                    <div className="flex flex-col gap-1.5">
                      <SelectField label={t`Content type`} value={classicType} options={classicOptions.contentTypes} onChange={setClassicType} />
                      <span className={HINT}>{t`How many lines sit beside the QR code.`}</span>
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <SelectField label={t`Layout preset`} value={classicPreset} options={classicOptions.presets} onChange={setClassicPreset} />
                      <span className={HINT}>{t`The size of the label and its QR code on the roll.`}</span>
                    </div>
                  </>
                ) : null}
                {preview.directions?.hidden ? null : (
                  <KeptDirectionControl value={keptDirection} onChange={setKeptDirection} directions={preview.directions} towerFixed headingClass={LABEL} />
                )}
              </>
            )
          ) : (
            <ContentTypeSelect app={item.app} medium={medium} value={contentType} onChange={setContentType} dropped={pickWasDropped} />
          )}
          {layout.active && !swatch && !isKept && (
            <LayoutPicker
              orientation={layout.choice.orientation}
              preset={layout.choice.preset}
              onOrientation={layout.setOrientation}
              onPreset={layout.setPreset}
              widthMm={tapeMm}
            />
          )}
          <div className="flex flex-col gap-1.5">
            <span id="copies-l" className="font-bold">{t`Copies`}</span>
            <div className="flex items-center gap-1.5">
              <Button className={STEP} aria-label={t`Fewer copies`} isDisabled={copies <= 1} onPress={() => { setCopiesDraft(null); setCopies(clampCopies(copies - 1)); }}>
                <span aria-hidden="true">−</span>
              </Button>
              <input
                type="number"
                inputMode="numeric"
                min={1}
                max={MAX_COPIES}
                value={copiesDraft ?? copies}
                aria-labelledby="copies-l"
                className="h-11 w-20 rounded-r2 border border-line-strong bg-sunken px-2 text-center text-ink code placeholder:text-ink-3 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
                onFocus={(e) => keepActionsInSight(e.currentTarget)}
                aria-invalid={copiesInvalid || undefined}
                aria-describedby={copiesInvalid || copiesHint ? "copies-hint" : undefined}
                onChange={(e) => {
                  const text = e.target.value;
                  if (!/^\d+$/.test(text.trim()) || Number(text) < 1) return setCopiesDraft(text); // not a number of copies: a draft
                  setCopies(clampCopies(Number(text)));
                  setCopiesDraft(Number(text) > MAX_COPIES ? null : text); // above the most: the most is shown
                }}
                onBlur={() => setCopiesDraft(null)}
              />
              <Button className={STEP} aria-label={t`More copies`} isDisabled={copies >= MAX_COPIES} onPress={() => { setCopiesDraft(null); setCopies(clampCopies(copies + 1)); }}>
                <span aria-hidden="true">+</span>
              </Button>
            </div>
            {copiesInvalid ? (
              <span id="copies-hint" role="alert" className="text-small font-bold text-bad">{t`Enter a whole number from 1 to ${MAX_COPIES}.`}</span>
            ) : (
              copiesHint && <span id="copies-hint" className={HINT}>{copiesHint}</span>
            )}
          </div>
          <div ref={actionsRef} className="flex flex-wrap gap-2">
            {/* A page printer prints through the sheet section; "Print now" is the tape printers' one-label batch. */}
            {!pagePrinter && (
              <Button
                className={PRIMARY_BUTTON}
                isDisabled={!selected || print.isPending || readOnly || rollBlocked || blocked || keptAddressUnknown || copiesInvalid}
                onPress={() =>
                  selected &&
                  print.mutate(
                    { printerKey: selected.id, item: asItem, layout: layoutOptions },
                    // A refusal on the open cover makes the cover a problem at once (#376).
                    { onError: (error) => notePrintError(selected.id, asItem.name, error) },
                  )
                }
              >
                {defaults ? plural(copies, { one: "Print # label", other: "Print # labels" }) : t`Print now`}
              </Button>
            )}
            <Button
              className="press inline-flex h-11 items-center justify-center rounded-r2 border border-line-strong bg-surface px-4 text-small font-bold text-ink hover:bg-sunken data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
              aria-describedby="print-h"
              isDisabled={blocked || keptAddressUnknown || copiesInvalid}
              onPress={() => {
                setAddOutcome(null);
                cart.add(asItem).then(
                  () => setAddOutcome({ ok: true }),
                  (failure: unknown) => setAddOutcome({ ok: false, text: inboxErrorText(failure) }),
                );
              }}
            >
              {t`Add to print inbox`}
            </Button>
          </div>
          {addOutcome?.ok === true && <p role="status" className="m-0 text-small font-bold">{t`Added to the print inbox.`}</p>}
          {addOutcome?.ok === false && <p role="alert" className="m-0 text-small font-bold text-bad">{addOutcome.text}</p>}
          {readOnly && !pagePrinter && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
          {print.isError && (
            <p role="alert" className="text-bad">{errorText(print.error)}</p>
          )}
          {print.isSuccess && selected && (
            <p role="status">
              {t`Sent to ${printerName}.`}{" "}
              {print.data.job_ids[0] && (
                <Link to="/jobs/$jobId" params={{ jobId: print.data.job_ids[0] }} className="text-link underline underline-offset-2">
                  {t`View the job`}
                </Link>
              )}
            </p>
          )}
        </section>

        {pagePrinter && selected && <SheetSection items={[asItem]} printer={selected} addToCart count={copies} onCountChange={setCopies} />}

        {defaults && defaults.sources.length > 0 && !blocked && <LabelSources sources={defaults.sources} note={defaults.note} appName={appName} />}

        <DetailsPanel app={item.app} appName={appName} heading={title} query={details} className={pagePrinter ? "lg:col-span-2" : "lg:col-start-1"} />
      </div>
    </div>
  );
}
