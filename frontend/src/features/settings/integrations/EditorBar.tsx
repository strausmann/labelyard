// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { StatusBadge } from "../../../shell/StatusBadge";
import { ConnectionWarnings } from "../../asn/parts";
import { SECONDARY_BUTTON } from "../../ui";
import { probeDetailText } from "../probeDetail";
import { ACTION_BAR_LOOSE } from "./styles";

/** What a test of a connection found: the same three fields of the hub's two answers (the settings test and the connection probe). */
export interface ProbeResult {
  outcome: "connected" | "not_configured" | "access_denied" | "not_reachable" | "error";
  status?: number | null | undefined;
  detail: string;
  visibility?: "ok" | "hidden_documents" | "unverified" | null | undefined;
}

/** The bar the page ends on: Test connection, Save and, while something is typed, the badge that says so. */
export function EditorBar({
  dirty,
  canSave,
  saving,
  onSave,
  onTest,
  testing,
  canTest = true,
}: {
  dirty: boolean;
  canSave: boolean;
  saving: boolean;
  onSave: () => void;
  onTest: () => void;
  testing: boolean;
  canTest?: boolean;
}) {
  const { t } = useLingui();
  return (
    <div className={ACTION_BAR_LOOSE}>
      <Button onPress={onTest} isDisabled={testing || !canTest} className={SECONDARY_BUTTON}>
        {testing ? t`Testing…` : t`Test connection`}
      </Button>
      <Button isDisabled={!canSave || saving} onPress={onSave} className={PRIMARY_BUTTON}>
        {t`Save`}
      </Button>
      {dirty ? <StatusBadge state="warn" label={t`Unsaved`} /> : null}
    </div>
  );
}

/** The result of a test, in words: what was found, the status Paperless answered, what to do about it, and the visibility warning. */
export function ProbeLine({ result, listVisibility }: { result: ProbeResult; /** What the list above already warns about: the same warning is not said twice. */ listVisibility?: ProbeResult["visibility"] }) {
  const { t, i18n } = useLingui();
  const words: Record<ProbeResult["outcome"], string> = {
    connected: t`Connected`,
    access_denied: t`Access denied`,
    not_reachable: t`Not reachable`,
    not_configured: t`Not set up`,
    error: t`Error`,
  };
  const refused = result.status === 401 || result.status === 403;
  const bare = result.detail.trim() === "" || result.detail === `HTTP ${result.status}`;
  // Paperless has a token, not a key: the shared wording of the settings test would say "API key".
  const detail =
    refused && bare ? t`The token was refused. Check it, and that its user may see the documents.` : probeDetailText({ status: result.status ?? null, detail: result.detail }, (d) => i18n._(d));
  return (
    <div className="flex flex-col gap-3">
      <div role="status" aria-label={t`Test result`} className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className={`text-small font-bold ${result.outcome === "connected" ? "text-ok" : "text-bad"}`}>{words[result.outcome]}</span>
        {result.outcome !== "connected" && result.status ? <span className="font-mono text-small text-ink-2">{t`HTTP ${result.status}`}</span> : null}
        {result.outcome !== "connected" && detail ? <span className="text-ink">{detail}</span> : null}
      </div>
      {result.outcome === "connected" && (result.visibility ?? null) !== (listVisibility ?? null) ? <ConnectionWarnings connection={{ address_shared: false, visibility: result.visibility ?? null }} /> : null}
    </div>
  );
}
