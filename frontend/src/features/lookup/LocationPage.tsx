// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { Button } from "react-aria-components";
import { randomUuid } from "../../api/randomId";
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
import { MAX_ADD_PER_REQUEST } from "../inbox/api";
import { useCart, type CartItem } from "./cart";
import { ItemImage } from "./ItemImage";
import { assetPlace, locationNumbers, pageWindow, splitLocationName } from "./locationFormat";
import { Crumbs, LocationProblemView } from "./LocationProblem";
import { PrintSetupLine } from "./PrintSetupLine";
import {
  BULK_SELECT_LIMIT,
  fetchLocationAssets,
  LOCATION_ASSET_BOUND,
  LOCATION_CHILD_BOUND,
  LOCATION_PAGE_SIZE,
  LOCATION_READ_BOUND,
  locationProblemOf,
  useLocationAssets,
  type LocationAssetsPage,
} from "./useLocationAssets";
import { usePrintSetup, type PrintSetup } from "./usePrintSetup";

const CHECKBOX = "size-[22px] shrink-0 accent-link";
const FOCUS = "focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link";
const BAR_BUTTON = `press inline-flex h-11 items-center justify-center gap-2 rounded-r2 border border-line-strong bg-surface px-4 text-small font-bold text-ink hover:bg-sunken disabled:opacity-60 data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link`;
/**
 * A focused row is never under the sticky bar: the page sets `--loc-bar-bottom` to the bottom edge of the bar, and the
 * browser keeps that much room above whatever it scrolls to (tabbing back up through the list).
 */
const SCROLL_CLEAR = "scroll-mt-[calc(var(--loc-bar-bottom,12rem)+0.75rem)]";

interface Selection {
  /** The page and switch this selection belongs to: another one is another list, and starts empty. */
  view: string;
  ids: ReadonlyMap<string, string>;
  /** Something was selected and the list changed under it: said once, until the next tick. */
  cleared: boolean;
  /** The "Select all N" request that may still replace this selection. Any later choice drops it, so its answer is ignored. */
  awaiting?: symbol;
}

/**
 * What the last press did. `view` is the list it was pressed on, or `null` for the location's own label: a result that
 * arrives after the page or the switch changed is announced as the earlier list's, never as the one on screen.
 */
