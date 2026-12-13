// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { BadgeState } from "../../../shell/StatusBadge";
import type { IntegrationStatus } from "./useIntegrationStatus";

/** The word and the shape of a state; `undefined` while the list is not there yet. */
export function useStateBadge(): (status: IntegrationStatus | undefined) => { state: BadgeState; label: string } | null {
  const { t } = useLingui();
  return (status) => {
    if (!status) return null;
    switch (status.state) {
      case "connected":
        return { state: "ok", label: t`Connected` };
      case "access_denied":
        return { state: "bad", label: t`Access denied` };
      case "not_reachable":
        return { state: "warn", label: t`Not reachable` };
      case "error":
        return { state: "bad", label: t`Error` };
      default:
        return { state: "idle", label: t`Not set up` };
    }
  };
}
