// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * A fresh shared secret for the Kept label webhook: 32 random bytes as 64 lowercase hex characters, made in the
 * browser from `crypto.getRandomValues` (never `Math.random`). The hub never returns the secret, so this is the only
 * place it comes from; the caller shows it once and does not store it.
 */
export function generateWebhookSecret(): string {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}
