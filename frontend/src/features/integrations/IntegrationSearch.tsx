// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../api/client";
import { CloseIcon, SearchIcon } from "../../shell/icons";
import { useIsAdmin } from "./api";
import { useInboxErrorText } from "../inbox/errors";
import { defaultContentTypeFor, useAppName, useUsesServerDefaults } from "../lookup/apps";
import { useCart, type LookupApp } from "../lookup/cart";
import { resolveInput } from "../lookup/labelUrl";
import { looksLikeId } from "../search/idShape";
import { SEARCH_MIN_CHARS, searchTextOf, useIntegrationSearch, useSearchText } from "../search/api";
import { PANEL, SECONDARY_BUTTON, SECTION_HEADING } from "../ui";
import { isLowerBound } from "./listApi";
import { SearchHitRow } from "./SearchHitRow";

export { looksLikeId };

const SKELETON_ROWS = 3;

export interface IntegrationSearchProps {
  app: LookupApp;
  /** Seeds the field (the `q` of the address, for an app without a list). */
  initialQuery?: string;
  /** Where the rest of a long result goes: the list of the page takes the text. */
  onShowAll?: (text: string) => void;
  /** False when the page was opened for its list: the list takes the focus then. */
  focusOnArrival?: boolean;
  /** The line under the field, in this app's words (what an ID looks like there). */
  hint?: string;
  /** False for an app that cannot list its items: there is nothing to search, any text is an ID. */
  searchable?: boolean;
}

/**
 * Why the search has no answer. The hub that was not reached, an app that is not set up, an app that did not answer and a
 * failure of the hub itself ask different things of the person; only the third is about the app's connection.
 */
function SearchFailure({ error, appName }: { error: unknown; appName: string }) {
  const { t } = useLingui();
  const admin = useIsAdmin();
  const failure = error instanceof ApiError ? error : null;
  const [headline, way] =
    failure?.status === 0
      ? [t`The server cannot be reached.`, t`Nothing was changed. Check your network, then search again.`]
      : failure?.code === "integration_not_configured"
        ? [t`${appName} is not set up.`, admin ? t`Set up the connection in Settings, then search again.` : t`Ask an admin to set it up.`]
        : failure?.code === "integration_lookup_failed" || failure?.status === 502 || failure?.status === 504
          ? [
              t`${appName} could not be reached.`,
              admin
                ? t`The search did not get an answer. Nothing was changed. Check the connection in Settings, then search again.`
                : t`The search did not get an answer. Nothing was changed. Ask an admin to check the connection.`,
            ]
          : [t`The search could not be completed.`, t`Nothing was changed. Try again in a moment.`];
  return (
    <div role="alert" className="flex gap-3 rounded-r2 border border-line-strong bg-sunken p-3">
      <div className="flex flex-col gap-1">
        <strong>{headline}</strong>
        <span className="text-ink-2">{way}</span>
      </div>
    </div>
  );
}

