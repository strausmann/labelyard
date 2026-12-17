// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/** How many different layouts the cart shows a preview of at most; the rest is counted, not drawn. */
export const MAX_CART_PREVIEWS = 4;

/** What the check route takes in one request. */
export const CHECK_CHUNK_SIZE = 50;

/**
 * The first item of each content type, in list order: a label looks alike for every item of one type, so one
 * preview per type tells what the batch will look like. `hiddenTypes` counts the types left out by the cap.
 */
export function distinctPreviews<T extends { content_type: string; look?: string }>(items: readonly T[], max = MAX_CART_PREVIEWS): { shown: T[]; hiddenTypes: number } {
  // A line may name its look itself (a Kept style and direction): lines of one content type then still differ.
  const firstOfType = new Map<string, T>();
  for (const item of items) {
    const key = item.look ?? item.content_type;
    if (!firstOfType.has(key)) firstOfType.set(key, item);
  }
  const all = [...firstOfType.values()];
  return { shown: all.slice(0, max), hiddenTypes: Math.max(0, all.length - max) };
}

/** The lines cut into requests the check route accepts. */
export function checkChunks<T>(items: readonly T[], size = CHECK_CHUNK_SIZE): T[][] {
  const chunks: T[][] = [];
  for (let i = 0; i < items.length; i += size) chunks.push(items.slice(i, i + size));
  return chunks;
}
