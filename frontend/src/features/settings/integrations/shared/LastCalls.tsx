// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { RelativeTime } from "../../../../shell/RelativeTime";
import { StatusBadge, type BadgeState } from "../../../../shell/StatusBadge";
import { PANEL, SECONDARY_BUTTON } from "../../../ui";
import { HINT } from "../../controls";
import { useWebhookCalls, type WebhookCallSummary } from "../../rules/api";
import { useOutcomeName } from "../../rules/useRuleWords";
import { useLogWords } from "../../webhooklog/words";

/**
 * What became of a call, as a sentence: the lines of the inbox, a test answer, or the reason of a refusal. `rich` words the
 * reasons of the Kept webhook and the test call; without it a reason stays as the hub wrote it (Grocy's own words).
 */
export function useCallDetail(rich: boolean): (call: WebhookCallSummary) => string {
  const { t } = useLingui();
  const words = useLogWords();
  return (call) => {
    if (call.outcome === "parked") return t`Waiting in the inbox`;
    if (call.outcome === "printed") return t`Printed`;
    if (call.outcome === "skipped") return t`Not printed: a rule says so`;
    if (call.outcome === "mixed") return t`Printed and parked`;
    if (call.outcome === "duplicate") return t`Repeat, nothing done again`;
    if (rich && call.outcome === "test") return t`Test webhook: answered ${call.http_status}, nothing printed`;
    if (!call.reason) return "";
    return rich ? words.keptReason(call.reason) : call.reason;
  };
}

function callState(outcome: string | null, rich: boolean): BadgeState {
  return outcome === "printed" ? "ok" : outcome === "rejected" || (rich && outcome === "refused") ? "bad" : "idle";
}

/**
 * The last five calls of one integration, newest first, with a link to the full call log. `empty` is the sentence of an
 * empty list. `rich` is for Kept: its refusals, test calls and mixed answers get words; Grocy keeps the words it always had.
 */
export function LastCalls({ integration, empty, rich = false }: { integration: string; empty: string; rich?: boolean }) {
  const { t } = useLingui();
  const calls = useWebhookCalls(integration, 5);
  const logWords = useLogWords();
  const ruleWords = useOutcomeName();
  const outcomeWord = rich ? logWords.outcome : ruleWords;
  const detail = useCallDetail(rich);
  const heading = `${integration}-calls-heading`;
  return (
    <section aria-labelledby={heading} className={`${PANEL} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={heading} className="text-section font-bold">
          {t`Last calls`}
        </h3>
        <Link to="/settings/webhook-log" className={`${SECONDARY_BUTTON} shrink-0`}>
          {t`Open the call log`}
        </Link>
      </div>
      {calls.isPending ? <p role="status">{t`Loading…`}</p> : null}
      {calls.isError ? <p className={HINT}>{t`The recorded calls could not be loaded.`}</p> : null}
      {calls.data && calls.data.length === 0 ? <p className="text-ink-2">{empty}</p> : null}
      {calls.data && calls.data.length > 0 ? (
        <ul aria-label={t`Last calls`} className="flex flex-col gap-2">
          {calls.data.slice(0, 5).map((call) => (
            <li key={call.id} className="grid grid-cols-[auto_auto_minmax(0,1fr)] items-baseline gap-x-3 text-small">
              <RelativeTime iso={call.received_at} />
              <StatusBadge state={callState(call.outcome, rich)} label={outcomeWord(call.outcome)} />
              <span className="break-words text-ink-2">{detail(call)}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
