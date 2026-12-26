// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { LayoutOptions } from "../layout/ql";
import { DEFAULT_CONTENT_TYPE, isSpoolLabel, useAppName, useContentTypeLabel, useUsesServerDefaults } from "./apps";
import { keptStyleLayout, type KeptStyleLayout } from "./keptStyle";
import { labelDefaultsOf, useLookup, usePreviewImage, type LookupResult } from "./api";
import type { CartItem, ContentType } from "./cart";
import { LabelPreview } from "./LabelPreview";

/**
 * One label as the layout will print it, drawn by the hub from a fresh lookup (the cart, the spool list). The print looks
 * the item up again, so this is a close picture.
 */
export function ItemPreview({ item, tapeMm, layout }: { item: Pick<CartItem, "app" | "id" | "name"> & { content_type?: ContentType }; tapeMm: number; layout: LayoutOptions | undefined }) {
  const { t } = useLingui();
  const contentTypeLabel = useContentTypeLabel();
  const lookup = useLookup(item.app, item.id);
  const appName = useAppName()(item.app);
  const usesServerDefaults = useUsesServerDefaults()(item.app);
  const name = item.name;
  // No layout given to an app whose labels the hub formats (Kept): the print draws the item's own style, so this does
  // too, built as the item page builds it. Without the item's facts there is only the classic layout of its kind.
  const asPrinted = usesServerDefaults && item.content_type === undefined;
  const defaults = lookup.data ? labelDefaultsOf(lookup.data) : null;
  const kept =
    asPrinted && item.app === "kept" && defaults?.hasFacts
      ? keptStyleLayout(defaults.style, defaults.orientation ?? "auto", { content_type: defaults.contentType, layout_preset: defaults.preset })
      : undefined;
  const contentType: ContentType = item.content_type ?? (kept ? "kept_label" : defaults?.contentType) ?? DEFAULT_CONTENT_TYPE;
  const kind = contentTypeLabel(contentType);
  return (
    <section aria-label={t`Preview of ${name}`} className="flex flex-col gap-2">
      {lookup.data ? (
        <PreviewImage
          item={lookup.data}
          contentType={contentType}
          tapeMm={tapeMm}
          // A Kept style carries its own direction and arrangement: nothing of the printer's layout travels with it.
          layout={isSpoolLabel(contentType) || kept ? undefined : layout}
          kept={kept}
        />
      ) : (
        <p role={lookup.isError ? undefined : "status"} className="text-ink-2">
          {lookup.isError ? t`No preview available.` : t`Drawing the label…`}
        </p>
      )}
      <p className="text-small text-ink-2">{asPrinted ? t`As ${appName} prints it, for example ${name}.` : t`${kind}, for example ${name}.`}</p>
    </section>
  );
}

function PreviewImage({ item, contentType, tapeMm, layout, kept }: { item: LookupResult; contentType: ContentType; tapeMm: number; layout: LayoutOptions | undefined; kept: KeptStyleLayout | undefined }) {
  return <LabelPreview preview={usePreviewImage(item, contentType, tapeMm, true, layout, kept)} layout={layout} />;
}
