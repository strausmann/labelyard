// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useSheetTypes } from "../../archive/api";
import { useContentTypeLabel } from "../../lookup/apps";
import type { ContentType } from "../../lookup/cart";
import { useClassicOptions, useDirectionNames, useKeptStyleNames } from "../../lookup/keptStyle";
import { typeLabel } from "../../sheets/typeLabel";
import { useLogWords } from "../webhooklog/words";
import { em, type Words } from "./ruleSummary";

/** The enum choice as a person says it ("stock_entry" is "stock entry"); unknown values are shown as they are. */
export function useChoiceName(): (value: string, capital?: boolean) => string {
  const { t } = useLingui();
  return (value, capital = false) => {
    const known: Record<string, [string, string]> = {
      product: [t`product`, t`Product`],
      stock_entry: [t`stock entry`, t`Stock entry`],
      chore: [t`chore`, t`Chore`],
      battery: [t`battery`, t`Battery`],
      recipe: [t`recipe`, t`Recipe`],
      thing: [t`thing`, t`Thing`],
      container: [t`container`, t`Container`],
      place: [t`place`, t`Place`],
    };
    const pair = known[value];
    if (pair) return pair[capital ? 1 : 0];
    return capital ? value.charAt(0).toUpperCase() + value.slice(1).replace(/_/g, " ") : value.replace(/_/g, " ");
  };
}

/** The property's name for a field ("Label type") and inside a sentence ("label type"); unknown ones keep the API's label. */
export function usePropertyName(): (name: string, fallback: string, inSentence?: boolean, integration?: string) => string {
  const { t } = useLingui();
  return (name, fallback, inSentence = false, integration) => {
    if (name === "label_type") return inSentence ? t`label type` : t`Label type`;
    if (name === "name") return inSentence ? t`name` : t`Name`;
    if (name === "entity_id") return t`Grocy ID`;
    // The Kept properties: what its delivery says, read as short words ("kind", "place kind"). Only for Kept: another
    // source may have a property of the same name that means something else.
    if (integration !== "kept") return fallback;
    switch (name) {
      case "kind":
        return inSentence ? t`kind` : t`Kind`;
      case "type":
        return inSentence ? t`type` : t`Type`;
      case "place_kind":
        return inSentence ? t`place kind` : t`Place kind`;
      case "location":
        return inSentence ? t`location` : t`Location`;
      case "tags":
        return inSentence ? t`tags` : t`Tags`;
      case "copies":
        return inSentence ? t`copies` : t`Copies`;
      case "params":
        return inSentence ? t`parameters` : t`Parameters`;
    }
    return fallback;
  };
}

/** A short hint under a property in the list of properties (Kept's: what it holds, with an example); `null` for the others. */
export function usePropertyHint(): (name: string, integration: string) => string | null {
  const { t } = useLingui();
  return (name, integration) => {
    if (integration !== "kept") return null;
    switch (name) {
      case "kind":
        return t`Thing, container or place`;
      case "type":
        return t`Power tool, Box`;
      case "place_kind":
        return t`Shelf, room (places only)`;
      case "location":
        return t`The Kept location, for example Home`;
      case "tags":
        return t`Use “contains”`;
      case "copies":
        return t`1 to 10, as chosen in Kept`;
      case "params":
        return t`name=value pairs, use “contains”: printer=garage`;
      default:
        return null;
    }
  };
}

/** The kind of value a property takes, as one word for the list of properties. */
export function usePropertyTypeName(): (type: string) => string {
  const { t } = useLingui();
  return (type) => (type === "enum" ? t`choice` : type === "number" ? t`number` : type === "bool" ? t`yes or no` : t`text`);
}

/** The operator as a phrase ("is one of"); the API names the operators, the words are ours. */
export function useOperatorName(): (op: string) => string {
  const { t } = useLingui();
  return (op) => {
    switch (op) {
      case "is":
        return t`is`;
      case "is_not":
        return t`is not`;
      case "is_one_of":
        return t`is one of`;
      case "is_none_of":
        return t`is none of`;
      case "contains":
        return t`contains`;
      case "starts_with":
        return t`starts with`;
      case "lt":
        return t`is less than`;
      case "le":
        return t`is at most`;
      case "gt":
        return t`is greater than`;
      case "ge":
        return t`is at least`;
      case "is_set":
        return t`is set`;
      case "is_not_set":
        return t`is not set`;
      default:
        return op;
    }
  };
}

/** Every phrase of a rule sentence in the interface language. */
export function useRuleWords(): Words {
  const { t } = useLingui();
  const choice = useChoiceName();
  const property = usePropertyName();
  const operator = useOperatorName();
  const contentType = useContentTypeLabel();
  const sheetTypes = useSheetTypes({ include_archived: true });
  const styleNames = useKeptStyleNames();
  const directionNames = useDirectionNames();
  const classicOptions = useClassicOptions();
  const kindDirection = t`like the kind`;
  const defaultPrinter = t`default printer`;
  const inbox = t`inbox`;
  return {
    anyLabel: t`any label`,
    and: t` and `,
    otherwise: t`Otherwise`,
    skip: t`Do not print`,
    yes: t`yes`,
    no: t`no`,
    property: (name, fallback, integration) => property(name, fallback, true, integration),
    op: operator,
    choice: (value) => choice(value),
    layout: (type) => contentType(type as ContentType),
    sheetType: (key) => {
      const found = sheetTypes.data?.find((s) => s.key === key);
      return found ? typeLabel(found) : key;
    },
    condition: (prop, op, value) => (value === null ? t`${prop} ${op}` : t`${prop} ${op} ${em(value)}`),
    printNow: (printer) => t`Print now on ${em(printer)}`,
    printNowDefault: t`Print now on the ${em(defaultPrinter)}`,
    inInbox: t`Print in the ${em(inbox)}`,
    withSheetType: (sheetType) => t`sheet type ${em(sheetType)}`,
    withLayout: (layout) => t`layout ${em(layout)}`,
    withStyle: (style, classic) => {
      const name = styleNames[style];
      if (!classic) return t`style ${em(name)}`;
      const type = classicOptions.contentTypes.find((o) => o.id === classic.content_type)?.label ?? classic.content_type;
      // A Classic layout without a preset is the compact one (the schema's own default).
      const presetId = classic.layout_preset ?? "compact";
      const preset = classicOptions.presets.find((o) => o.id === presetId)?.label ?? presetId;
      return t`style ${em(name)} (${em(type)}, ${em(preset)})`;
    },
    withDirection: (direction) => (direction === null ? t`direction ${em(kindDirection)}` : t`direction ${em(directionNames[direction])}`),
    copies: (count) => t`${count} copies`,
    copiesFromSource: (source) => t`copies as chosen in ${source}`,
  };
}

const RULE_OUTCOMES = new Set(["parked", "printed", "skipped", "duplicate", "rejected", "accepted", "test"]);

/**
 * The recorded call's outcome as a person says it. One mapping serves the call log and this one (`useLogWords`); this view
 * keeps to the outcomes the rules pages know and leaves any other word as the hub wrote it.
 */
export function useOutcomeName(): (outcome: string | null) => string {
  const { t } = useLingui();
  const { outcome: word } = useLogWords();
  return (outcome) => (outcome !== null && RULE_OUTCOMES.has(outcome) ? word(outcome) : (outcome ?? t`Unknown`));
}
