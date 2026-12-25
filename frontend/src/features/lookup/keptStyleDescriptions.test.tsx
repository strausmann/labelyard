// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it } from "vitest";
import { i18n, initI18n } from "../../i18n";
import { useKeptStyleDescriptions } from "./keptStyle";

// The Tower is stacked by nature, but on a sheet cell Automatic draws it unturned and an explicit
// "across" turns the cell so the Tower falls back; on tape of 12 mm and narrower the Kept style is
// drawn. "Always across" was wrong in both words and in every language.
for (const [lang, stacked] of [
  ["en", "Always stacked."],
  ["de", "Immer gestapelt."],
] as const) {
  it(`the Tower's description says it is always stacked (${lang})`, async () => {
    await initI18n(lang);
    const wrapper = ({ children }: { children: ReactNode }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>;
    const { result } = renderHook(() => useKeptStyleDescriptions(), { wrapper });
    expect(result.current.tower).toContain(stacked);
    expect(result.current.tower).not.toMatch(/across|quer/i);
  });
}
