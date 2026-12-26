// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg, plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import { Trans, useLingui as useMacroLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { ExternalLinkIcon } from "../../shell/icons";
import { FIELD } from "../../shell/SignIn";
import { tapeMmOfStatus, useDebounced, useLabelLayout } from "../layout/ql";
import { usePrinters, usePrinterStatus, usePrinterStatuses } from "../printers/api";
import { tapeWidthOf } from "../printers/model";
import { contentTypesFor, defaultContentTypeFor, isSpoolLabel, safeHref, useAppName, useContentTypeLabel, useUsesServerDefaults } from "../lookup/apps";
import { useInboxErrorText } from "../inbox/errors";
import { shownId } from "../lookup/shownId";
import { useKindWord } from "./SearchHitRow";
import { clampCopies, MAX_COPIES, useCart, type ContentType, type LookupApp } from "../lookup/cart";
import { ItemPreview } from "../lookup/ItemPreview";
import { PrinterPicker, usePrinterChoice } from "../lookup/PrinterPicker";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { useIsAdmin } from "./api";
import { byLabelOrder, distinctItems, isLowerBound, swatchBackground, useItemList, type LookupHit } from "./listApi";

/** Typing settles for this long before the list asks again. */
export const FILTER_DEBOUNCE_MS = 300;

const HEADING = { snipeit: msg`All items`, grocy: msg`All items`, spoolman: msg`All spools`, kept: msg`All items` };
/** The list's own field narrows this list: it asks the hub for the items matching the words (`q`, every word must match). The field above the list searches the integration for hits to open or add one by one. */
const FILTER_LABEL = {
  snipeit: msg`Filter this list`,
  grocy: msg`Filter this list`,
  spoolman: msg`Filter this list`,
  kept: msg`Filter this list`,
};
const FILTER_HINT = {
  snipeit: msg`Every word must match.`,
  grocy: msg`Every word must match.`,
  spoolman: msg`Every word must match: vendor, filament, material, location or lot. A number is a spool ID, 41-50 a range of IDs.`,
  kept: msg`Every word must match: name, brand, serial number, place or alias. A short ID such as 7KQ-4MZ finds that item.`,
};

const CHECKBOX = "size-5 shrink-0 accent-accent";

/** The words for `app`; an app this build does not know (only `/info` names it) gets the generic ones. */
const wordsFor = <T,>(table: Record<"snipeit" | "grocy" | "spoolman" | "kept", T>, app: string): T => (table as Partial<Record<string, T>>)[app] ?? table.snipeit;

export interface ItemListProps {
  app: LookupApp;
  /** The `q` of the address: it fills the filter, and what is typed there is written back to it. */
  q?: string | undefined;
  onQuery?: (q: string | undefined) => void;
  /** An exact match of this integration stood apart in the search that led here: the count can hold it too. */
  exact?: boolean;
  /** "Show all" of the search field above: take this text and go to the list. `n` counts the presses. */
  jump?: { text: string; n: number } | undefined;
}

/**
 * The integration's items, newest first, filtered as you type, with checkboxes to put several into the cart at
 * once (#242, #383). The selection survives a new filter, so "bambu", pick three, "elegoo", pick two, add all five.
 */
