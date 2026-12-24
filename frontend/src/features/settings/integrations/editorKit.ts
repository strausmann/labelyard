// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useEffect, useRef, type RefObject } from "react";

/** What the page asks of the editor that is open: save what is typed, and say whether it worked (the unsaved-changes guard uses it). */
export interface EditorHandle {
  save: () => Promise<boolean>;
}

/** What an editor tells the page: whether anything is typed, and whether it could be saved now. */
export interface EditorState {
  dirty: boolean;
  canSave: boolean;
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
