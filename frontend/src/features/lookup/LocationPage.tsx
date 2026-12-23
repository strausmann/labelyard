// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { useSession } from "../../app/session";
import { AssetIcon, CartIcon, ExternalLinkIcon, QrCodeIcon } from "../../shell/icons";
import { useInboxErrorText } from "../inbox/errors";
import { byLabelOrder, type LookupHit } from "../integrations/listApi";
import { notePrintError } from "../printers/coverRefusals";
import { usePrintErrorText } from "../printers/printErrorText";
import { SwitchField } from "../settings/controls";
import { PRIMARY_BUTTON, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { safeHref, useAppName } from "./apps";
import { usePrintMany } from "./api";
import { useCart, type CartItem } from "./cart";
import { ItemImage } from "./ItemImage";
import { assetPlace, locationNumbers, pageWindow, splitLocationName } from "./locationFormat";
import { Crumbs, LocationProblemView } from "./LocationProblem";
import {
  BULK_SELECT_LIMIT,
  fetchLocationAssets,
  LOCATION_ASSET_BOUND,
  LOCATION_CHILD_BOUND,
  LOCATION_PAGE_SIZE,
  locationProblemOf,
  useLocationAssets,
  type LocationAssetsPage,
} from "./useLocationAssets";
import { useUsualPrinter } from "./useUsualPrinter";

const CHECKBOX = "size-[22px] shrink-0 accent-link";
const FOCUS = "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link";
const BAR_BUTTON = `press inline-flex h-11 items-center justify-center gap-2 rounded-r2 border border-line-strong bg-surface px-4 text-small font-bold text-ink hover:bg-sunken disabled:opacity-60 data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link`;

interface Selection {
  /** The page and switch this selection belongs to: another one is another list, and starts empty. */
  view: string;
  ids: ReadonlyMap<string, string>;
  /** Something was selected and the list changed under it: said once, until the next tick. */
  cleared: boolean;
}

/**
 * The page a scanned Snipe-IT location label opens (#236): the location, the assets at it, the sub-locations, and the
 * way to put some or all of the assets on labels. A second scan (another `code`) starts a fresh page.
 */
export function LocationPage({ code }: { code: string }) {
  return <LocationAssets key={code} code={code} />;
}

function LocationAssets({ code }: { code: string }) {
  const { t } = useLingui();
  const [includeSublocations, setIncludeSublocations] = useState(false);
  const [page, setPage] = useState(1);
  const query = useLocationAssets(code, { page, size: LOCATION_PAGE_SIZE, includeSublocations });

  if (query.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (query.isError) return <LocationProblemView problem={locationProblemOf(query.error)} code={code} retry={() => void query.refetch()} />;
  return (
    <Loaded
      code={code}
      data={query.data}
      // The rows on screen are those of an earlier page or switch while the new ones load: they cannot be ticked.
      stale={query.isPlaceholderData}
      page={page}
      setPage={setPage}
      includeSublocations={includeSublocations}
      setIncludeSublocations={setIncludeSublocations}
    />
  );
}

interface LoadedProps {
  code: string;
  data: LocationAssetsPage;
  stale: boolean;
  page: number;
  setPage: (page: number) => void;
  includeSublocations: boolean;
  setIncludeSublocations: (on: boolean) => void;
}

function Loaded({ code, data, stale, page, setPage, includeSublocations, setIncludeSublocations }: LoadedProps) {
  const { t } = useLingui();
  const appName = useAppName()("snipeit");
  const readOnly = useSession().scope === "read";
  const cart = useCart();
  const inboxErrorText = useInboxErrorText();
  const printErrorText = usePrintErrorText();
  const { printer, block, contentType, layout } = useUsualPrinter("snipeit");
  const print = usePrintMany();
  const [printed, setPrinted] = useState<"selected" | "label" | null>(null);

  const { location, items, sublocations, total, truncated } = data;
  const view = `${page}:${includeSublocations}`;
  const [selection, setSelection] = useState<Selection>({ view, ids: new Map(), cleared: false });
  // Another page or switch is another list: what was ticked is dropped (and said so), so no id the person no longer
  // sees is ever added or printed. Adjusted while rendering, not in an effect, so there is no frame with the old ticks.
  let current = selection;
  if (selection.view !== view) {
    current = { view, ids: new Map(), cleared: selection.ids.size > 0 };
    setSelection(current);
  }

  const [added, setAdded] = useState<{ added: number; already: number } | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  // The state of "Select all N" belongs to the list it was pressed on: on another page or switch it reads as idle.
  const [everything, setEverything] = useState<{ view: string; state: "loading" | "failed" } | null>(null);
  const allState = everything?.view === view ? everything.state : "idle";

  const ids = stale ? new Map<string, string>() : current.ids;
  const shownTicked = items.filter((item) => ids.has(item.id)).length;
  const allShown = items.length > 0 && shownTicked === items.length;
  const mixed = shownTicked > 0 && !allShown;
  const selectAllBox = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (selectAllBox.current) selectAllBox.current.indeterminate = mixed;
  }, [mixed]);

  const forgetOutcomes = () => {
    setAdded(null);
    setAddError(null);
    setPrinted(null);
    print.reset();
  };
  const change = (next: (ids: Map<string, string>) => void) => {
    forgetOutcomes();
    setEverything(null);
    const ticked = new Map(current.ids);
    next(ticked);
    setSelection({ view, ids: ticked, cleared: false });
  };
  const tick = (hit: LookupHit, on: boolean) => change((m) => void (on ? m.set(hit.id, hit.name) : m.delete(hit.id)));
  const tickShown = (on: boolean) => change((m) => items.forEach((hit) => (on ? m.set(hit.id, hit.name) : m.delete(hit.id))));

  const { from, to, pages } = pageWindow(page, LOCATION_PAGE_SIZE, total);
  const count = ids.size;
  const shown = items.length;
  const size = LOCATION_PAGE_SIZE;
  const limit = BULK_SELECT_LIMIT;
  const assetBound = LOCATION_ASSET_BOUND;
  const childBound = LOCATION_CHILD_BOUND;
  const more = total > items.length;
  // The whole list in one click only up to a bound, and only when the total is what the list really holds.
  const canSelectAll = allShown && more && total <= limit && !truncated;
  const selectAllCapped = allShown && more && total > limit;

  const selectEverything = () => {
    const started = view;
    setEverything({ view: started, state: "loading" });
    fetchLocationAssets(code, { page: 1, size: total, includeSublocations }).then(
      (all) => {
        // The answer belongs to the list it was asked for. It is stored under that view, so on another page or switch
        // (the check above) it is dropped at the next render and selects nothing there.
        setSelection({ view: started, ids: new Map(all.items.map((hit) => [hit.id, hit.name])), cleared: false });
        setEverything((now) => (now?.view === started ? null : now));
      },
      () => setEverything((now) => (now?.view === started ? { view: started, state: "failed" } : now)),
    );
  };

  const itemOf = (id: string, name: string): CartItem => ({ app: "snipeit", id, name, content_type: contentType, copies: 1 });
  const chosen = [...ids].sort(([a], [b]) => byLabelOrder(a, b));

  const addSelected = () => {
    const inCart = new Set(cart.items.filter((i) => i.app === "snipeit").map((i) => i.id));
    const fresh = chosen.filter(([id]) => !inCart.has(id));
    forgetOutcomes();
    // One after the other: the hub lists the inbox by arrival, so requests in flight together could land in any order.
    const addInOrder = async () => {
      const results: ({ id: string } & ({ ok: true } | { ok: false; reason: unknown }))[] = [];
      for (const [id, name] of fresh) {
        try {
          await cart.add({ app: "snipeit", id, name, content_type: contentType, copies: 1 });
          results.push({ id, ok: true });
        } catch (reason) {
          results.push({ id, ok: false, reason });
        }
      }
      return results;
    };
    void addInOrder().then((results) => {
      const failed = results.flatMap((r) => (r.ok ? [] : [r]));
      const done = fresh.length - failed.length;
      // Only what failed stays ticked, so a second press does not add the rest twice.
      setSelection((prev) => ({ ...prev, ids: new Map([...prev.ids].filter(([id]) => failed.some((f) => f.id === id))) }));
      if (failed.length > 0) {
        setAddError([...new Set(failed.map((f) => inboxErrorText(f.reason)))].join(" "));
        if (done > 0) setAdded({ added: done, already: 0 });
      } else {
        setAdded({ added: done, already: chosen.length - fresh.length });
      }
    });
  };

  const send = (what: "selected" | "label", list: CartItem[], name: string) => {
    if (!printer) return;
    forgetOutcomes();
    setPrinted(what);
    print.mutate({ printerKey: printer.id, items: list, layout }, { onError: (error) => notePrintError(printer.id, name, error) });
  };
  const printBlocked = readOnly || block !== null || print.isPending;
  const hint = readOnly
    ? t`Printing needs a print or admin key.`
    : block === "no-printer"
      ? t`No printer is set up, so labels can only be added to the print inbox.`
      : block === "page-printer"
        ? t`The printer is a page printer: it prints onto sheets from the print inbox, so add the labels there.`
        : block === "roll"
          ? t`The roll in the printer cannot be printed on yet. Choose another printer on an item page.`
          : null;

  const { code: ownCode, title } = splitLocationName(location);
  const { parent, assets: assetCount } = locationNumbers(location);
  const href = safeHref(location.url);
  const headline = (
    <>
      {ownCode ? <span className="font-mono">{ownCode}</span> : null}
      {ownCode ? (title ? ` — ${title}` : "") : location.name}
    </>
  );
  const printerName = printer?.name ?? "";
  const siblings = sublocations.length;
  // Parent, the count of assets here, the link into Snipe-IT: what is known, in that order.
  const facts: ReactNode[] = [
    parent,
    assetCount !== null ? plural(assetCount, { one: "# asset here", other: "# assets here" }) : null,
    href ? (
      <a href={href} target="_blank" rel="noopener noreferrer" className={`inline-flex items-center gap-1 align-bottom text-link underline underline-offset-2 ${FOCUS}`}>
        {t`Open in ${appName}`}
        <ExternalLinkIcon width={16} height={16} />
      </a>
    ) : null,
  ].filter((part) => part !== null && part !== "");

  return (
    <div className="flex flex-col gap-6">
      <Crumbs current={ownCode ?? location.name} />

      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="break-words text-title font-bold [overflow-wrap:anywhere]">{headline}</h1>
            <span className="inline-flex min-h-6 items-center gap-1.5 rounded-full border border-line-strong px-2.5 text-small font-bold text-ink-2">
              <AssetIcon width={14} height={14} />
              <span>{t`Location`}</span>
            </span>
          </div>
          <p className="m-0 text-ink-2">
            {facts.map((fact, index) => (
              <span key={index}>
                {index > 0 ? " · " : null}
                {fact}
              </span>
            ))}
          </p>
        </div>
        <Button className={BAR_BUTTON} isDisabled={printBlocked} onPress={() => send("label", [itemOf(location.id, location.name)], location.name)}>
          <QrCodeIcon width={18} height={18} />
          {t`Print a label for this location`}
        </Button>
      </header>

      {/* The bar is a child of the page column itself: a sticky box only holds while its parent is in view. */}
      <>
        <div
          role="region"
          aria-label={t`Selection`}
          className="sticky top-16 z-[5] flex min-h-13 flex-wrap items-center gap-x-2 gap-y-1 rounded-r3 border border-line bg-surface py-0.5 pr-2"
        >
          <span className="flex items-center gap-1">
            <label className="grid size-11 shrink-0 place-items-center">
              <input
                ref={selectAllBox}
                type="checkbox"
                aria-label={t`Select all`}
                checked={allShown}
                disabled={items.length === 0 || stale}
                onChange={(event) => tickShown(event.target.checked)}
                className={`${CHECKBOX} ${FOCUS}`}
              />
            </label>
            <span role="status" className="font-bold tabular-nums">
              {t`${count} of ${total} selected`}
            </span>
          </span>
          {canSelectAll ? (
            <Button className={`${BAR_BUTTON} border-transparent`} isDisabled={allState === "loading"} onPress={selectEverything}>
              {allState === "loading" ? t`Selecting…` : t`Select all ${total} assets`}
            </Button>
          ) : null}
          <span className="grow" />
          <Button className={BAR_BUTTON} isDisabled={count === 0} onPress={addSelected}>
            <CartIcon width={18} height={18} />
            {t`Add to print inbox`}
          </Button>
          <Button
            className={`${PRIMARY_BUTTON} text-small`}
            isDisabled={count === 0 || printBlocked}
            onPress={() => send("selected", chosen.map(([id, name]) => itemOf(id, name)), location.name)}
          >
            {plural(count, { one: "Print # label", other: "Print # labels" })}
          </Button>
        </div>
        <div className="-mt-4 flex flex-col gap-1 empty:hidden">
          {current.cleared && count === 0 ? <p className="m-0 text-small text-ink-2">{t`The selection was cleared because the list changed.`}</p> : null}
          {selectAllCapped ? <p className="m-0 text-small text-ink-2">{t`Select page by page: a selection covers at most ${limit} assets.`}</p> : null}
          {allState === "failed" ? (
            <p role="alert" className="m-0 text-small font-bold text-bad">
              {t`The assets could not be loaded.`}
            </p>
          ) : null}
          {hint ? <p role="status" className="m-0 text-small text-ink-2">{hint}</p> : null}
          {addError !== null ? (
            <p role="alert" className="m-0 text-small font-bold text-bad">
              {addError}
            </p>
          ) : null}
          {added !== null ? (
            <p role="status" className="m-0 text-small font-bold text-ink">
              {added.added > 0 ? t`Added ${added.added} to the print inbox.` : t`Nothing new for the print inbox.`}{" "}
              {added.already > 0 ? plural(added.already, { one: "# was already in it.", other: "# were already in it." }) : null}{" "}
              <Link to="/inbox" className={`font-normal text-link underline underline-offset-2 ${FOCUS}`}>
                {t`Open the print inbox`}
              </Link>
            </p>
          ) : null}
          {print.isError ? (
            <p role="alert" className="m-0 text-small font-bold text-bad">
              {printErrorText(print.error)}
            </p>
          ) : null}
          {print.isSuccess && printed !== null ? (
            <p role="status" className="m-0 text-small font-bold text-ink">
              {t`Sent to ${printerName}.`}{" "}
              {print.data.job_ids[0] ? (
                <Link to="/jobs/$jobId" params={{ jobId: print.data.job_ids[0] }} className={`font-normal text-link underline underline-offset-2 ${FOCUS}`}>
                  {t`View the job`}
                </Link>
              ) : null}
            </p>
          ) : null}
        </div>
      </>

      <section aria-labelledby="loc-assets-h" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="loc-assets-h" className={SECTION_HEADING}>
            {t`Assets here`}
          </h2>
          {siblings > 0 || includeSublocations ? (
            <SwitchField
              label={t`Include sub-locations`}
              isSelected={includeSublocations}
              onChange={(on) => {
                setIncludeSublocations(on);
                setPage(1);
              }}
            />
          ) : null}
        </div>
        {includeSublocations ? (
          <p className="m-0 text-small text-ink-2">
            {plural(siblings, {
              one: "Includes the assets of # sub-location. Their location is shown after each asset.",
              other: "Includes the assets of # sub-locations. Their location is shown after each asset.",
            })}
          </p>
        ) : null}

        {items.length > 0 ? (
          <ul
            // The rows of the page before are still on screen while the new ones load; they cannot be used meanwhile.
            inert={stale}
            aria-busy={stale}
            className={`m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0 ${stale ? "opacity-60" : ""}`}
          >
            {items.map((hit) => (
              <AssetRow key={hit.id} hit={hit} location={location} checked={ids.has(hit.id)} onTick={(on) => tick(hit, on)} />
            ))}
          </ul>
        ) : (
          <p className="m-0 rounded-r3 border border-line bg-surface p-4 text-ink-2">{t`No assets at this location.`}</p>
        )}

        <p className="m-0 text-small text-ink-2">
          {pages > 1 ? t`${from}–${to} of ${total} shown` : t`${shown} of ${total} shown`}
        </p>
        {pages > 1 ? (
          <div className="flex flex-wrap items-center gap-3">
            <p className="m-0 text-small text-ink-2">{t`Page ${page} of ${pages}. A long list is shown ${size} assets at a time.`}</p>
            <Button className={SECONDARY_BUTTON} isDisabled={page <= 1 || stale} onPress={() => setPage(page - 1)}>
              {t`Previous page`}
            </Button>
            <Button className={SECONDARY_BUTTON} isDisabled={page >= pages || stale} onPress={() => setPage(page + 1)}>
              {t`Next page`}
            </Button>
          </div>
        ) : null}
        {truncated ? (
          <p role="note" className="m-0 text-small text-ink-2">
            {t`The list is not complete: the hub reads at most ${assetBound} assets and ${childBound} sub-locations per request.`}
          </p>
        ) : null}
      </section>

      {siblings > 0 ? (
        <section aria-labelledby="loc-sub-h" className="flex flex-col gap-2 rounded-r3 border border-line bg-surface p-4">
          <h2 id="loc-sub-h" className={SECTION_HEADING}>
            {t`Sub-locations`}
          </h2>
          <ul className="m-0 flex list-none flex-col gap-1 p-0">
            {sublocations.map((sub) => (
              <SubLocation key={sub.id} hit={sub} />
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function AssetRow({ hit, location, checked, onTick }: { hit: LookupHit; location: LookupHit; checked: boolean; onTick: (on: boolean) => void }) {
  const { t } = useLingui();
  // Only the facts that tell two assets apart, picked by key: a person's name never reaches a row, whatever else comes.
  const fact = (key: string) => (hit.facts ?? []).find((f) => f.key === key)?.value ?? null;
  const tag = fact("tag");
  const model = fact("model");
  const status = fact("status");
  const place = assetPlace(hit, location);
  const parts = [
    tag ? <code key="tag" className="text-ink">{tag}</code> : null,
    model ? <span key="model">{model}</span> : null,
    place ? <span key="place" className="font-mono font-semibold text-ink">{place}</span> : null,
  ].filter((p) => p !== null);
  return (
    <li
      className={`grid min-h-16 grid-cols-[44px_44px_minmax(0,1fr)] items-center gap-x-3 gap-y-1 border-b border-line py-2 pr-3 pl-1 last:border-b-0 sm:grid-cols-[44px_44px_minmax(0,1fr)_auto] ${checked ? "bg-info-soft/55" : ""}`}
    >
      <label className="grid size-11 place-items-center">
        <input type="checkbox" checked={checked} onChange={(event) => onTick(event.target.checked)} aria-label={t`Select ${hit.name} (#${hit.id})`} className={`${CHECKBOX} ${FOCUS}`} />
      </label>
      <ItemImage app="snipeit" id={hit.id} size="thumb" edge={44} alt="" present={hit.image} className="border border-line" />
      <span className="flex min-w-0 flex-col">
        <b className="[overflow-wrap:anywhere]">{hit.name}</b>
        {parts.length > 0 ? (
          <span className="text-small text-ink-2 [overflow-wrap:anywhere]">
            {parts.map((part, index) => (
              <span key={index}>
                {index > 0 ? " · " : null}
                {part}
              </span>
            ))}
          </span>
        ) : null}
      </span>
      {status ? <span className="col-start-3 w-fit rounded-full bg-sunken px-2.5 text-small leading-6 font-bold text-ink sm:col-start-4">{status}</span> : null}
    </li>
  );
}

function SubLocation({ hit }: { hit: LookupHit }) {
  const { code, title } = splitLocationName(hit);
  const { assets } = locationNumbers(hit);
  // `loc:<id>` is the id the hub's lookup takes; the page's route takes the number.
  const id = hit.id.replace(/^loc:/, "");
  return (
    <li>
      <Link to="/loc/$id" params={{ id }} className={`inline-flex min-h-11 flex-wrap items-center gap-x-1 text-link underline underline-offset-2 ${FOCUS}`}>
        {code ? <span className="font-mono font-semibold">{code}</span> : null}
        <span className="font-bold">
          {code ? (title ? ` — ${title}` : "") : title}
          {assets !== null ? ` · ${plural(assets, { one: "# asset", other: "# assets" })}` : ""}
        </span>
      </Link>
    </li>
  );
}
