// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * What the Labels tab of Grocy needs: the switch, the lines for Grocy's `config.php` and the integration default.
 * The per-label-type settings (`integrations.grocy.label.<type>.*`, `.printer`, `.sheet_type`) were moved to the rules
 * and the default in P3 and are refused by the settings API (`setting_moved_to_rules`): nothing here names them.
 */

import type { Decision } from "./rules/api";

export const GROCY_LABEL_ENABLED_KEY = "integrations.grocy.label.enabled";

/** The four lines for Grocy's `config.php` (R-281-9). The key stays a placeholder: it is never shown again after it was created. */
/**
 * Whether `url` names the hub's own machine (localhost, 127.0.0.0/8, ::1): Grocy's server cannot reach that address,
 * so the config.php lines built from it would not work (newcomer walkthrough of 1.8.0-rc.1).
 */
export function isLoopbackUrl(url: string): boolean {
  let host: string;
  try {
    host = new URL(url.trim()).hostname.toLowerCase();
  } catch {
    return false;
  }
  return host === "localhost" || host.endsWith(".localhost") || /^127(?:\.\d{1,3}){3}$/.test(host) || host === "[::1]";
}

export function grocyConfigBlock(publicUrl: string): string {
  const base = publicUrl.trim().replace(/\/+$/, "") || "<public-url>";
  return [
    "Setting('FEATURE_FLAG_LABEL_PRINTER', true);",
    `Setting('LABEL_PRINTER_WEBHOOK', '${base}/api/v1/webhook/grocy/label?token=<print-key>');`,
    "Setting('LABEL_PRINTER_RUN_SERVER', true);",
    "Setting('LABEL_PRINTER_HOOK_JSON', true);",
  ].join("\n");
}

export interface LabelPrinter {
  slug: string;
  name: string;
  backend: string;
  enabled: boolean;
}

export const isPagePrinter = (printer: LabelPrinter | undefined): boolean => printer?.backend === "ipp";

export interface LabelPrinterOption {
  id: string;
  label: string;
  /** The group the option is listed under; the empty choice and an unavailable slug have none. */
  section?: string;
}

/**
 * The printers a label can go to: the empty choice first, then the enabled tape printers and the enabled page printers,
 * each under its group (R-281-18). A saved slug that is not among them (disabled, removed) stays in the list under
 * `unavailable(slug)`, so the select still shows what is stored instead of jumping to another printer. `printers` is
 * `null` while the list is not known (loading, or the request failed): then the saved slug is shown as it is, because
 * nothing says it is unavailable.
 */
export function labelPrinterOptions(
  printers: readonly LabelPrinter[] | null,
  current: string,
  emptyLabel: string,
  unavailable: (slug: string) => string,
  groups: { tape: string; page: string },
): LabelPrinterOption[] {
  const enabled = (printers ?? []).filter((p) => p.enabled);
  const usable: LabelPrinterOption[] = [
    ...enabled.filter((p) => !isPagePrinter(p)).map((p) => ({ id: p.slug, label: p.name, section: groups.tape })),
    ...enabled.filter(isPagePrinter).map((p) => ({ id: p.slug, label: p.name, section: groups.page })),
  ];
  const options: LabelPrinterOption[] = [{ id: "", label: emptyLabel }, ...usable];
  if (current !== "" && !usable.some((o) => o.id === current)) {
    options.push({ id: current, label: printers === null ? current : unavailable(current) });
  }
  return options;
}

/** The default decision as the form edits it. */
export interface GrocyDefaultDraft {
  target: "print_now" | "inbox";
  /** A printer slug; `""` is the first enabled tape printer. */
  printer: string;
  sheetType: string;
  /** A content type; `""` is the hub's own layout choice, `KEEP_LAYOUT` a stored layout the form cannot show. */
  layout: string;
  copies: number;
}

export const MAX_DEFAULT_COPIES = 10;

/** The draft value for a stored layout of another kind than `content_type`: unchanged, as opposed to `""` (cleared). */
export const KEEP_LAYOUT = "__stored_layout__";

export const draftOfDefault = (d: Decision): GrocyDefaultDraft => ({
  target: d.target,
  printer: d.printer ?? "",
  sheetType: d.sheet_type ?? "",
  layout: typeof d.layout?.content_type === "string" ? d.layout.content_type : d.layout ? KEEP_LAYOUT : "",
  copies: d.copies,
});

/** A page printer is the one place a sheet type is read: only `print_now` on a named page printer needs one. */
export const defaultNeedsSheetType = (draft: GrocyDefaultDraft, printers: readonly LabelPrinter[] | null): boolean =>
  draft.target === "print_now" && draft.printer !== "" && isPagePrinter(printers?.find((p) => p.slug === draft.printer));

/**
 * The decision the draft says; what the form does not show (`cut`) stays as the server holds it. So does a layout the
 * form cannot show (another kind than `content_type`, the draft says `KEEP_LAYOUT`) until the user picks a content type or the hub's own choice (`""`, which clears it).
 */
export function decisionOfDraft(draft: GrocyDefaultDraft, base: Decision, printers: readonly LabelPrinter[] | null): Decision {
  return {
    ...base,
    target: draft.target,
    printer: draft.target === "print_now" && draft.printer !== "" ? draft.printer : null,
    sheet_type: defaultNeedsSheetType(draft, printers) && draft.sheetType !== "" ? draft.sheetType : null,
    layout: draft.layout === KEEP_LAYOUT ? base.layout : draft.layout !== "" ? { kind: "content_type", content_type: draft.layout } : null,
    copies: draft.copies,
  };
}

export const sameDraft = (a: GrocyDefaultDraft, b: GrocyDefaultDraft): boolean =>
  a.target === b.target && a.printer === b.printer && a.sheetType === b.sheetType && a.layout === b.layout && a.copies === b.copies;

export type GrocyDefaultIssue = "sheet_type_required" | "sheet_type_unavailable";

/** What is wrong with the sheet type: none chosen (the save is blocked) or one that is archived or gone (the hub refuses those labels). `types` is `null` while they are not known. */
export function defaultIssue(draft: GrocyDefaultDraft, printers: readonly LabelPrinter[] | null, types: readonly { key: string; archived_at: string | null }[] | null): GrocyDefaultIssue | undefined {
  if (!defaultNeedsSheetType(draft, printers)) return undefined;
  if (draft.sheetType === "") return "sheet_type_required";
  if (types !== null && !types.some((t) => t.key === draft.sheetType && t.archived_at === null)) return "sheet_type_unavailable";
  return undefined;
}
