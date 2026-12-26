// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/client";
import { initI18n } from "../../i18n";
import { useStoredJobErrorText } from "../jobs/jobErrorText";
import { useSheetErrorText } from "./errors";

async function textsFor(code: string, detail: Record<string, unknown> | null, lang: "en" | "de") {
  await initI18n(lang);
  const { result } = renderHook(() => ({ request: useSheetErrorText(), job: useStoredJobErrorText() }), {
    wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
  });
  return {
    request: result.current.request(new ApiError(409, code, "server words", detail)),
    job: result.current.job(`${code}: server words`, detail),
  };
}

const KEY = { held: 160, cap: 160 };

describe("sheet limit words (#473)", () => {
  it.each([
    [
      "sheet_key_limit_reached",
      { ...KEY, scope: "key" },
      "This API key holds 160 active sheets and may hold 160. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält 160 aktive Bögen und darf 160 halten. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_key_limit_reached",
      { ...KEY, scope: "key_type" },
      "This API key holds 160 active sheets of this sheet type and may hold 160. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält 160 aktive Bögen dieses Bogentyps und darf 160 halten. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_key_limit_reached",
      null,
      "This API key holds as many active sheets as it may. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält so viele aktive Bögen, wie er darf. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_limit_reached",
      { cap: 1000, scope: "hub" },
      "The hub is at its limit of 1,000 active sheets. Used-up sheets count too. An admin can discard sheets or raise the limit.",
      "Der Hub hat seine Grenze von 1.000 aktiven Bögen erreicht. Aufgebrauchte Bögen zählen mit. Ein Admin kann Bögen verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_limit_reached",
      { cap: 200, scope: "type" },
      "This sheet type is at its limit of 200 active sheets. Used-up sheets count too. An admin can discard sheets or raise the limit.",
      "Dieser Bogentyp hat seine Grenze von 200 aktiven Bögen erreicht. Aufgebrauchte Bögen zählen mit. Ein Admin kann Bögen verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_limit_reached",
      null,
      "The limit of active sheets is reached. Used-up sheets count too. An admin can discard sheets or raise the limit.",
      "Die Grenze der aktiven Bögen ist erreicht. Aufgebrauchte Bögen zählen mit. Ein Admin kann Bögen verwerfen oder die Grenze erhöhen.",
    ],
    // #473: singular, plural and none.
    [
      "sheet_key_limit_reached",
      { held: 1, cap: 1, scope: "key" },
      "This API key holds 1 active sheet and may hold 1. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält 1 aktiven Bogen und darf 1 halten. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_key_limit_reached",
      { held: 1, cap: 1, scope: "key_type" },
      "This API key holds 1 active sheet of this sheet type and may hold 1. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält 1 aktiven Bogen dieses Bogentyps und darf 1 halten. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_key_limit_reached",
      { held: 0, cap: 1, scope: "key" },
      "This API key holds 0 active sheets and may hold 1. Used-up sheets count too. An admin can discard some of them or raise the limit.",
      "Dieser API-Schlüssel hält 0 aktive Bögen und darf 1 halten. Aufgebrauchte Bögen zählen mit. Ein Admin kann einige davon verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_limit_reached",
      { cap: 1, scope: "hub" },
      "The hub is at its limit of 1 active sheet. Used-up sheets count too. An admin can discard sheets or raise the limit.",
      "Der Hub hat seine Grenze von 1 aktivem Bogen erreicht. Aufgebrauchte Bögen zählen mit. Ein Admin kann Bögen verwerfen oder die Grenze erhöhen.",
    ],
    [
      "sheet_limit_reached",
      { cap: 1, scope: "type" },
      "This sheet type is at its limit of 1 active sheet. Used-up sheets count too. An admin can discard sheets or raise the limit.",
      "Dieser Bogentyp hat seine Grenze von 1 aktivem Bogen erreicht. Aufgebrauchte Bögen zählen mit. Ein Admin kann Bögen verwerfen oder die Grenze erhöhen.",
    ],
  ])("%s %o", async (code, detail, en, de) => {
    expect(await textsFor(code, detail, "en")).toEqual({ request: en, job: en });
    expect(await textsFor(code, detail, "de")).toEqual({ request: de, job: de });
  });
});
