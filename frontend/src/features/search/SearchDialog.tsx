// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useRouter } from "@tanstack/react-router";
import { useEffect, useId, useRef, useState } from "react";
import { Button, Dialog, DialogTrigger, Modal, ModalOverlay } from "react-aria-components";
import { SearchIcon } from "../../shell/icons";
import { useBackdropClose } from "../../shell/useBackdropClose";
import { SECONDARY_BUTTON } from "../ui";
import { AllResults, hitDomId, useCanSearchAll, type HitsReport } from "./AllResults";
import { searchTextOf } from "./api";
import { SearchField } from "./SearchField";
import { SearchResults } from "./SearchResults";
import { mayBeId } from "./idShape";
import { useSearch } from "./useSearch";

const ICON_BUTTON =
  "press flex size-11 shrink-0 items-center justify-center rounded-r2 text-ink-2 transition-colors duration-150 hover:bg-sunken hover:text-ink data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-1 data-[focus-visible]:outline-link";
const KBD = "rounded-r1 border border-line-strong bg-surface px-1.5 font-mono text-small text-ink";

const NO_HITS: HitsReport = { items: [], fresh: false };

/**
 * The field, its Close button, the suggestions and the search across integrations, and the keys they answer to. Mounted
 * only while the dialog is open, so every opening starts with its own text: empty from the magnifier, the top-bar field's
 * text from the desktop.
 */
function SearchPanel({ close, initial }: { close: () => void; initial: string }) {
  const { t } = useLingui();
  const router = useRouter();
  const base = useId();
  const canAsk = useCanSearchAll();
  const [hits, setHits] = useState<HitsReport>(NO_HITS);
  // The text Enter was pressed for before its hits had arrived: the first hit of exactly that text opens when they do.
  const [enterFor, setEnterFor] = useState<string | null>(null);
  const openHit = (index: number) => {
    const hit = hits.items[index];
    if (!hit) return;
    close();
    router.history.push(`/lookup/${hit.app}/${encodeURIComponent(hit.id)}`);
  };
  const search = useSearch(
    (result) => {
      close();
      router.history.push(result.href);
    },
    {
      inDialog: true,
      // A name starts on its first hit (the search is what the dialog is for), and an Enter before the answer waits for it
      // instead of opening a printer or job that also matches; an ID starts on its direct lookup. Without a search to wait
      // for (text too short, nothing searchable) the suggestions are all there is.
      startOnExtra: (value) => canAsk && searchTextOf(value) !== null && !mayBeId(value),
      extra: { count: hits.items.length, fresh: hits.fresh, idOf: (index) => hitDomId(base, index), open: openHit },
      // An Enter the field did not use (a name whose hits are not here yet) waits for them instead of doing nothing.
      onUnusedEnter: () => setEnterFor(search.value.trim()),
    },
  );
  // The field takes the focus when the dialog opens, which brings up the keyboard on a phone.
  const field = useRef<HTMLInputElement>(null);
  const { setText } = search;
  // Once, on opening: `setText` is rebuilt each render and must not run again.
  useEffect(() => {
    field.current?.focus();
    if (initial) setText(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const text = search.value.trim();
  // An Enter that waited belongs to the text it was pressed for: other text forgets it, and coming back does not revive it.
  if (enterFor !== null && enterFor !== text) setEnterFor(null);
  useEffect(() => {
    if (enterFor !== null && enterFor === text && hits.fresh && hits.items.length > 0) openHit(0);
    // `openHit` is rebuilt each render; the inputs it reads are the ones listed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enterFor, text, hits]);
  const active = search.active - search.results.length;

  return (
    <>
      <header className="flex shrink-0 items-center gap-2 p-3">
        <div role="search" className="relative min-w-0 flex-1">
          <SearchField search={search} field={field} />
        </div>
        <Button slot="close" className={SECONDARY_BUTTON}>
          {t`Close`}
        </Button>
      </header>
      {/* In the flow of the dialog, which is bounded by the visible area: the list scrolls inside it, above the keyboard. */}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain border-t border-line">
        <SearchResults search={search} className="p-1" />
        <AllResults
          query={search.value}
          idBase={base}
          activeIndex={active >= 0 ? active : -1}
          onActive={(index) => search.setActive(search.results.length + index)}
          onHits={setHits}
          onNavigate={() => {
            close();
            search.clear();
          }}
        />
      </div>
      <footer className="hidden shrink-0 items-center gap-1 border-t border-line px-4 py-3 text-small text-ink-2 sm:flex">
        <kbd className={KBD}>↑</kbd>
        <kbd className={KBD}>↓</kbd>
        <span className="mr-1">{t`move`} ·</span>
        <kbd className={KBD}>Enter</kbd>
        <span className="mr-1">{t`open`} ·</span>
        <kbd className={KBD}>Esc</kbd>
        <span>{t`close`}</span>
      </footer>
    </>
  );
}

/**
 * The search dialog (the approved mockup `p4-02-search-all`): its own field, a Close button, the suggestions and the
 * search across integrations. On a phone it fills the visible height (the visual viewport, so with the on-screen keyboard
 * open the field, the first result and Close stay in sight); from 640 px it is a 720 px dialog under the top edge.
 */
export function SearchSheet({ isOpen, onOpenChange, initial = "" }: { isOpen: boolean; onOpenChange: (open: boolean) => void; initial?: string }) {
  const { t } = useLingui();
  const backdrop = useBackdropClose(isOpen, () => onOpenChange(false));
  return (
    <ModalOverlay
      ref={backdrop}
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      // The dim area is handled by useBackdropClose; React Aria's own outside press would close the dialog a second time.
      isDismissable={false}
      className="fixed inset-x-0 top-(--vv-top) z-50 h-(--vvh) bg-ink/40 data-[entering]:animate-[fadein_150ms_ease-out] motion-reduce:data-[entering]:animate-none"
    >
      <Modal className="mx-4 mt-[max(0.75rem,env(safe-area-inset-top))] flex h-[calc(100%-1.5rem)] flex-col rounded-r3 border border-line bg-surface shadow-lg sm:mx-auto sm:mt-[max(1rem,8dvh)] sm:h-auto sm:max-h-[calc(100%-max(1rem,8dvh)-1rem)] sm:w-full sm:max-w-[45rem]">
        <Dialog aria-label={t`Search`} className="flex min-h-0 flex-1 flex-col outline-none">
          <SearchPanel close={() => onOpenChange(false)} initial={initial} />
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

/** Below 1024 px the search is a magnifier in the top bar that opens the search dialog (#320). */
export function SearchDialog({ isOpen, onOpenChange }: { isOpen: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useLingui();
  return (
    <DialogTrigger isOpen={isOpen} onOpenChange={onOpenChange}>
      <Button aria-label={t`Search`} className={`${ICON_BUTTON} ml-auto`}>
        <SearchIcon />
      </Button>
      <SearchSheet isOpen={isOpen} onOpenChange={onOpenChange} />
    </DialogTrigger>
  );
}