/** The one field of an integration page: type a name and see hits, type an ID and open it. */
export function IntegrationSearch({ app, initialQuery = "", hint, searchable = true, onShowAll, focusOnArrival = true }: IntegrationSearchProps) {
  const { t } = useLingui();
  const min = SEARCH_MIN_CHARS;
  const rest = useRef<HTMLDivElement>(null);
  const id = useId();
  const navigate = useNavigate();
  const appName = useAppName()(app);
  const cart = useCart();
  const serverDefaults = useUsesServerDefaults();
  const errorText = useInboxErrorText();
  const root = useRef<HTMLElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState(initialQuery);
  const [active, setActive] = useState(0);
  // The hits are the field's suggestions: they close when the focus leaves the whole search and come back with it.
  const [open, setOpen] = useState(true);
  // The text Enter was pressed for before its hits had arrived: the first hit of exactly that text opens when they do.
  const [enterFor, setEnterFor] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);

  const isId = !searchable || looksLikeId(value);
  const text = value.trim();
  const typed = !isId && searchTextOf(value) !== null;
  const asked = isId ? "" : value;
  const search = useIntegrationSearch(app, asked);
  // The hits on screen belong to the typed text only once the text has rested for the debounce time and its answer is
  // in: before that they are the old text's (kept so the list does not blink), and Enter must not open them.
  const settled = useSearchText(asked);
  const fresh = typed && settled === searchTextOf(value) && !search.isPlaceholderData && search.data !== undefined;
  const items = typed ? (search.data?.items ?? []) : [];
  const current = Math.min(active, Math.max(0, items.length - 1));
  const stale = typed && !fresh;
  const showList = typed && open && items.length > 0;
  const first = fresh ? items[0] : undefined;
  const activeName = items[current]?.name ?? "";
  const position = current + 1;
  const count = items.length;
  // The listing answers 50 at a time and this field shows the first answer only: say so, and how many there are.
  const total = search.data?.total ?? 0;
  const cut = fresh && total > count;
  const atLeast = isLowerBound(app, total > count);
  const all = atLeast ? `${total}+` : String(total);

  useEffect(() => {
    // A keyboard is expected on a desktop; on a phone it would cover the page the moment it opens.
    if (focusOnArrival && (window.matchMedia?.("(pointer: fine)").matches ?? true)) input.current?.focus();
    // Only on arrival: a later change of the address must not pull the focus away.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [app]);

  useEffect(() => {
    // Enter was pressed before the answer: the first hit of the answer to that very text opens when it is here.
    if (enterFor !== null && enterFor === text && first) void navigate({ to: "/lookup/$app/$id", params: { app, id: first.id } });
  }, [enterFor, text, first, app, navigate]);

  const onChange = (next: string) => {
    setEnterFor(null);
    setValue(next);
    setActive(0);
    setOpen(true);
    setAdded(null);
    setAddError(null);
  };
  const clear = () => {
    onChange("");
    input.current?.focus();
  };
  const openItem = (target: { app: LookupApp; id: string }) => void navigate({ to: "/lookup/$app/$id", params: target });

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      if (showList) setOpen(false);
      else if (value !== "") clear();
      else return;
      event.preventDefault();
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      if (isId) {
        const target = resolveInput(app, value);
        if (target) openItem(target);
      } else if (typed) {
        // Never a hit of an older text: with the answer here the active one opens, otherwise it opens when it arrives.
        if (fresh && showList) openItem({ app, id: items[current]!.id });
        else if (!fresh) setEnterFor(text);
      }
      return;
    }
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && items.length > 0 && typed) {
      event.preventDefault();
      setOpen(true);
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (current + step + items.length) % items.length;
      setActive(next);
      document.getElementById(`${id}-hit-${next}`)?.scrollIntoView?.({ block: "nearest" });
    }
  };

  const add = (hit: { id: string; name: string }) => {
    setAdded(null);
    setAddError(null);
    cart.add({ app, id: hit.id, name: hit.name, ...(serverDefaults(app) ? {} : { content_type: defaultContentTypeFor(app), copies: 1 }) }).then(
      () => setAdded(hit.name),
      (failure: unknown) => setAddError(errorText(failure)),
    );
  };

  return (
    <section
      ref={root}
      aria-labelledby={`${id}-h`}
      className="flex flex-col gap-4"
      onFocus={(event) => {
        setOpen(true);
        // A short screen is what is left of a phone with its keyboard open: the field goes to the top, under the bar, so the
        // first hits fit below it (the browser itself only scrolls the caret into view).
        if (event.target === input.current && window.matchMedia?.("(max-height: 520px)").matches) rest.current?.scrollIntoView?.({ block: "start" });
      }}
      onBlur={(event) => {
        // Leaving the field for its own clear button or a hit keeps the list; leaving the search closes it.
        if (!root.current?.contains(event.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <h2 id={`${id}-h`} className="sr-only">{t`Search or enter an ID`}</h2>
      <div ref={rest} className="flex scroll-mt-20 flex-col gap-2">
        <label htmlFor={`${id}-field`} className="text-small font-bold">
          {t`Search or enter an ID`}
        </label>
        <div className="relative" role="search">
          <SearchIcon width={20} height={20} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-2" />
          <input
            ref={input}
            id={`${id}-field`}
            type="search"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={onKeyDown}
            aria-describedby={`${id}-hint`}
            aria-controls={showList ? `${id}-list` : undefined}
            aria-activedescendant={showList ? `${id}-hit-${current}` : undefined}
            enterKeyHint="go"
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            className="h-13 w-full rounded-r2 border border-line-strong bg-surface pr-12 pl-11 text-base text-ink placeholder:text-ink-3 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link [&::-webkit-search-cancel-button]:appearance-none"
          />
          {value !== "" && (
            <button
              type="button"
              aria-label={t`Clear the search`}
              // The field keeps the focus (and a phone its keyboard) through the press.
              onMouseDown={(event) => event.preventDefault()}
              onClick={clear}
              className="press absolute top-1/2 right-0.5 flex size-11 -translate-y-1/2 cursor-pointer items-center justify-center rounded-r2 text-ink-2 hover:text-ink focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-link"
            >
              <CloseIcon width={18} height={18} />
            </button>
          )}
        </div>
        <p id={`${id}-hint`} className="text-small text-ink-2 [@media(max-height:520px)]:hidden">
          {hint ?? (searchable ? t`Type at least ${min} characters to search.` : t`An ID opens that item directly.`)}
        </p>
      </div>

      {typed && search.isError ? (
        <div className="flex flex-col gap-3">
          <SearchFailure error={search.error} appName={appName} />
          <div>
            <Button onPress={() => void search.refetch()} className={SECONDARY_BUTTON}>
              {t`Search again`}
            </Button>
          </div>
        </div>
      ) : typed && (search.isPending || (stale && items.length === 0)) ? (
        <div aria-busy="true" className="flex flex-col gap-2">
          <h3 className={SECTION_HEADING}>{t`Results`}</h3>
          <ul role="status" aria-label={t`Searching ${appName}`} className="m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0">
            {Array.from({ length: SKELETON_ROWS }, (_, index) => (
              <li key={index} aria-hidden="true" className="flex min-h-19 items-center gap-3 border-b border-line px-3 py-2.5 last:border-b-0">
                <span className="size-14 shrink-0 rounded-md bg-sunken" />
                <span className="flex flex-1 flex-col gap-2">
                  <span className="h-4 w-2/5 rounded bg-sunken" />
                  <span className="h-3 w-3/5 rounded bg-sunken" />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : typed && search.data && items.length === 0 ? (
        <div aria-live="polite" className={`${PANEL} flex flex-col gap-2 bg-sunken`}>
          <h3 className={SECTION_HEADING}>{t`No results for “${text}”`}</h3>
          <p className="text-ink-2">{t`${appName} has nothing with this text. Check the spelling, or search for a name, a serial number or an ID.`}</p>
        </div>
      ) : typed && search.data ? (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
            <h3 className={SECTION_HEADING}>{t`Results`}</h3>
            <span role="status" className="text-small text-ink-2">
              {stale ? t`Searching…` : atLeast ? t`${all} results for “${text}”` : plural(search.data.total, { one: `# result for “${text}”`, other: `# results for “${text}”` })}
            </span>
          </div>
          {showList ? (
            <ul id={`${id}-list`} aria-label={t`${appName} results`} className={`m-0 flex list-none flex-col overflow-hidden rounded-r3 border border-line bg-surface p-0 ${stale ? "opacity-60" : ""}`}>
              {items.map((hit, index) => (
                <SearchHitRow
                  key={hit.id}
                  app={app}
                  hit={hit}
                  linkId={`${id}-hit-${index}`}
                  active={index === current}
                  onHover={() => setActive(index)}
                  onAdd={() => add(hit)}
                />
              ))}
            </ul>
          ) : null}
          {showList && cut ? (
            <div className="flex flex-wrap items-center gap-x-3 text-small text-ink-2">
              <span>{plural(count, { one: "Only the first # is shown here.", other: "Only the first # are shown here." })}</span>
              {onShowAll ? (
                <Button
                  onPress={() => {
                    onShowAll(text);
                    onChange("");
                  }}
                  className="press inline-flex min-h-11 cursor-pointer items-center text-link underline underline-offset-2 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link"
                >
                  {t`Show all ${all} in the list below`}
                </Button>
              ) : null}
            </div>
          ) : null}
          {search.data.truncated ? <p className="text-small text-ink-2">{t`Only a part of the items was searched. To open one that is missing here, enter its ID.`}</p> : null}
          {showList ? (
            <p className="hidden gap-4 text-small text-ink-2 sm:flex">
              <span>{t`↑ ↓ to move`}</span>
              <span>{t`Enter to open`}</span>
            </p>
          ) : null}
        </div>
      ) : null}

      {addError !== null && <p role="alert" className="m-0 font-bold text-bad">{addError}</p>}
      <div aria-live="polite" className="min-h-5 text-small text-ink">
        {added !== null ? (
          <p className="m-0">
            {t`Added ${added} to the print inbox.`}{" "}
            <Link to="/inbox" className="text-link underline underline-offset-2">
              {t`Open the print inbox`}
            </Link>
          </p>
        ) : null}
      </div>
      {/* Most screen readers do not read an `aria-activedescendant` of a text field: the active hit is said here. */}
      <p aria-live="polite" className="sr-only">
        {showList && fresh ? t`${activeName}, ${position} of ${count}` : ""}
      </p>
    </section>
  );
}
