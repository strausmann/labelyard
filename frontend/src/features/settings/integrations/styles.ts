// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Where the sticky bar rests: above the phone's tab bar and the round Scan button that rises out of it, and above the on-screen
 * keyboard (the visual viewport variables are set by the shell). 6 rem, not 5.5: with a root font of 15 px the circle rises to
 * 84 px and a 5.5 rem bar would end 1.5 px inside it. Every bar of the app that rests above the tab bar uses this offset.
 */
const STICKY_BOTTOM =
  "sticky bottom-[max(calc(6rem_+_env(safe-area-inset-bottom,0px)),calc(100dvh_-_var(--vv-top)_-_var(--vvh)_+_0.5rem))] z-[5] lg:bottom-[max(0px,calc(100dvh_-_var(--vv-top)_-_var(--vvh)))]";

/**
 * On a phone the bar ends above the round Scan button's top, which is higher than the tab bar. `after:` carries the bar's background
 * 2rem further down, behind the tab bar (which stands above it), so no strip of the page shows between the two. The bar's own
 * box does not change.
 */
const PHONE_FOOT = "max-lg:after:absolute max-lg:after:inset-x-0 max-lg:after:top-full max-lg:after:h-8 max-lg:after:bg-surface";

/**
 * The action bar sticks to the bottom of the visible area: above the phone's tab bar, and above the on-screen keyboard
 * (the visual viewport variables are set by the shell), so Test connection and Save stay in reach while a field is focused.
 */
export const ACTION_BAR = `action-bar ${STICKY_BOTTOM} ${PHONE_FOOT} -mx-4 flex flex-wrap items-center gap-3 border-t border-line bg-surface px-4 py-3`;

/** The same bar below a page's own panels (the connection and "Item details"), not inside one: no bleed, no rule. */
export const ACTION_BAR_LOOSE = `action-bar ${STICKY_BOTTOM} ${PHONE_FOOT} flex flex-wrap items-center gap-3 bg-surface py-3`;
