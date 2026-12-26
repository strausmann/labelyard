// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useEffect, useRef, type RefObject } from "react";

/** What the page asks of the editor that is open: save what is typed, and say whether it worked (the unsaved-changes guard uses it). */
export interface EditorHandle {
  save: () => Promise<boolean>;
  /** The form is open already and its button was pressed again: bring it into view and put the focus in it. */
  reveal: () => void;
}

/** Brings the open form into view and gives its first field the focus. */
export function revealPanel(panel: RefObject<HTMLElement | null>): void {
  const element = panel.current;
  if (!element) return;
  element.scrollIntoView?.({ block: "center" });
  element.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true });
}

/** What an editor tells the page when it is saved: `verified` when the answer was lost and the list showed the entry afterwards. */
export interface Saved {
  verified?: boolean;
  /** The address the connection has now, said when the save went out without the fresh read that would have named a change by someone else. */
  address?: string;
}

/** The words for a save that went out without the fresh read: the address shown in the form is now the saved one. */
export function useAddressSavedText(): (address: string) => string {
  const { t } = useLingui();
  return (address) => t`Saved. The connection could not be read first, so its address is now “${address}”, the one shown in the form.`;
}

/** What an editor tells the page: whether anything is typed, and whether it could be saved now. */
export interface EditorState {
  dirty: boolean;
  canSave: boolean;
}

/**
 * After a refusal the focus goes to the first field that carries an error, so a keyboard or screen reader user is where the words
 * are (and on a phone the field is not left under the bar). `refusal` is whatever the form keeps for the last refusal: a new
 * one, also with the same words, moves the focus again. Nothing happens while it is `null`.
 */
export function useFocusFirstError(panel: RefObject<HTMLElement | null>, refusal: unknown): void {
  useEffect(() => {
    if (refusal === null || refusal === undefined) return;
    // The field that carries the words of the refusal; a pair marked invalid (a range) has them under one end only.
    const line = panel.current?.querySelector("[data-error-line]");
    const field =
      line?.closest("[data-editor-field]")?.querySelector<HTMLElement>("input") ??
      line?.closest("div")?.querySelector<HTMLElement>("input") ??
      panel.current?.querySelector<HTMLElement>("input[aria-invalid='true']");
    field?.focus({ preventScroll: false });
  }, [panel, refusal]);
}

/** The box of the notes below: the page's scroll padding holds a bar of one line, and on a phone this bar can be two. */
export const NOTE_BOX = "max-lg:*:scroll-mb-12";

/**
 * A note about a save that did not go through (no answer, changed by someone else, removed) stands at the end of the form, and
 * Save is pressed in the bar that stays over it: on a phone the note would be written where nobody sees it. The returned ref
 * goes on the box that holds these notes (with `NOTE_BOX`); each new `note` brings the last of them into view, clear of the bar.
 */
export function useShowNote(note: unknown): RefObject<HTMLDivElement | null> {
  const notes = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!note) return;
    notes.current?.lastElementChild?.scrollIntoView?.({ block: "nearest" });
  }, [note]);
  return notes;
}

/**
 * An editor opens at the end of a long list. It scrolls into view, and its first field takes the focus, so a person who
 * pressed Edit at the top is where the form is, and a keyboard or screen reader user is in it.
 */
export function useEditorEntry(): RefObject<HTMLElement | null> {
  const panel = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const element = panel.current;
    if (!element) return;
    const calm = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollIntoView?.({ block: "center", behavior: calm ? "auto" : "smooth" });
    element.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true });
  }, []);
  return panel;
}
