// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useRouter } from "@tanstack/react-router";
import { useEffect, useRef, useState, type FocusEvent, type RefObject } from "react";
import { useIsDesktop } from "../../shell/useIsDesktop";
import { AllResults, useAllResultsVisible } from "./AllResults";
import { SearchDialog } from "./SearchDialog";
import { SearchField } from "./SearchField";
import { SearchResults } from "./SearchResults";
import { useSearch } from "./useSearch";

/** The inline field of a desktop: a field in the top bar with its list hanging below. */
function InlineSearch({ field }: { field: RefObject<HTMLInputElement | null> }) {
  const router = useRouter();
  const search = useSearch((result) => router.history.push(result.href), { escapeClears: true });
  // The list floats over the page, so it closes once the focus leaves the field, its clear button and the list.
  const fromOutside = (event: FocusEvent<HTMLDivElement>) => !event.currentTarget.contains(event.relatedTarget);
  // iOS Safari keeps the field focused when a non-interactive area is tapped, so there is no blur: a press outside leaves
  // the field itself. Capture phase: a widget that stops the event on its way up must not keep the list open.
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onPress = (event: Event) => {
      const focused = document.activeElement;
      if (box.current?.contains(event.target as Node) || !box.current?.contains(focused)) return;
      (focused as HTMLElement).blur();
    };
    document.addEventListener("pointerdown", onPress, true);
    return () => document.removeEventListener("pointerdown", onPress, true);
  }, []);
  // The list of suggestions and the search across integrations share one box under the field.
  const showAll = useAllResultsVisible(search.value) && !search.closed;
  return (
    <div
      ref={box}
      role="search"
      onBlur={(event) => fromOutside(event) && search.dismiss()}
      onFocus={(event) => fromOutside(event) && search.reopen()}
      className="relative min-w-0 flex-1 lg:max-w-md lg:flex-none lg:basis-96"
    >
      <SearchField search={search} field={field} />
      {search.open || showAll ? (
        <div
          role="presentation"
          // The field keeps focus: a press on the box (text, a heading) must not blur it before a click lands.
          onMouseDown={(event) => event.preventDefault()}
          className="z-30 max-h-[min(70dvh,calc(var(--vvh)-6rem))] overflow-y-auto rounded-r3 border border-line bg-surface shadow-lg lg:absolute lg:top-full lg:left-0 lg:mt-1 lg:w-[min(44rem,calc(100vw-20rem))]"
        >
          <SearchResults search={search} className="p-1" />
          {showAll ? <AllResults query={search.value} onNavigate={search.clear} /> : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * The top-bar search. From 1024 px a field with suggestions from every registered source; below, a magnifier that opens a
 * search dialog (#320). `/` jumps to the field, or opens the dialog, from anywhere except a text field.
 */
export function GlobalSearch() {
  const desktop = useIsDesktop();
  const [dialogOpen, setDialogOpen] = useState(false);
  const field = useRef<HTMLInputElement>(null);

  // The dialog belongs to the phone layout: a window that grows past 1024 px must not leave it open for the next shrink.
  if (desktop && dialogOpen) setDialogOpen(false);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
      event.preventDefault();
      if (desktop) field.current?.focus();
      else setDialogOpen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [desktop]);

  return desktop ? <InlineSearch field={field} /> : <SearchDialog isOpen={dialogOpen} onOpenChange={setDialogOpen} />;
}
