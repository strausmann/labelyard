// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";

export function NotFoundPage() {
  const { t } = useLingui();
  return (
    <div>
      <h1 className="text-title font-bold">{t`Page not found`}</h1>
      <p className="mt-2">
        <Link to="/" className="text-link underline underline-offset-2">
          {t`Back to the overview`}
        </Link>
      </p>
    </div>
  );
}
