// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { FIELD } from "../../shell/SignIn";
import { contentTypesFor, useContentTypeLabel, type MediumContext } from "./apps";
import type { ContentType, LookupApp } from "./cart";

/**
 * The "Layout" choice of an item page and of a list page that prints: what the label shows, among the layouts the app
 * and the medium offer. `dropped` is set when the person's earlier pick is not carried by this tape (#493).
 */
export function ContentTypeSelect({
  app,
  medium,
  value,
  onChange,
  dropped,
}: {
  app: LookupApp;
  medium: MediumContext;
  value: ContentType;
  onChange: (next: ContentType) => void;
  dropped: boolean;
}) {
  const { t } = useLingui();
  const contentLabel = useContentTypeLabel();
  return (
    <label className="flex flex-col gap-1.5">
      <span className="font-bold">{t`Layout`}</span>
      <select className={FIELD} value={value} onChange={(e) => onChange(e.target.value as ContentType)}>
        {contentTypesFor(app, medium).map((c) => (
          <option key={c} value={c}>
            {contentLabel(c)}
          </option>
        ))}
      </select>
      {dropped && <span role="status" className="text-small text-ink-2">{t`This tape does not carry that layout; the label uses ${contentLabel(value)} instead.`}</span>}
    </label>
  );
}
