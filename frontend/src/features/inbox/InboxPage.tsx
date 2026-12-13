// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { Button } from "react-aria-components";
import { useSession } from "../../app/session";
import { FIELD, PRIMARY_BUTTON } from "../../shell/SignIn";
import { LayoutPicker } from "../layout/LayoutPicker";
import { tapeMmOfStatus, useLabelLayout, type LayoutOptions } from "../layout/ql";
import { tapeWidthOf } from "../printers/model";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { notePrintError } from "../printers/coverRefusals";
import { HINT } from "../settings/controls";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { cartContentTypesFor, isSpoolLabel, useAppName, useContentTypeLabel } from "../lookup/apps";
import { BatchStatusError, MAX_COPIES, TakeOutError, useCart, type BatchRead, type CartItem, type ContentType } from "../lookup/cart";
import { useInbox } from "./api";
import { useInboxErrorText } from "./errors";
import { MigrationNote } from "./MigrationNote";
import { distinctPreviews, itemKey } from "./cartPreviews";
import { ItemPreview } from "../lookup/ItemPreview";
import { useInboxCheck, type RenderCheckResult } from "./useInboxCheck";
import { usePrintErrorText } from "../printers/printErrorText";
import { unsupportedRoll } from "../printers/roll";
import { PrinterPicker, usePrinterChoice } from "../lookup/PrinterPicker";
import { SheetSection } from "../sheets/print/SheetSection";

const cartApi = getRouteApi("/inbox");

/** One preview per content type: the labels of one type look alike, so the batch is shown by its different layouts. */
function CartPreviews({ items, tapeMm, layout, assumedFor }: { items: CartItem[]; tapeMm: number; layout: LayoutOptions | undefined; assumedFor?: string }) {
  const { t } = useLingui();
  const { shown, hiddenTypes } = distinctPreviews(items);
  return (
    <div className="flex flex-col gap-4">
      <h3 className="font-bold">{t`Preview`}</h3>
      {shown.map((item) => (
        <ItemPreview key={item.content_type} item={item} tapeMm={tapeMm} layout={layout} />
      ))}
      {assumedFor !== undefined && <p className="text-small text-ink-2">{t`${assumedFor} reports no tape: previews are drawn for ${tapeMm} mm tape.`}</p>}
      {hiddenTypes > 0 && <p className="text-small text-ink-2">{plural(hiddenTypes, { one: "# more layout is not shown.", other: "# more layouts are not shown." })}</p>}
    </div>
  );
}

/** What is wrong with one item, in words; the server's English sentence is only the last resort. */
function useFlagText(): (result: RenderCheckResult) => string {
  const { t } = useLingui();
  return (result) => {
    switch (result.error_code) {
      case "qr_payload_too_long": {
        const length = Number(result.error_detail?.length);
        const max = Number(result.error_detail?.max_bytes);
        return Number.isFinite(length) && Number.isFinite(max)
          ? t`The QR code does not fit this tape: ${length} of at most ${max} bytes.`
          : t`The QR code does not fit this tape.`;
      }
      case "content_type_data_mismatch":
        return t`This item has no data for this layout.`;
      case "unsupported_tape": {
        // #346: a DK width only the spool label has; the other layouts follow with #258.
        const tapeMm = Number(result.error_detail?.tape_mm);
        if (result.error_detail?.spool_label_only === true && Number.isFinite(tapeMm)) {
          return t`Only the spool label prints on ${tapeMm} mm tape. Remove this label or load 62 mm tape.`;
        }
        return result.error_message ?? t`This label cannot be drawn.`;
      }
      case "render_failed":
        return t`The label could not be drawn for this tape.`;
      case "integration_item_not_found":
        return t`This item no longer exists in its app.`;
      case "integration_not_configured":
        return t`The app of this item is not set up.`;
      case "integration_unknown_app":
        return t`The app of this item is not known.`;
      case "integration_lookup_failed":
        return t`The app of this item did not answer.`;
      default:
        return result.error_message ?? t`This label cannot be drawn.`;
    }
  };
}

