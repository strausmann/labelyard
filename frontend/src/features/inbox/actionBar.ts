// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The phone's bottom bar of the print inbox: the count, "Clear selection" and the main button stay in reach, above
 * the tab bar, the keyboard and the home indicator. The tape printers' bar (InboxPage) and the sheet section's share it.
 */
export const ACTION_BAR_CLASS =
  "action-bar fixed inset-x-0 bottom-[max(calc(5.5rem_+_env(safe-area-inset-bottom,0px)),calc(100dvh_-_var(--vv-top)_-_var(--vvh)_+_0.5rem))] z-10 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line bg-surface px-4 py-3 lg:bottom-[max(0px,calc(100dvh_-_var(--vv-top)_-_var(--vvh)))]";

/**
 * The same bar for a page that keeps its main button inside a panel on a desktop and lifts it to the bottom on a phone (the
 * ASN job page): it stands where the inbox's bar stands, above the round Scan button that rises out of the tab bar, the keyboard
 * and the home indicator. From `lg` on it is plain content again. It stands 0.5rem higher than the inbox's bar (6rem, not 5.5rem):
 * with a root font of 15 px the circle rises to 84 px and the 5.5rem bar ends at 82.5 px, so the two would still touch.
 *
 * The bar's own box ends 2rem above the top of the tab bar, so the page would show in that strip. `after:` carries the bar's
 * background 2rem further down, behind the tab bar (which stands above it), so no strip of the page shows and the box of the
 * bar, which the button must keep clear of the Scan circle with, stays where it is.
 */
export const ACTION_BAR_PHONE_CLASS =
  "action-bar max-lg:fixed max-lg:inset-x-0 max-lg:bottom-[max(calc(6rem_+_env(safe-area-inset-bottom,0px)),calc(100dvh_-_var(--vv-top)_-_var(--vvh)_+_0.5rem))] max-lg:z-10 max-lg:border-t max-lg:border-line max-lg:bg-surface max-lg:px-4 max-lg:py-3 max-lg:after:absolute max-lg:after:inset-x-0 max-lg:after:top-full max-lg:after:h-8 max-lg:after:bg-surface";
