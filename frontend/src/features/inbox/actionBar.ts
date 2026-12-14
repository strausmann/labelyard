// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The phone's bottom bar of the print inbox: the count, "Clear selection" and the main button stay in reach, above
 * the tab bar, the keyboard and the home indicator. The tape printers' bar (InboxPage) and the sheet section's share it.
 */
export const ACTION_BAR_CLASS =
  "action-bar fixed inset-x-0 bottom-[max(calc(5.5rem_+_env(safe-area-inset-bottom,0px)),calc(100dvh_-_var(--vv-top)_-_var(--vvh)_+_0.5rem))] z-10 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line bg-surface px-4 py-3 lg:bottom-[max(0px,calc(100dvh_-_var(--vv-top)_-_var(--vvh)))]";