/**
 * The copies of one line. What the user types stays on screen while the change is on its way and when the server
 * answers 409 (another device changed the line first): the inbox is read again, the typed number is not thrown away.
 */
function CopiesInput({ item, label, onChange, onError }: { item: CartItem; label: string; onChange: (copies: number) => Promise<void>; onError: (error: unknown) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  // Changes go one after the other: a second change must see the version the first one produced.
  const queue = useRef<Promise<void>>(Promise.resolve());
  return (
    <input
      type="number"
      inputMode="numeric"
      min={1}
      max={MAX_COPIES}
      value={draft ?? item.copies}
      aria-label={label}
      className={`${FIELD} code w-20`}
      onChange={(e) => {
        const value = e.target.value;
        setDraft(value);
        queue.current = queue.current.then(() => onChange(Number(value))).catch(onError);
      }}
      onBlur={() => setDraft(null)}
    />
  );
}

type Outcome = { kind: "sent"; labels: number; printer: string; batch: BatchRead | null; takeOutFailed: boolean } | { kind: "failed"; error: unknown };

/** The print inbox: everything collected from item views, printed as ONE batch (ADR 0046). */
export function InboxPage() {
  const { t } = useLingui();
  const appName = useAppName();
  const contentLabel = useContentTypeLabel();
  const errorText = usePrintErrorText();
  // A read key fills the cart but may not print it: say so before the press, not with a 403 after it.
  const readOnly = useSession().scope === "read";
  const cart = useCart();
  const inboxErrorText = useInboxErrorText();
  // A change of the inbox that the hub refused, in words; the page shows the real state again after the reload.
  const [actionError, setActionError] = useState<string | null>(null);
  const [sheetTakeOutFailed, setSheetTakeOutFailed] = useState(false);
  const act = (work: Promise<void>) => {
    setActionError(null);
    work.catch((failure: unknown) => setActionError(inboxErrorText(failure)));
  };
  // Lines that are not integration items (a manual label, an image) are kept but not printable here yet.
  const otherLines = Math.max(0, (useInbox().data?.items.length ?? 0) - cart.items.length);
  const printers = usePrinters();
  const enabled = (printers.data ?? []).filter((x) => x.enabled);
  const statuses = usePrinterStatuses(enabled);
  const { usable, selected, choose } = usePrinterChoice(printers.data, statuses);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // `/inbox?sheet=<code>` (the link from a sheet's page) preselects that sheet in the sheet section.
  const { sheet: linkedSheet, tray: linkedTray } = cartApi.useSearch();
  // The inbox empties when the hub accepts a sheet print, or queues all of it before a partial failure; the section
  // stays to show where the labels went (the result, or the partial-result note with the links to the queued jobs).
  const [sheetPrinted, setSheetPrinted] = useState(false);
  const pagePrinter = selected?.backend === "ipp";
  const status = usePrinterStatus(selected?.id ?? "", !!selected && !pagePrinter);
  const tapeMm = tapeMmOfStatus(selected ? status.data : null);
  const rollBlocked = !pagePrinter && unsupportedRoll(selected ? status.data : undefined) !== null;
  const layout = useLabelLayout(selected, tapeMm);
  // The layouts each line offers follow the chosen printer and its tape (#503); unknown while no tape is reported.
  const medium = { backend: selected?.backend, tapeMm: selected && (pagePrinter || typeof status.data?.tape_width_mm === "number") ? tapeMm : undefined };
  // A check needs a tape the printer reported; the 12 mm fallback of `tapeMmOfStatus` would flag items against a guess.
  const tapeKnown = !!selected && !pagePrinter && (typeof status.data?.tape_width_mm === "number" || !!status.data?.tape_loaded);
  const check = useInboxCheck(cart.items, tapeKnown ? tapeMm : null, layout.active ? layout.options : undefined);
  const flagText = useFlagText();
  const failing = cart.items.filter((i) => check.flags.get(itemKey(i))?.ok === false);
  const labels = cart.items.reduce((sum, i) => sum + i.copies, 0);
  const allSpoolLabels = cart.items.length > 0 && cart.items.every((i) => isSpoolLabel(i.content_type));

  const send = async () => {
    if (!selected) return;
    const count = labels;
    setBusy(true);
    try {
      const batch = await cart.print(selected.id, layout.options);
      setOutcome({ kind: "sent", labels: count, printer: selected.name, batch, takeOutFailed: false });
    } catch (error) {
      // A refusal on the open cover makes the cover a problem at once (#376); one item names its label.
      notePrintError(selected.id, cart.items.length === 1 ? (cart.items[0]?.name ?? "") : "", error);
      // The labels are queued even though their status could not be read.
      setOutcome(
        error instanceof TakeOutError
          ? { kind: "sent", labels: count, printer: selected.name, batch: error.batch, takeOutFailed: true }
          : error instanceof BatchStatusError
            ? { kind: "sent", labels: count, printer: selected.name, batch: null, takeOutFailed: false }
            : { kind: "failed", error },
      );
    } finally {
      setBusy(false);
    }
  };

  const sent = outcome?.kind === "sent" ? outcome : null;
  const sentLabels = sent?.labels ?? 0;
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-title font-bold">{t`Print inbox`}</h1>

      <MigrationNote />

      {sent && (
        <p role="status" className={`${PANEL}`}>
          {plural(sentLabels, { one: "# label sent to", other: "# labels sent to" })} {sent.printer}.{" "}
          <Link to="/jobs" className="text-link underline underline-offset-2">
            {t`See the jobs`}
          </Link>
        </p>
      )}

      {(sent?.takeOutFailed === true || sheetTakeOutFailed) && (
        <p role="alert" className={`${PANEL} m-0 font-bold text-bad`}>
          {t`Printed — the lines could not be taken out of the print inbox; remove them by hand.`}
        </p>
      )}
      {actionError !== null && <p role="alert" className={`${PANEL} m-0 font-bold text-bad`}>{actionError}</p>}

      {cart.items.length === 0 && (!sheetPrinted || !pagePrinter) && (
        <>
          <p className="text-ink-2">{t`The print inbox is empty.`}</p>
          {linkedSheet && (
            <p className="text-ink-2">{t`Add items to print onto ${linkedSheet}.`}</p>
          )}
        </>
      )}

      {(cart.items.length > 0 || sheetPrinted) && (
        <div className="flex flex-col gap-6">
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_28rem] xl:items-start">
          {cart.items.length > 0 && <ul aria-label={t`Print inbox`} className="flex flex-col gap-2">
            {cart.items.map((item) => {
              const itemName = item.name;
              const flag = check.flags.get(itemKey(item));
              const flagged = flag && !flag.ok ? flag : null;
              const flagId = `cart-flag-${item.app}-${item.id}`;
              return (
              <li key={`${item.app}:${item.id}`} aria-describedby={flagged ? flagId : undefined} className="grid gap-3 rounded-r3 border border-line bg-surface p-4 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto] sm:items-center xl:grid-cols-[minmax(0,1fr)_auto_auto] 2xl:grid-cols-[minmax(0,1fr)_auto_auto_auto]">
                <span className="flex min-w-0 flex-col xl:col-span-3 2xl:col-span-1">
                  <Link
                    to="/lookup/$app/$id"
                    params={{ app: item.app, id: item.id }}
                    className="truncate font-bold text-link underline underline-offset-2"
                  >
                    {item.name}
                  </Link>
                  <span className="text-small text-ink-2">
                    {appName(item.app)} · <code className="break-all text-ink">{item.id}</code>
                  </span>
                  {flagged && <span id={flagId} className="mt-1 text-small text-bad">{flagText(flagged)}</span>}
                </span>
                <label className="flex items-center gap-2 text-small">
                  <span>{t`Layout`}</span>
                  <select
                    value={item.content_type}
                    aria-label={t`Layout of ${itemName}`}
                    className={`${FIELD} min-w-0 flex-1 2xl:min-w-56`}
                    onChange={(e) => act(cart.setContentType(item, e.target.value as ContentType))}
                  >
                    {cartContentTypesFor(item.app, item.content_type, medium).map((c) => (
                      <option key={c} value={c}>
                        {contentLabel(c)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2 text-small">
                  <span>{t`Copies`}</span>
                  <CopiesInput item={item} label={t`Copies of ${itemName}`} onChange={(copies) => cart.setCopies(item, copies)} onError={(failure) => setActionError(inboxErrorText(failure))} />
                </label>
                <Button className={SECONDARY_BUTTON} aria-label={t`Remove ${itemName}`} onPress={() => act(cart.remove(item))}>
                  {t`Remove`}
                </Button>
              </li>
              );
            })}
          </ul>}

          <section aria-labelledby="inbox-print-h" className={`${PANEL} flex flex-col gap-4 xl:order-2`}>
            <h2 id="inbox-print-h" className="text-section font-bold">{t`Print`}</h2>
            <PrinterPicker printers={usable} value={selected?.id ?? null} onChange={choose} loading={printers.isPending} statuses={statuses} />
            {/* A cart of spool labels only has nothing to turn or arrange (#346). */}
            {layout.active && !allSpoolLabels && (
              <LayoutPicker
                orientation={layout.choice.orientation}
                preset={layout.choice.preset}
                onOrientation={layout.setOrientation}
                onPreset={layout.setPreset}
                widthMm={tapeMm}
              />
            )}
            {/* Every tape printer shows what its labels will look like, a P-touch too (#383); a page printer has its sheet. */}
            {selected && !pagePrinter && cart.items.length > 0 && (
              <CartPreviews items={cart.items} tapeMm={tapeMm} layout={layout.options} assumedFor={status.isSuccess && tapeWidthOf(status.data) === null ? selected.name : undefined} />
            )}
            {failing.length > 0 && (
              <p role="status" className="m-0 font-bold text-bad">
                {plural(failing.length, { one: "# item will not print.", other: "# items will not print." })}
              </p>
            )}
            {check.isError && <p className={`${HINT} m-0`}>{t`Could not check the items; the print still checks them.`}</p>}
            <div className="flex flex-wrap gap-2">
              {/* A page printer prints through the sheet section below. */}
              {/* An emptied cart (a sheet print took everything out) leaves nothing to send. */}
              {!pagePrinter && cart.items.length > 0 && (
                <Button className={PRIMARY_BUTTON} isDisabled={!selected || busy || readOnly || rollBlocked} onPress={() => void send()}>
                  {plural(labels, { one: "Print # label", other: "Print # labels" })}
                </Button>
              )}
              {cart.items.length > 0 && (
                <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={() => act(cart.clear())}>
                  {t`Empty the print inbox`}
                </Button>
              )}
            </div>
            {readOnly && !pagePrinter && cart.items.length > 0 && <p className={`${HINT} m-0`}>{t`Printing needs a print or admin key.`}</p>}
            {outcome?.kind === "failed" && <p role="alert" className="text-bad">{errorText(outcome.error)}</p>}
          </section>
        </div>

          {otherLines > 0 && (
            <p className={`${HINT} m-0`}>
              {plural(otherLines, { one: "# other line is not printable onto sheets yet.", other: "# other lines are not printable onto sheets yet." })}
            </p>
          )}

          {/* Full width below the cart and the Print panel: the printer picker always comes first. */}
          {pagePrinter && selected && (
            <SheetSection
              items={cart.items}
              printer={selected}
              preselectedSheet={linkedSheet}
              preselectedTray={linkedTray}
              onQueued={(queued) => {
                cart.removeItems(queued).catch(() => setSheetTakeOutFailed(true));
                setSheetPrinted(true);
              }}
              onAccepted={(submitted) => {
                cart.removeItems(submitted).catch(() => setSheetTakeOutFailed(true));
                setSheetPrinted(true);
              }}
            />
          )}
        </div>
      )}
    </div>
  );
}
