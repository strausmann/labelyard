// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { msg } from "@lingui/core/macro";
import { useLingui } from "@lingui/react";
import { useLingui as useMacroLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import { Button } from "react-aria-components";
import { CartIcon } from "../../shell/icons";
import { useFactLabel, useFactValue } from "../lookup/factLabels";
import { ItemImage } from "../lookup/ItemImage";
import type { LookupApp } from "../lookup/cart";
import type { LookupHit } from "./listApi";

/** The kinds the apps name; a kind the build does not know is left out rather than shown as a raw word. */
const KIND_LABEL = {
  asset: msg`Asset`,
  location: msg`Location`,
  product: msg`Product`,
  spool: msg`Spool`,
  place: msg`Place`,
  container: msg`Box`,
  thing: msg`Thing`,
} as const;

const isKnownKind = (kind: string): kind is keyof typeof KIND_LABEL => kind in KIND_LABEL;

/** The words for a hit's kind, or `null` for none this build knows. */
export function useKindWord(): (kind: string | null | undefined) => string | null {
  const { _ } = useLingui();
  return (kind) => (kind && isKnownKind(kind) ? _(KIND_LABEL[kind]) : null);
}

/** Facts that name the item go on the first line, the state and the place on the second. */
const SECOND_LINE_KEYS = new Set(["status", "location", "place_path"]);

/** One part of the decision line; the tag is set in the mono face like a printed label's code. */
export interface DecisionPart {
  text: string;
  mono: boolean;
}

export interface HitLines {
  /** What lets a person recognise the item: tag, model, serial ... (values as the app sends them). */
  decision: DecisionPart[];
  /** The state badge, if the app has one. */
  badge: string | null;
  place: string | null;
}

/** How the viewer reads a hit: facts and weights in their language. */
export interface HitWords {
  grams: (g: number) => string;
  label: (key: string, fallback: string) => string;
  value: (fact: NonNullable<LookupHit["facts"]>[number]) => string;
}

/**
 * The two lines of a hit, from what the API sent and nothing else: a person fact arrives without a value (ADR 0080) and
 * is left out here like any fact without a value, never filled in.
 */
export function hitLines(hit: LookupHit, words: HitWords): HitLines {
  const facts = (hit.facts ?? []).filter((f) => f.value);
  const decision: DecisionPart[] = facts
    .filter((f) => !SECOND_LINE_KEYS.has(f.key) && f.kind !== "badge")
    .map((f) => ({ text: f.kind === "text" ? words.value(f) : `${words.label(f.key, f.label)}: ${words.value(f)}`, mono: f.key === "tag" }));
  if (decision.length === 0) {
    // An app without facts (or one that sent none): the one-line detail and the weight, as the list has always shown them.
    if (hit.detail) decision.push({ text: hit.detail, mono: false });
    if (hit.remaining_g !== null && hit.remaining_g !== undefined) decision.push({ text: words.grams(hit.remaining_g), mono: false });
  }
  const state = facts.find((f) => f.kind === "badge" || f.key === "status");
  const badge = state ? words.value(state) : null;
  // Kept sends the place as `place_path` beside `location`: it stands once, on the second line.
  const place = facts.find((f) => f.key === "location")?.value ?? facts.find((f) => f.key === "place_path")?.value ?? hit.location ?? null;
  return { decision, badge, place };
}

export interface SearchHitRowProps {
  app: LookupApp;
  hit: LookupHit;
  /** The DOM id of the row's link, for `aria-activedescendant`. */
  linkId: string;
  active: boolean;
  onHover: () => void;
  onAdd: () => void;
  /** A list of links to tab through (the search across integrations) instead of rows the field's arrows move over. */
  focusable?: boolean;
  /** Called when the row's link is followed. */
  onOpen?: () => void;
  /** The exact match of a search across integrations: the name of its integration joins the kind, and the row says so. */
  source?: { appName: string; exactLabel: string };
}

/** One hit: the whole row opens the item, the button on the right puts it into the print inbox without opening it. */
export function SearchHitRow({ app, hit, linkId, active, onHover, onAdd, focusable = false, onOpen, source }: SearchHitRowProps) {
  const { t } = useMacroLingui();
  const { i18n } = useLingui();
  const kindWord = useKindWord();
  const name = hit.name;
  const factLabel = useFactLabel();
  const factValue = useFactValue();
  const lines = hitLines(hit, { grams: (g) => t`${g} g left`, label: (key, fallback) => factLabel(key, fallback, app), value: (f) => factValue(f, i18n.locale) });
  const own = kindWord(hit.kind);
  // The kind alone in a list under its integration's heading; with the integration's name where the row stands outside it.
  const kind = source ? (own ? `${own} · ${source.appName}` : source.appName) : own;
  return (
    <li
      onMouseEnter={onHover}
      className={`flex items-center border-b border-line last:border-b-0 ${active ? "bg-info-soft/55 shadow-[inset_3px_0_0_var(--link)]" : ""}`}
    >
      <Link
        id={linkId}
        to="/lookup/$app/$id"
        params={{ app, id: hit.id }}
        // Focus stays in the field (combobox pattern); the arrows move which row is current.
        tabIndex={focusable ? undefined : -1}
        onClick={onOpen}
        aria-current={active ? "true" : undefined}
        className="flex min-h-19 min-w-0 flex-1 items-center gap-3 py-2.5 pr-2 pl-3 text-ink no-underline focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-link"
      >
        <span className="size-14 shrink-0">
          <ItemImage app={app} id={hit.id} size="thumb" alt="" present={hit.image} />
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <b className="[overflow-wrap:anywhere]">{hit.name}</b>
            {source ? <span className="rounded-full bg-ok/15 px-2 text-small leading-5 font-bold text-ink">{source.exactLabel}</span> : null}
            {kind ? <span className="rounded-full border border-line-strong px-2 text-small leading-5 text-ink-2">{kind}</span> : null}
          </span>
          {lines.decision.length > 0 ? (
            <span className="text-small text-ink-2 [overflow-wrap:anywhere]">
              {lines.decision.map((part, index) => (
                <span key={index}>
                  {index > 0 ? " · " : null}
                  {part.mono ? <code className="text-ink">{part.text}</code> : part.text}
                </span>
              ))}
            </span>
          ) : null}
          {lines.badge || lines.place ? (
            <span className="flex flex-wrap items-center gap-x-2 text-small text-ink-2">
              {lines.badge ? <span className="rounded-full bg-sunken px-2 leading-5 text-ink">{lines.badge}</span> : null}
              {lines.place ? <span>{lines.place}</span> : null}
            </span>
          ) : null}
        </span>
      </Link>
      <Button
        // The visible words come first in the name (WCAG 2.5.3, speech control).
        aria-label={t`Add to print inbox: ${name}`}
        onPress={onAdd}
        className="press mr-1 flex h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-r2 border border-line-strong bg-surface px-3 text-small font-bold text-ink hover:bg-sunken data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link"
      >
        <CartIcon width={18} height={18} />
        <span className="hidden sm:inline">{t`Add to print inbox`}</span>
      </Button>
    </li>
  );
}
