// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { initI18n } from "../../i18n";
import { renderApp, widenAppWaits } from "../../test-utils";
import { mockApi } from "../test-api";
import { asnRoutes, ASN_INFO, numbers, startedSheet } from "./testkit";
import { freeWords, previewWords } from "./text";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });

describe("the groups left out of a long list", () => {
  const cases: [number, string, string][] = [
    [1, "… and 1 more group", "… und 1 weitere Gruppe"],
    [2, "… and 2 more groups", "… und 2 weitere Gruppen"],
    [41, "… and 41 more groups", "… und 41 weitere Gruppen"],
  ];
  for (const [count, en, de] of cases) {
    it(`${count} in both words of both languages`, async () => {
      await initI18n("en");
      expect(previewWords().more(count)).toBe(en);
      expect(freeWords().more(count)).toBe(en);
      await initI18n("de");
      expect(previewWords().more(count)).toBe(de);
      expect(freeWords().more(count)).toBe(de);
    });
  }
});

describe("a started sheet on the job page", () => {
  const cases: [number, string, string][] = [
    [0, "0 free cells of 189", "0 freie Zellen von 189"],
    [1, "1 free cell of 189", "1 freie Zelle von 189"],
    [40, "40 free cells of 189", "40 freie Zellen von 189"],
  ];
  for (const [free, en, de] of cases) {
    for (const language of ["en", "de"] as const) {
      it(`${free} free cells, ${language}, with the date in the hub's zone and the language of the page`, async () => {
        mockApi(asnRoutes({ sheets: [startedSheet({ free_cells: free })] }));
        await renderApp({ path: "/asn/print", info: ASN_INFO, language });
        await userEvent.click(await screen.findByRole("radio", { name: language === "en" ? /Use up a started sheet/ : /Angebrochenen Bogen aufbrauchen/ }));
        const row = (await screen.findByRole("radio", { name: /L4731REV-0004/ })).closest("label")!;
        expect(row).toHaveTextContent(language === "en" ? en : de);
        // 11 Dec 2026 10:00 UTC: "11 Dec 2026" / "11. Dez. 2026", never the US form of the browser.
        expect(row).toHaveTextContent(language === "en" ? "last printed 11 Dec 2026" : "zuletzt gedruckt 11. Dez. 2026");
      });
    }
  }
});

describe("the days of the stale limit and the free gaps in the number line", () => {
  const limits: [number, string][] = [
    [0, "The limit is 0 days"],
    [1, "The limit is 1 day,"],
    [14, "The limit is 14 days"],
  ];
  for (const [days, text] of limits) {
    it(`${days} days`, async () => {
      mockApi(asnRoutes({ numbers: numbers({ stale_days: days, stale: [], stale_total: 0 }) }));
      await renderApp({ path: "/asn", info: ASN_INFO });
      expect(await within(await screen.findByRole("main")).findByText(new RegExp(text))).toBeVisible();
    });
  }

  const gaps: [number, string][] = [
    [0, "0 free gaps"],
    [1, "1 free gap,"],
    [6, "6 free gaps"],
  ];
  for (const [count, text] of gaps) {
    it(`${count} gaps in the label of the number line`, async () => {
      mockApi(asnRoutes({ numbers: numbers({ counts: { assigned: 237, printed: 215, printed_sheets: 2, lost: 2, free: 9546, gaps: count } }) }));
      await renderApp({ path: "/asn", info: ASN_INFO });
      expect(await screen.findByRole("img", { name: new RegExp(text) })).toBeVisible();
    });
  }
});