export function ItemList({ app, q, onQuery, exact = false, jump }: ItemListProps) {
  const { t } = useMacroLingui();
  const { _ } = useLingui();
  const id = useId();
  const appName = useAppName()(app);
  const admin = useIsAdmin();
  const cart = useCart();
  const [filter, setFilter] = useState(q ?? "");
  const query = useDebounced(filter.trim(), FILTER_DEBOUNCE_MS);
  const list = useItemList(app, query);
  // Counts the arrivals with a text (the address brought one, or "Show all" above): each moves the focus and the view here.
  const [arrival, setArrival] = useState(q ? 1 : 0);
  // `own` is what this list itself wrote to the address last; anything else there came from outside (a link, back and
  // forward), and the box follows it. (React's pattern for state that follows an input: set it while rendering.)
  const [address, setAddress] = useState({ seen: q, own: q });
  if (address.seen !== q) {
    setAddress({ seen: q, own: q });
    if (address.own !== q) {
      setFilter(q ?? "");
      if (q) setArrival(arrival + 1);
    }
  }
  const [seenJump, setSeenJump] = useState(jump?.n ?? 0);
  if (jump && jump.n !== seenJump) {
    setSeenJump(jump.n);
    setFilter(jump.text);
    setArrival(arrival + 1);
  }
  useEffect(() => {
    const typed = filter.trim() === "" ? undefined : filter.trim();
    if (typed === q) return;
    // The address changes once the typing rests, like the list itself.
    const timer = setTimeout(() => {
      setAddress((current) => ({ ...current, own: typed }));
      onQuery?.(typed);
    }, FILTER_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [filter, q, onQuery]);

  const section = useRef<HTMLElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (arrival === 0) return;
    // A desktop goes on in the filter; on a phone that would open the keyboard over the matches, so the heading takes it.
    const desktop = window.matchMedia?.("(pointer: fine)").matches ?? true;
    (desktop ? field.current : heading.current)?.focus({ preventScroll: true });
  }, [arrival]);
  // The list is below the search field: bring it into view once its matches are there (before that the page is too short).
  const scrolled = useRef(0);
  const ready = query === filter.trim() && !list.isPending && !list.isPlaceholderData;
  useEffect(() => {
    if (arrival === scrolled.current || !ready) return;
    scrolled.current = arrival;
    section.current?.scrollIntoView?.({ block: "start" });
  }, [arrival, ready]);
  const [selected, setSelected] = useState<ReadonlyMap<string, string>>(new Map());
  const [added, setAdded] = useState<{ added: number; already: number } | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const errorText = useInboxErrorText();
  // The printer picked here, remembered like in the cart and the item view (#491): the preview, the layouts and the
  // labels added follow it, and the cart opens on the same one.
  const printers = usePrinters();
  const statuses = usePrinterStatuses((printers.data ?? []).filter((p) => p.enabled));
  const { usable, selected: printer, choose } = usePrinterChoice(printers.data, statuses);
  const pagePrinter = printer?.backend === "ipp";
  const status = usePrinterStatus(printer?.id ?? "", !!printer && !pagePrinter);
  const tapeMm = tapeMmOfStatus(printer ? status.data : null);
  // The printer answered and named no tape: the 12 mm of `tapeMmOfStatus` is a guess, and the preview says so.
  const tapeAssumed = !!printer && !pagePrinter && status.isSuccess && tapeWidthOf(status.data) === null;
  const layout = useLabelLayout(printer, tapeMm);
  // What the added labels carry, as the item view picks it for one item (#383); the cart can change each line. Until
  // the user picks one, it follows the printer and tape like the item view (the spool label on a QL with a DK width).
  const [chosen, setContentType] = useState<ContentType | null>(null);
  const medium = { backend: printer?.backend, tapeMm };
  const startType = defaultContentTypeFor(app, medium);
  // A pick the tape no longer carries (Tower after a change to 12 mm tape) falls back to the start layout, as in the item
  // view, so the field, the preview and the labels added to the cart agree (#493).
  const pickWasDropped = chosen !== null && !contentTypesFor(app, medium).includes(chosen);
  const contentType = chosen !== null && !pickWasDropped ? chosen : startType;
  // The field holds what is typed (it may be empty for a moment); the labels get the clamped number.
  // An app whose items the hub prints in the format of their kind (Kept) starts with the layout and the copies left to
  // it: the field stays empty until a person types a number, and the layout is "default" until one is picked.
  const serverDefaults = useUsesServerDefaults()(app);
  const [copiesText, setCopiesText] = useState(serverDefaults ? "" : "1");
  const copies = clampCopies(Number(copiesText) || 1);
  const ownCopies = !serverDefaults || copiesText.trim() !== "";
  const ownLayout = !serverDefaults || chosen !== null;
  const contentLabel = useContentTypeLabel();
  const selectAll = useRef<HTMLInputElement>(null);

  const pages = list.data?.pages ?? [];
  const items = distinctItems(pages);
  // The newest page's count: an app that does not count (Kept) raises it with every page read.
  const total = pages[pages.length - 1]?.total ?? 0;
  const atLeast = isLowerBound(app, list.hasNextPage);
  const truncated = pages.some((p) => p.truncated);
  const shownSelected = items.filter((item) => selected.has(item.id)).length;
  // A row links to its item in the app only with a public web address (#243); without any, an admin is told where to set it.
  const anyLink = items.some((item) => safeHref(item.url) !== null);
  const allShown = items.length > 0 && shownSelected === items.length;

  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = shownSelected > 0 && !allShown;
  }, [shownSelected, allShown]);

  const toggle = (item: LookupHit, on: boolean) =>
    setSelected((current) => {
      const next = new Map(current);
      if (on) next.set(item.id, item.name);
      else next.delete(item.id);
      return next;
    });

  const toggleShown = (on: boolean) =>
    setSelected((current) => {
      const next = new Map(current);
      for (const item of items) {
        if (on) next.set(item.id, item.name);
        else next.delete(item.id);
      }
      return next;
    });

  const addSelected = () => {
    const inCart = new Set(cart.items.filter((i) => i.app === app).map((i) => i.id));
    const ids = [...selected.keys()].sort(byLabelOrder);
    const fresh = ids.filter((itemId) => !inCart.has(itemId));
    setAddError(null);
    // One after the other: the hub lists the inbox by arrival, so requests in flight together could land in any order.
    const addInOrder = async () => {
      const results: PromiseSettledResult<void>[] = [];
      for (const itemId of fresh) {
        try {
          await cart.add({
            app,
            id: itemId,
            name: selected.get(itemId)!,
            ...(ownLayout ? { content_type: contentType } : {}),
            ...(ownCopies ? { copies } : {}),
          });
          results.push({ status: "fulfilled", value: undefined });
        } catch (reason) {
          results.push({ status: "rejected", reason });
        }
      }
      return results;
    };
    void addInOrder().then((results) => {
      // Only what failed stays selected, so a second press does not add the rest twice; the rest, items that were
      // already in the inbox included, is done with.
      const failed = results.flatMap((r, i) => (r.status === "rejected" ? [{ id: fresh[i]!, reason: r.reason as unknown }] : []));
      const done = fresh.length - failed.length;
      setSelected((prev) => new Map([...prev].filter(([key]) => failed.some((f) => f.id === key))));
      if (failed.length > 0) {
        // Every distinct reason, not just the first: a full inbox and a refused key need different answers.
        setAddError([...new Set(failed.map((f) => errorText(f.reason)))].join(" "));
        setAdded(done > 0 ? { added: done, already: 0 } : null);
      } else {
        setAdded({ added: done, already: ids.length - fresh.length });
      }
    });
  };

  const count = selected.size;
  // The preview draws the first chosen spool (in label order), else the first one listed.
  const firstChosen = [...selected.keys()].sort(byLabelOrder)[0];
  const sample = firstChosen !== undefined ? { id: firstChosen, name: selected.get(firstChosen)! } : items[0];

  return (
    <section ref={section} aria-labelledby={`${id}-h`} className={`${PANEL} flex scroll-mt-20 flex-col gap-4`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 ref={heading} id={`${id}-h`} tabIndex={-1} className={`${SECTION_HEADING} outline-none`}>{_(wordsFor(HEADING, app))}</h2>
        {list.data ? (
          <span className="text-small text-ink-2 tabular-nums">
            {query === ""
              ? atLeast
                ? t`${total}+ in all`
                : t`${total} in all`
              : atLeast
                ? t`${total}+ matches`
                : plural(total, { one: "# match", other: "# matches" })}
          </span>
        ) : null}
      </div>
      {exact && q !== undefined && filter.trim() === q ? <p className="text-small text-ink-2">{t`This list can include the exact match, which the search showed apart.`}</p> : null}

      <div className="flex flex-col gap-2">
        <input
          ref={field}
          type="search"
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value);
            setAdded(null);
          }}
          aria-label={_(wordsFor(FILTER_LABEL, app))}
          aria-describedby={`${id}-hint`}
          placeholder={_(wordsFor(FILTER_LABEL, app))}
          enterKeyHint="search"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className={`${FIELD} focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link`}
        />
        <p id={`${id}-hint`} className="text-small text-ink-2">{_(wordsFor(FILTER_HINT, app))}</p>
      </div>

      <PrinterPicker printers={usable} value={printer?.id ?? null} onChange={choose} loading={printers.isPending} statuses={statuses} />

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <label className="flex min-h-11 items-center gap-3">
          <input
            ref={selectAll}
            type="checkbox"
            checked={allShown}
            disabled={items.length === 0}
            onChange={(event) => toggleShown(event.target.checked)}
            className={CHECKBOX}
          />
          <span>{t`Select all shown (${items.length})`}</span>
        </label>
        <span className="flex-1" />
        <label className="flex items-center gap-2 text-small">
          <span className="font-bold">{t`Layout`}</span>
          <select
            value={ownLayout ? contentType : ""}
            onChange={(event) => setContentType(event.target.value === "" ? null : (event.target.value as ContentType))}
            className={`${FIELD} min-w-0 sm:min-w-56`}
          >
            {serverDefaults && <option value="">{t`As ${appName} prints it`}</option>}
            {contentTypesFor(app, medium).map((c) => (
              <option key={c} value={c}>
                {contentLabel(c)}
              </option>
            ))}
          </select>
        </label>
        {pickWasDropped && <span role="status" className="text-small text-ink-2">{t`This tape does not carry that layout; the label uses ${contentLabel(contentType)} instead.`}</span>}
        <label className="flex items-center gap-2 text-small">
          <span className="font-bold">{t`Copies`}</span>
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={MAX_COPIES}
            value={copiesText}
            placeholder={serverDefaults ? t`Default` : undefined}
            onChange={(event) => setCopiesText(event.target.value)}
            onBlur={() => !(serverDefaults && copiesText.trim() === "") && setCopiesText(String(copies))}
            // Wide enough for the word an empty field shows: a minimum, because the field's own `w-full` beats a width.
            className={`${FIELD} code w-20 ${serverDefaults ? "min-w-36" : ""}`}
          />
        </label>
        {count > 0 ? (
          <Button onPress={() => setSelected(new Map())} className={SECONDARY_BUTTON}>
            {t`Clear selection`}
          </Button>
        ) : null}
        <Button onPress={addSelected} isDisabled={count === 0} className={PRIMARY_BUTTON}>
          {count === 0 ? t`Add to print inbox` : t`Add ${count} to the print inbox`}
        </Button>
      </div>

      {addError !== null && <p role="alert" className="m-0 font-bold text-bad">{addError}</p>}
      <p role="status" className="min-h-5 text-small text-ink">
        {added !== null ? (
          <>
            {added.added > 0
              ? t`Added ${added.added} to the print inbox.`
              : t`Nothing new for the print inbox.`}{" "}
            {added.already > 0 ? plural(added.already, { one: "# was already in it.", other: "# were already in it." }) : null}{" "}
            <Link to="/inbox" className="text-link underline underline-offset-2">
              {t`Open the print inbox`}
            </Link>
          </>
        ) : count > 0 ? (
          t`${count} selected`
        ) : null}
      </p>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start">
        <aside aria-labelledby={`${id}-preview`} className="flex flex-col gap-2 rounded-r3 border border-line p-3 lg:sticky lg:top-20 lg:order-2">
          <h3 id={`${id}-preview`} className="font-bold">{t`Preview`}</h3>
          {pagePrinter ? (
            <p className="text-small text-ink-2">{t`On a page printer the print inbox places these labels on a sheet and shows the cells there.`}</p>
          ) : sample ? (
            <>
              <ItemPreview
                item={{ app, id: sample.id, name: sample.name, ...(ownLayout ? { content_type: contentType } : {}) }}
                tapeMm={tapeMm}
                layout={isSpoolLabel(contentType) ? undefined : layout.options}
              />
              <p className="text-small text-ink-2">
                {printer
                  ? tapeAssumed
                    ? t`${printer.name} reports no tape: drawn for ${tapeMm} mm tape.`
                    : t`For ${printer.name}, ${tapeMm} mm tape.`
                  : t`No printer chosen yet: drawn for ${tapeMm} mm tape.`}
              </p>
            </>
          ) : (
            <p className="text-small text-ink-2">{t`Nothing to show yet.`}</p>
          )}
        </aside>
        <div className="flex min-w-0 flex-col gap-3 lg:order-1">
          {list.isPending ? <p className="text-ink-2">{t`Loading…`}</p> : null}
          {list.isError ? <p className="text-ink-2">{t`The list could not be loaded.`}</p> : null}
          {list.data && items.length === 0 ? (
            <p className="text-ink-2">{query === "" ? t`Nothing here yet.` : t`Nothing matches.`}</p>
          ) : null}

          {items.length > 0 && anyLink ? (
            <p className="m-0 flex items-center gap-2 text-small text-ink-2">
              <span className="text-link">
                <ExternalLinkIcon width={16} height={16} />
              </span>
              {t`Opens the item in ${appName} in a new tab.`}
            </p>
          ) : null}
          {items.length > 0 && !anyLink && admin ? (
            <p className="m-0 text-small text-ink-2">
              <Trans>
                No public web address is set for {appName}, so the rows have no link to it. Set one under{" "}
                <Link to="/settings/integrations/$app/$tab" params={{ app, tab: "connection" }} className="text-link underline underline-offset-2">
                  Settings › Integrations › {appName}
                </Link>
                .
              </Trans>
            </p>
          ) : null}

          {items.length > 0 ? (
            <ul aria-label={_(wordsFor(HEADING, app))} className={`m-0 flex list-none flex-col p-0 ${list.isPlaceholderData ? "opacity-60" : ""}`}>
              {items.map((item) => (
                <ItemRow key={item.id} app={app} appName={appName} item={item} checked={selected.has(item.id)} onToggle={(on) => toggle(item, on)} />
              ))}
            </ul>
          ) : null}

          {truncated ? <p className="text-small text-ink-2">{t`Only a part of the items was searched. To open one that is missing here, enter its ID in the search field above.`}</p> : null}
          {list.hasNextPage ? (
            <Button onPress={() => void list.fetchNextPage()} isDisabled={list.isFetchingNextPage} className={`${SECONDARY_BUTTON} self-start`}>
              {list.isFetchingNextPage ? t`Loading…` : t`Show more`}
            </Button>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function ItemRow({ app, appName, item, checked, onToggle }: { app: LookupApp; appName: string; item: LookupHit; checked: boolean; onToggle: (on: boolean) => void }) {
  const { t } = useMacroLingui();
  const kindWord = useKindWord();
  const id = shownId(app, item.id);
  const swatch = swatchBackground(item.colors ?? []);
  // The same http(s) check as every other outward link: a stored or hostile address never becomes a `javascript:` href.
  const href = safeHref(item.url);
  const facts = [
    item.detail,
    item.remaining_g !== null && item.remaining_g !== undefined ? t`${item.remaining_g} g left` : null,
    item.location,
  ].filter((f): f is string => Boolean(f));

  return (
    <li className="flex items-center gap-3 border-t border-line py-2 first:border-t-0">
      <label className="flex min-h-11 min-w-11 items-center justify-center">
        <input type="checkbox" checked={checked} onChange={(event) => onToggle(event.target.checked)} aria-label={id === null ? t`Select ${item.name}` : t`Select ${item.name} (#${item.id})`} className={CHECKBOX} />
      </label>
      <span
        aria-hidden="true"
        className={`size-6 shrink-0 rounded-full border border-line-strong ${swatch ? "" : "bg-sunken"}`}
        style={swatch ? { background: swatch } : undefined}
      />
      {/* The column keeps its width, so the names stand in one line; a long id without a break wraps inside it. */}
      {id === null ? (
        <span data-item-id className="w-16 shrink-0 text-small text-ink-2 [overflow-wrap:anywhere] sm:w-28">
          {kindWord(item.kind)}
        </span>
      ) : (
        <code data-item-id className="w-16 shrink-0 text-code tabular-nums [overflow-wrap:anywhere] sm:w-28" title={item.id}>
          #{item.id}
        </code>
      )}
      <span className="flex min-w-0 flex-1 flex-col">
        <Link to="/lookup/$app/$id" params={{ app, id: item.id }} className="truncate font-bold text-ink hover:underline">
          {item.name}
        </Link>
        {facts.length > 0 ? <span className="truncate text-small text-ink-2">{facts.join(" · ")}</span> : null}
      </span>
      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          title={t`Open in ${appName}`}
          aria-label={t`Open ${item.name} in ${appName} (opens in a new tab)`}
          className="press -my-2 -mr-1 flex size-11 shrink-0 items-center justify-center rounded-r2 text-link"
        >
          <ExternalLinkIcon width={20} height={20} />
        </a>
      ) : null}
    </li>
  );
}
