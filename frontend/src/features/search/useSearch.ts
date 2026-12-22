// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type HTMLAttributes, type InputHTMLAttributes, type KeyboardEvent } from "react";
import { runSearch, type SearchResult } from "./registry";

export interface Search {
  value: string;
  results: SearchResult[];
  active: number;
  /** Is the list showing? (results exist and Escape has not closed them) */
  open: boolean;
  /** Everything the field needs except `ref` and `className`. */
  inputProps: InputHTMLAttributes<HTMLInputElement>;
  /** Everything an option needs except `className` and its content. */
  optionProps: (index: number) => HTMLAttributes<HTMLDivElement>;
  listId: string;
  /** The keys of the field; the clear button forwards its Escape here. */
  onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
  /** Closes the list and keeps the text (the person left the search). */
  dismiss: () => void;
  /** Shows the list again (the person came back). */
  reopen: () => void;
  /** Empties the field and the list; a search still on its way is dropped. */
  clear: () => void;
  /** Sets the text as if it had been typed (the search dialog opens with the text of the top-bar field). */
  setText: (text: string) => void;
  /** Moves the active entry (a hover over a hit listed outside the suggestions). */
  setActive: (index: number) => void;
}

/**
 * Entries listed after the suggestions that the arrow keys and Enter walk over too: the hits of the search across
 * integrations. `fresh` says they belong to the text that is typed (an older text's hits are not opened by Enter).
 */
export interface ExtraEntries {
  count: number;
  fresh: boolean;
  /** The DOM id of entry `index`, for `aria-activedescendant`. */
  idOf: (index: number) => string;
  open: (index: number) => void;
}

/**
 * The state and the keys of the search, shared by the inline field and the phone dialog: suggestions from every registered
 * source, arrows + Enter, and the first suggestion active so typing a code and pressing Enter opens the best guess.
 *
 * An Escape that closes the list is consumed (`preventDefault` and `stopPropagation`), so a dialog around the field stays
 * open for it; an Escape with no list open is left to propagate and closes the dialog.
 *
 * With `escapeClears` (the inline field, which has no dialog to close) an Escape with no list open empties the field.
 */
export function useSearch(
  onGo: (result: SearchResult) => void,
  { escapeClears = false, inDialog = false, extra, onUnusedEnter, startOnExtra }: { escapeClears?: boolean; inDialog?: boolean; extra?: ExtraEntries; onUnusedEnter?: () => void; startOnExtra?: (text: string) => boolean } = {},
): Search {
  const { t } = useLingui();
  const queryClient = useQueryClient();
  const id = useId();
  const listId = `${id}-list`;
  const [value, setValue] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [rawActive, setRawActive] = useState(0);
  // Until the keys or the pointer have moved the active entry, a name starts on the first hit, ahead of the suggestions.
  const [moved, setMoved] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const latest = useRef(0);

  const domIdOf = (index: number) => (index < results.length || !extra ? `${id}-opt-${index}` : extra.idOf(index - results.length));
  const open = results.length > 0 && !dismissed;
  const extras = extra?.count ?? 0;
  const moveTo = (index: number) => {
    setRawActive(index);
    setMoved(true);
  };
  const active = !moved && extras > 0 && startOnExtra?.(value) ? results.length : rawActive;
  const entries = results.length + extras;

  const update = (next: string) => {
    setValue(next);
    setDismissed(false);
    setRawActive(0);
    setMoved(false);
    const ticket = ++latest.current;
    if (next.trim() === "") {
      setResults([]);
      return;
    }
    void runSearch(next, { queryClient, inDialog }).then((found) => {
      if (ticket === latest.current) setResults(found);
    });
  };

  const clear = () => {
    latest.current++;
    setValue("");
    setResults([]);
    setRawActive(0);
    setMoved(false);
    setDismissed(false);
  };

  const go = (result: SearchResult) => {
    clear();
    onGo(result);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape") {
      if (open || (escapeClears && value !== "")) {
        event.preventDefault();
        event.stopPropagation();
        if (open) setDismissed(true);
        else clear();
      }
      return;
    }
    if (entries === 0) {
      if (event.key === "Enter") onUnusedEnter?.();
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (dismissed) setDismissed(false);
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (Math.min(active, entries - 1) + step + entries) % entries;
      moveTo(next);
      // `aria-activedescendant` scrolls nothing by itself, and a short screen cuts the list.
      document.getElementById(domIdOf(next))?.scrollIntoView?.({ block: "nearest" });
    } else if (event.key === "Enter") {
      if (extra && !extra.fresh && !moved && startOnExtra?.(value)) {
        // A name starts on the first hit, which is not here yet: wait for the answer to this text rather than open a
        // printer or job that happens to match and is about to be pushed down by the hit.
        event.preventDefault();
        onUnusedEnter?.();
        return;
      }
      const chosen = results[active];
      if (chosen && open) {
        event.preventDefault();
        go(chosen);
      } else if (extra && active >= results.length && extra.fresh && active - results.length < extras) {
        // Only the hits of the text that is typed: an older text's are on screen while the new answer is on its way.
        event.preventDefault();
        extra.open(active - results.length);
      } else {
        // Hits that are not of this text yet: the host waits for them.
        onUnusedEnter?.();
      }
    }
  };

  // The entry the keys are on, if it is on screen: a suggestion while the list is open, or a hit of the search across integrations.
  const activeDescendant = () => {
    if (active < results.length) return open && results[active] ? `${id}-opt-${active}` : undefined;
    return extra && active - results.length < extras ? extra.idOf(active - results.length) : undefined;
  };

  return {
    value,
    results,
    active,
    open,
    listId,
    onKeyDown,
    dismiss: () => setDismissed(true),
    reopen: () => setDismissed(false),
    clear,
    setText: update,
    setActive: moveTo,
    inputProps: {
      type: "search",
      role: "combobox",
      "aria-label": t`Search`,
      "aria-expanded": open,
      "aria-controls": open ? listId : undefined,
      "aria-autocomplete": "list",
      "aria-activedescendant": activeDescendant(),
      placeholder: t`Search`,
      value,
      autoComplete: "off",
      autoCapitalize: "none",
      autoCorrect: "off",
      spellCheck: false,
      enterKeyHint: "go",
      onChange: (event) => update(event.target.value),
      onKeyDown,
    },
    optionProps: (index) => {
      const result = results[index]!;
      return {
        id: `${id}-opt-${index}`,
        role: "option",
        "aria-selected": index === active,
        // Focus stays in the field (combobox pattern); the option is only a pointer target.
        tabIndex: -1,
        onKeyDown: (event) => event.key === "Enter" && go(result),
        onClick: () => go(result),
        onMouseEnter: () => moveTo(index),
      };
    },
  };
}
