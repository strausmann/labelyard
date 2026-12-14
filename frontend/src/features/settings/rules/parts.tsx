// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { Link, type LinkProps } from "@tanstack/react-router";
import { Button } from "react-aria-components";
import { SECONDARY_BUTTON } from "../../ui";
import { printRulesKey } from "./api";
import { segments } from "./ruleSummary";

const CRUMB_LINK = "text-link underline underline-offset-2";

/** Settings › Print rules › … ; the last item is the page. A crumb links to any route of the router, so a new route needs no change here. */
export function Breadcrumb({ items }: { items: { label: string; to?: LinkProps["to"] }[] }) {
  const { t } = useLingui();
  return (
    <nav aria-label={t`Breadcrumb`}>
      <ol className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-ink-2">
        {items.map((item, index) => (
          <li key={index} className="flex items-center gap-2">
            {index > 0 ? <span aria-hidden="true">›</span> : null}
            {item.to ? (
              <Link to={item.to} className={CRUMB_LINK}>
                {item.label}
              </Link>
            ) : (
              <span aria-current="page">{item.label}</span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** A marked rule sentence: the values in bold, everything else as plain text (data is never markup). */
export function Sentence({ text, className = "" }: { text: string; className?: string }) {
  return (
    <span className={className}>
      {segments(text).map((s, i) => (s.strong ? <strong key={i} className="font-bold text-ink">{s.text}</strong> : s.text))}
    </span>
  );
}

/** "The rules changed. Reload.": another admin saved first; the page asks again instead of overwriting. */
export function ReloadNotice({ onReload }: { onReload?: () => void }) {
  const { t } = useLingui();
  const client = useQueryClient();
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-r2 border border-warn bg-sunken p-3">
      <span className="font-bold">{t`The rules changed. Reload.`}</span>
      <Button
        onPress={() => {
          // The page reads what the server holds now; the caller starts over from that once it is there.
          void client.invalidateQueries({ queryKey: printRulesKey }).then(() => onReload?.());
        }}
        className={SECONDARY_BUTTON}
      >
        {t`Reload`}
      </Button>
    </div>
  );
}

/** Small inline icons of the rules screens (no icon font: the shapes the mockups use). */
export const GripIcon = () => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false" className="fill-current">
    {[4, 8, 12].flatMap((y) => [5, 11].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.2" />))}
  </svg>
);

export const ArrowIcon = ({ up }: { up: boolean }) => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false" className="fill-none stroke-current stroke-2">
    <path d={up ? "M4 10l4-4 4 4" : "M4 6l4 4 4-4"} strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export const ChevronIcon = ({ open }: { open: boolean }) => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false" className={`fill-none stroke-current stroke-2 transition-transform duration-150 ${open ? "" : "-rotate-90"}`}>
    <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
