// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";

/**
 * Why no new sheet was made (#204, #473), for a refused request and for a failed job alike; null for any other code.
 * The numbers come from `error_detail` and are left out when the caller has none.
 */
export function useSheetLimitText(): (code: string, detail?: Record<string, unknown> | null) => string | null {
  const { t } = useLingui();
  return (code, detail) => {
    const scope = detail?.scope;
    if (code === "sheet_key_limit_reached") {
      const held = Number(detail?.held);
      const cap = Number(detail?.cap);
      if (!Number.isFinite(held) || !Number.isFinite(cap)) {
        return t`This API key holds as many active sheets as it may. Used-up sheets count too. An admin can discard some of them or raise the limit.`;
      }
      return scope === "key_type"
        ? t`This API key holds ${plural(held, { one: "# active sheet", other: "# active sheets" })} of this sheet type and may hold ${cap}. Used-up sheets count too. An admin can discard some of them or raise the limit.`
        : t`This API key holds ${plural(held, { one: "# active sheet", other: "# active sheets" })} and may hold ${cap}. Used-up sheets count too. An admin can discard some of them or raise the limit.`;
    }
    if (code === "sheet_limit_reached") {
      const cap = Number(detail?.cap);
      if (!Number.isFinite(cap)) {
        return t`The limit of active sheets is reached. Used-up sheets count too. An admin can discard sheets or raise the limit.`;
      }
      return scope === "type"
        ? t`This sheet type is at its limit of ${plural(cap, { one: "# active sheet", other: "# active sheets" })}. Used-up sheets count too. An admin can discard sheets or raise the limit.`
        : t`The hub is at its limit of ${plural(cap, { one: "# active sheet", other: "# active sheets" })}. Used-up sheets count too. An admin can discard sheets or raise the limit.`;
    }
    return null;
  };
}
