// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { StatusBadge } from "../../../../shell/StatusBadge";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON } from "../../../ui";
import type { LabelPrinter } from "../../grocyLabel";
import type { IntegrationRules } from "../../rules/api";
import { Sentence } from "../../rules/parts";
import { ruleSummary } from "../../rules/ruleSummary";
import { useRuleWords } from "../../rules/useRuleWords";

/** What the summary says about its integration; the caller words it. `newRule` (Kept) adds the link that opens the editor on a new rule. */
export interface RulesSummaryTexts {
  title: string;
  /** Shown instead of the list while the integration has no rule; a node may carry examples. */
  empty: ReactNode;
}

/** The rules of one integration, read only and in order; they are edited on the rules page, which opens filtered to it. */
export function RulesSummary({ source, printers, texts, newRule = false }: { source: IntegrationRules; printers: readonly LabelPrinter[] | null; texts: RulesSummaryTexts; newRule?: boolean }) {
  const { t } = useLingui();
  const words = useRuleWords();
  const count = source.rules.length;
  const prefix = `${source.display_name} · `;
  const heading = `${source.integration}-rules-heading`;
  return (
    <section aria-labelledby={heading} className={`${PANEL} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={heading} className="text-section font-bold">
          {texts.title}
        </h3>
        <div className="flex flex-wrap gap-2">
          {count > 0 || !newRule ? (
            <Link to="/settings/rules" search={{ integration: source.integration }} className={`${SECONDARY_BUTTON} shrink-0`}>
              {t`Edit rules`}
            </Link>
          ) : null}
          {newRule ? (
            <Link to="/settings/rules/$integration/$rule" params={{ integration: source.integration, rule: "new" }} className={`${PRIMARY_BUTTON} shrink-0`}>
              <span aria-hidden="true" className="mr-1.5">
                +
              </span>
              {t`New rule`}
            </Link>
          ) : null}
        </div>
      </div>
      {count === 0 ? (
        texts.empty
      ) : (
        <>
          <p className="text-ink-2">{plural(count, { one: "# rule, checked in this order. The first one that fits a label decides.", other: "# rules, checked in this order. The first one that fits a label decides." })}</p>
          <ol aria-label={texts.title} className="flex flex-col gap-2">
            {source.rules.map((rule, index) => {
              const full = ruleSummary(rule, source, printers, words);
              const sentence = full.startsWith(prefix) ? full.slice(prefix.length) : full;
              const named = rule.name !== null && rule.name !== "";
              return (
                <li key={rule.id} className={`grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 rounded-r2 px-3 py-2 ${rule.enabled ? "bg-sunken" : "bg-sunken opacity-70"}`}>
                  <span aria-hidden="true" className="font-bold text-ink-2">
                    {index + 1}
                  </span>
                  <div className="flex min-w-0 flex-col gap-1">
                    <span className="break-words">
                      {named ? <b>{rule.name} · </b> : null}
                      <Sentence text={sentence} />
                    </span>
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      {rule.source === "migration" ? <StatusBadge state="idle" label={t`Migrated from Grocy label settings`} /> : null}
                      {rule.outcome.kind === "skip" ? <StatusBadge state="idle" label={t`Do not print`} /> : null}
                      {!rule.enabled ? <StatusBadge state="idle" label={t`Switched off`} /> : null}
                      {rule.unreachable ? <StatusBadge state="warn" label={t`Never reached`} /> : null}
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </section>
  );
}
