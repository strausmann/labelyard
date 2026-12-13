// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The action bar sticks to the bottom of the visible area: above the phone's tab bar, and above the on-screen keyboard
 * (the visual viewport variables are set by the shell), so Test connection and Save stay in reach while a field is focused.
 */
export const ACTION_BAR =
  "action-bar sticky bottom-[max(calc(5.5rem_+_env(safe-area-inset-bottom,0px)),calc(100dvh_-_var(--vv-top)_-_var(--vvh)_+_0.5rem))] z-[5] -mx-4 flex flex-wrap items-center gap-3 border-t border-line bg-surface px-4 py-3 lg:bottom-[max(0px,calc(100dvh_-_var(--vv-top)_-_var(--vvh)))]";