type Outcome =
  | { kind: "added"; view: string; added: number; already: number }
  | { kind: "add-failed"; view: string; added: number; text: string }
  | { kind: "sent"; view: string | null; printer: string; jobId: string | null }
  | { kind: "print-failed"; view: string | null; text: string };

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
  // Where and how it prints is one setting for the whole page (the label buttons and the selection): it lives here, above
  // the list, so a change of page or switch, or a failed page, leaves it as the person set it.
  const setup = usePrintSetup("snipeit");
  // The key of each line of a press that has not gone through yet. It lives here, not in the part that unmounts when a later
  // page cannot be read, so a retry afterwards is still the same press and the hub stores a line once.
  const pressKeys = useRef(new Map<string, string>());

  if (query.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (query.isError) return <LocationProblemView problem={locationProblemOf(query.error)} code={code} retry={() => void query.refetch()} />;
  return (
    <Loaded
      code={code}
      data={query.data}
      setup={setup}
      pressKeys={pressKeys}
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
  setup: PrintSetup;
  pressKeys: RefObject<Map<string, string>>;
  stale: boolean;
  page: number;
  setPage: (page: number) => void;
  includeSublocations: boolean;
  setIncludeSublocations: (on: boolean) => void;
}

function Loaded({ code, data, setup, pressKeys, stale, page, setPage, includeSublocations, setIncludeSublocations }: LoadedProps) {
  const { t } = useLingui();
  const appName = useAppName()("snipeit");
  const readOnly = useSession().scope === "read";
  const cart = useCart();
  const inboxErrorText = useInboxErrorText();
  const printErrorText = usePrintErrorText();
  const { printer, block, contentType } = setup;
  const layoutOptions = setup.layout.options;
  const print = usePrintMany();

  const { location, items, sublocations, total, truncated } = data;
  const view = `${page}:${includeSublocations}`;
  const [selection, setSelection] = useState<Selection>({ view, ids: new Map(), cleared: false });
  // The state of the last "Select all N" press. A tick or another list ends it: it reads as idle again.
  const [everything, setEverything] = useState<{ request: symbol; state: "loading" | "failed" } | null>(null);
  const allState = everything?.state ?? "idle";
  // Another page or switch is another list: what was ticked is dropped (and said so), so no id the person no longer
  // sees is ever added or printed. Adjusted while rendering, not in an effect, so there is no frame with the old ticks.
  let current = selection;
  if (selection.view !== view) {
    current = { view, ids: new Map(), cleared: selection.ids.size > 0 };
    setSelection(current);
    setEverything(null);
  }

  // One guard for Add and Print: a press while another is sending does nothing. It is a ref, not state, so two presses
  // in the same tick (a double click) cannot both pass before a render has disabled the buttons.
  const sending = useRef(false);
  const [busy, setBusy] = useState<{ kind: "add" | "print"; count: number } | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const begin = (kind: "add" | "print", count: number) => {
    if (sending.current) return false;
    sending.current = true;
    setBusy({ kind, count });
    setOutcome(null);
    return true;
  };
  const end = () => {
    sending.current = false;
    setBusy(null);
  };

  const ids = stale ? new Map<string, string>() : current.ids;
  const shownTicked = items.filter((item) => ids.has(item.id)).length;
  const allShown = items.length > 0 && shownTicked === items.length;
  // Ticks that are not on screen: what "Select all N" took from the other page. They are part of the count, the text names
  // them, and the box clears them with the rest, so nothing is sent that neither a tick nor the text shows.
  const hidden = ids.size - shownTicked;
  const wholeList = total > 0 && ids.size === total;
  const mixed = ids.size > 0 && !wholeList;
  const selectAllBox = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (selectAllBox.current) selectAllBox.current.indeterminate = mixed;
  }, [mixed]);

  // The bar's bottom edge, for the scroll margin of the rows (and the bar's own height can change: a result, a reason).
  const pageRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const bar = barRef.current;
    const root = pageRef.current;
    if (!bar || !root || typeof ResizeObserver === "undefined") return;
    const measure = () => root.style.setProperty("--loc-bar-bottom", `calc(4rem + ${bar.offsetHeight}px)`);
    measure();
    const watcher = new ResizeObserver(measure);
    watcher.observe(bar);
    return () => watcher.disconnect();
  }, []);

  const change = (next: (ids: Map<string, string>) => void) => {
    setOutcome(null);
    setEverything(null);
    const ticked = new Map(current.ids);
    next(ticked);
    setSelection({ view, ids: ticked, cleared: false });
  };
  const tick = (hit: LookupHit, on: boolean) => change((m) => void (on ? m.set(hit.id, hit.name) : m.delete(hit.id)));
  const clearAll = () => change((m) => m.clear());
  const tickShown = (on: boolean) => change((m) => items.forEach((hit) => (on ? m.set(hit.id, hit.name) : m.delete(hit.id))));

  const { from, to, pages } = pageWindow(page, LOCATION_PAGE_SIZE, total);
  const count = ids.size;
  const shown = items.length;
  const size = LOCATION_PAGE_SIZE;
  const assetBound = LOCATION_ASSET_BOUND;
  const childBound = LOCATION_CHILD_BOUND;
  const readBound = LOCATION_READ_BOUND;
  const more = total > items.length;
  // The whole list in one click only up to a bound, and only when the total is what the list really holds.
  const canSelectAll = allShown && more && total <= BULK_SELECT_LIMIT && !truncated;
  // Where there is no such click, a selection is the shown page: say so, so nobody expects it to grow past it.
  const pageOnly = allShown && more && !canSelectAll;

  const selectEverything = () => {
    const request = Symbol("select all");
    setSelection({ ...current, awaiting: request });
    setEverything({ request, state: "loading" });
    fetchLocationAssets(code, { page: 1, size: total, includeSublocations }).then(
      (all) => {
        // Only while the selection is still the one it was pressed on: a row unticked, a selection cleared or another
        // page or switch in the meantime is the newer choice, and the answer must not tick those assets again.
        const ids = new Map(all.items.map((hit) => [hit.id, hit.name]));
        setSelection((now) => (now.awaiting === request ? { view: now.view, ids, cleared: false } : now));
        setEverything((now) => (now?.request === request ? null : now));
      },
      () => setEverything((now) => (now?.request === request ? { request, state: "failed" } : now)),
    );
  };

  const itemOf = (id: string, name: string): CartItem => ({ app: "snipeit", id, name, content_type: contentType, copies: 1 });
  const chosen = [...ids].sort(([a], [b]) => byLabelOrder(a, b));

  const addSelected = () => {
    const started = view;
    const inCart = new Set(cart.items.filter((i) => i.app === "snipeit").map((i) => i.id));
    const fresh = chosen.filter(([id]) => !inCart.has(id));
    const alreadyThere = chosen.length - fresh.length;
    if (!begin("add", fresh.length)) return;
    // The hub takes up to 50 lines in one request, all or none, in the order given. A longer selection goes in requests
    // of 50 one after the other, so the inbox lists it by arrival; a request that fails leaves its lines ticked.
    const addInOrder = async () => {
      const results: ({ id: string } & ({ ok: true } | { ok: false; reason: unknown }))[] = [];
      for (let from = 0; from < fresh.length; from += MAX_ADD_PER_REQUEST) {
        const group = fresh.slice(from, from + MAX_ADD_PER_REQUEST);
        const lines = group.map(([id, name]) => {
          const slot = `${id}|${contentType}`;
          const key = pressKeys.current.get(slot) ?? randomUuid();
          pressKeys.current.set(slot, key);
          return { slot, item: { app: "snipeit" as const, id, name, content_type: contentType, copies: 1, idempotency_key: key } };
        });
        try {
          await cart.addMany(lines.map((l) => l.item));
          lines.forEach((l) => pressKeys.current.delete(l.slot));
          group.forEach(([id]) => results.push({ id, ok: true }));
        } catch (reason) {
          group.forEach(([id]) => results.push({ id, ok: false, reason }));
        }
      }
      return results;
    };
    void addInOrder().then((results) => {
      end();
      const failed = results.flatMap((r) => (r.ok ? [] : [r]));
      const went = new Set(results.flatMap((r) => (r.ok ? [r.id] : [])));
      const done = fresh.length - failed.length;
      // What went in is done with; what failed stays ticked, so a second press does not add the rest twice. Only on the
      // list the press was made on: on another page or switch the ticks are the person's new ones and stay as they are.
      setSelection((prev) => (prev.view === started ? { ...prev, ids: new Map([...prev.ids].filter(([id]) => !went.has(id))) } : prev));
      setOutcome(
        failed.length > 0
          ? { kind: "add-failed", view: started, added: done, text: [...new Set(failed.map((f) => inboxErrorText(f.reason)))].join(" ") }
          : { kind: "added", view: started, added: done, already: alreadyThere },
      );
    });
  };

  const send = (what: "selected" | "label", list: CartItem[], name: string) => {
    if (!printer || !begin("print", list.length)) return;
    const started = what === "selected" ? view : null;
    print.mutateAsync({ printerKey: printer.id, items: list, layout: layoutOptions }).then(
      (accepted) => {
        end();
        setOutcome({ kind: "sent", view: started, printer: printer.name, jobId: accepted.job_ids[0] ?? null });
      },
      (error: unknown) => {
        notePrintError(printer.id, name, error);
        end();
        setOutcome({ kind: "print-failed", view: started, text: printErrorText(error) });
      },
    );
  };
  const printBlocked = readOnly || block !== null || busy !== null;

  const { code: ownCode, title } = splitLocationName(location);
  const { parent, assets: assetCount } = locationNumbers(location);
  const href = safeHref(location.url);
  const headline = (
    <>
      {ownCode ? <span className="font-mono">{ownCode}</span> : null}
      {ownCode ? (title ? ` — ${title}` : "") : location.name}
    </>
  );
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

  const jobLink = (jobId: string | null) =>
    jobId ? (
      <Link to="/jobs/$jobId" params={{ jobId }} className={`font-normal text-link underline underline-offset-2 ${FOCUS}`}>
        {t`View the job`}
      </Link>
    ) : null;
  const inboxLink = (
    <Link to="/inbox" className={`font-normal text-link underline underline-offset-2 ${FOCUS}`}>
      {t`Open the print inbox`}
    </Link>
  );
  // A result for a list that is not the one on screen is said to be that list's.
  const left = outcome !== null && outcome.view !== null && outcome.view !== view;
  const leftNote = t`(from the list you left)`;
  const outcomeLines = (o: Outcome): ReactNode => {
    const printerName = o.kind === "sent" ? o.printer : "";
    switch (o.kind) {
      case "added":
        return (
          <p role="status" className="m-0 text-small font-bold text-ink">
            {o.added > 0
              ? left
                ? t`Added ${o.added} to the print inbox, from the list you left.`
                : t`Added ${o.added} to the print inbox.`
              : left
                ? t`Nothing new for the print inbox, from the list you left.`
                : t`Nothing new for the print inbox.`}{" "}
            {o.already > 0 ? plural(o.already, { one: "# was already in it.", other: "# were already in it." }) : null} {inboxLink}
          </p>
        );
      case "add-failed":
        return (
          <>
            {o.added > 0 ? (
              <p role="status" className="m-0 text-small font-bold text-ink">
                {left ? t`Added ${o.added} to the print inbox, from the list you left.` : t`Added ${o.added} to the print inbox.`} {inboxLink}
              </p>
            ) : null}
            <p role="alert" className="m-0 text-small font-bold text-bad">
              {o.text}
              {left ? ` ${leftNote}` : ""}
            </p>
          </>
        );
      case "sent":
        return (
          <p role="status" className="m-0 text-small font-bold text-ink">
            {left ? t`Sent to ${printerName}, from the list you left.` : t`Sent to ${printerName}.`} {jobLink(o.jobId)}
          </p>
        );
      case "print-failed":
        return (
          <p role="alert" className="m-0 text-small font-bold text-bad">
            {o.text}
            {left ? ` ${leftNote}` : ""}
          </p>
        );
    }
  };

  return (
    <div ref={pageRef} className="flex flex-col gap-6">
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

      {/* The bar is a child of the page column itself: a sticky box only holds while its parent is in view. What a press
          did is said inside it, so it is in sight wherever the list was scrolled to. */}
      <div ref={barRef} className="sticky top-16 z-[5] flex flex-col rounded-r3 border border-line bg-surface">
        <div role="region" aria-label={t`Selection`} className="grid items-center gap-x-2 py-1 pr-2 sm:grid-cols-[auto_minmax(0,1fr)]">
          <span className="flex flex-wrap items-center gap-1">
            <label className="grid size-11 shrink-0 place-items-center">
              <input
                ref={selectAllBox}
                type="checkbox"
                aria-label={t`Select all`}
                checked={allShown}
                disabled={items.length === 0 || stale}
                onChange={() => (allShown || (shownTicked === 0 && hidden > 0) ? clearAll() : tickShown(true))}
                className={`${CHECKBOX} ${FOCUS}`}
              />
            </label>
            <span role="status" className="font-bold tabular-nums">
              {hidden > 0 ? t`${count} of ${total} selected, ${hidden} of them on the other page` : t`${count} of ${total} selected`}
            </span>
            {canSelectAll ? (
              <Button className={`${BAR_BUTTON} border-transparent`} isDisabled={allState === "loading"} onPress={selectEverything}>
                {allState === "loading" ? t`Selecting…` : t`Select all ${total} assets`}
              </Button>
            ) : null}
          </span>
          <div className="flex min-w-0 flex-col sm:items-stretch">
            <PrintSetupLine app="snipeit" setup={setup} readOnly={readOnly} />
            <div className="flex flex-wrap items-center gap-2 px-3 pb-1 pt-1 sm:justify-end">
              <Button className={BAR_BUTTON} isDisabled={count === 0 || busy !== null} onPress={addSelected}>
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
          </div>
        </div>
        <div className="flex flex-col gap-1 px-3 pb-2 empty:hidden">
          {current.cleared && count === 0 ? <p className="m-0 text-small text-ink-2">{t`The selection was cleared because the list changed.`}</p> : null}
          {pageOnly ? <p className="m-0 text-small text-ink-2">{t`A selection covers the assets of this page, up to ${size}. Add or print them, then go to the next page.`}</p> : null}
          {allState === "failed" ? (
            <p role="alert" className="m-0 text-small font-bold text-bad">
              {t`The assets could not be loaded.`}
            </p>
          ) : null}
          {busy !== null ? (
            <p role="status" className="m-0 text-small font-bold text-ink-2">
              {busy.kind === "add"
                ? plural(busy.count, { one: "Adding # to the print inbox…", other: "Adding # to the print inbox…" })
                : plural(busy.count, { one: "Sending # label…", other: "Sending # labels…" })}
            </p>
          ) : null}
          {outcome !== null ? outcomeLines(outcome) : null}
        </div>
      </div>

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
            {t`The list is not complete: the hub reads at most ${assetBound} assets and ${childBound} sub-locations, and makes at most ${readBound} reads of ${appName}, per request.`}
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
        <input type="checkbox" checked={checked} onChange={(event) => onTick(event.target.checked)} aria-label={t`Select ${hit.name} (#${hit.id})`} className={`${CHECKBOX} ${SCROLL_CLEAR} ${FOCUS}`} />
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
