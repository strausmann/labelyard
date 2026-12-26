// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { ApiError } from "../../api/client";
import type { RefusalReason } from "./migrate";

/**
 * What went wrong with a change of the print inbox, in plain words. Known cases get their own sentence; anything
 * else says the change did not happen, never that it did.
 */
export function useInboxErrorText(): (error: unknown) => string {
  const { t } = useLingui();
  /** The numbers come from `error_detail` and are left out when the answer has none. */
  const keyLimit = (detail: Record<string, unknown> | null): string => {
    if (detail?.scope === "image_bytes") return t`This API key has used its share of the picture space of the print inbox. Print or remove some of its pictures, or let an admin raise the limit.`;
    const held = Number(detail?.held);
    const cap = Number(detail?.cap);
    if (!Number.isFinite(held) || !Number.isFinite(cap)) return t`This API key has used its share of the print inbox. Print or remove some of its labels, or let an admin raise the limit.`;
    return t`This API key holds ${plural(held, { one: "# label", other: "# labels" })} in the print inbox and may hold at most ${cap}. Print or remove some of them, or let an admin raise the limit.`;
  };
  return (error) => {
    if (error instanceof ApiError) {
      if (error.code === "inbox_key_limit_reached") return keyLimit(error.errorDetail);
      if (error.code === "inbox_full") return t`The print inbox is full. Remove labels or print some first.`;
      if (error.status === 403) return t`This key may not change the print inbox.`;
      if (error.status === 0) return t`The hub could not be reached. Nothing was changed.`;
      if (error.code === "inbox_item_changed" || error.code === "inbox_changed") return t`Another device changed the print inbox first. It was reloaded; try again.`;
    }
    return t`The print inbox could not be changed.`;
  };
}

/** Why the import of the old local cart refused a line, in plain words. */
export function useRefusalText(): (reason: RefusalReason) => string {
  const { t } = useLingui();
  return (reason) => {
    switch (reason) {
      case "inbox_full":
        return t`The print inbox is full.`;
      case "inbox_key_limit_reached":
        return t`This API key has used its share of the print inbox.`;
      case "integration_unknown_app":
        return t`The hub does not know this app.`;
      case "app-lookup-not-found":
        return t`The app has no such item any more.`;
      case "app-lookup-ambiguous":
        return t`Several entries in the app have this code. Rename one of them there and add the item again.`;
      case "app-lookup-too-broad":
        return t`The code of this item is too short for the app to tell its entries apart.`;
      case "integration_not_configured":
        return t`This app is not set up in the hub.`;
      // No reason, or one a newer hub sends: never blank.
      default:
        return t`The hub did not take this item.`;
    }
  };
}
