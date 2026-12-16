// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { i18n, initI18n } from "../../../i18n";
import { useLogWords } from "./words";

const REASONS = ["signature_missing", "signature_malformed", "signature_mismatch", "timestamp_stale", "secret_not_set", "delivery_id_invalid", "payload_invalid", "rules_changed_partial", "delivery_incomplete", "copies_too_many", "admission_busy", "rate_limited", "storage_failed", "inbox_full", "web_address_required", "kept_label_printer_unavailable", "kept_label_sheet_type_unavailable"];

const words = async (language: "en" | "de") => {
  await initI18n(language);
  const wrapper = ({ children }: { children: ReactNode }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>;
  return renderHook(() => useLogWords(), { wrapper }).result.current;
};

describe("the log words of the Kept webhook", () => {
  it("the log words include test, the new reasons and rules_changed_partial in en and de", async () => {
    // One i18n instance serves both languages, so the English words are read before the language is switched.
    const en = await words("en");
    const english = Object.fromEntries(REASONS.map((reason) => [reason, en.reason(reason)]));
    const englishTest = en.outcome("test");
    const englishPartial = en.reason("rules_changed_partial");
    const de = await words("de");
    expect(englishTest).toBe("Test");
    expect(de.outcome("test")).toBe("Test");
    const seen = new Set<string>();
    for (const reason of REASONS) {
      const german = de.reason(reason);
      const sentence = english[reason]!;
      // A sentence, not the code; German is not English; every reason has its own sentence.
      expect(sentence, reason).not.toBe(reason);
      expect(german, reason).not.toBe(reason);
      expect(german, reason).not.toBe(sentence);
      expect(seen.has(sentence), reason).toBe(false);
      seen.add(sentence);
    }
    expect(englishPartial).toMatch(/rules changed/);
    expect(english.delivery_incomplete).toMatch(/Check the printer first.*as a new print/);
    expect(english.delivery_incomplete).not.toMatch(/only what is missing/);
    expect(de.reason("timestamp_stale")).toBe("Die Signatur ist zu alt oder zu neu. Prüfe, ob beide Uhren richtig gehen.");
  });

  it("any other reason stays as the hub wrote it, so Grocy's own reasons read as before", async () => {
    const en = await words("en");
    expect(en.reason("Key not valid")).toBe("Key not valid");
    expect(en.outcome("accepted")).toBe("Accepted");
    expect(en.labelNow({ final_status: { items: [], jobs: [] }, reason: "signature_mismatch" } as never)).toBe("The signature does not match. Check the secret in Kept.");
  });
});

const KEPT_CODES = ["kept_label_disabled", "invalid_signature", "json_required", "body_too_large", "delivery_id_invalid", "kept_label_invalid", "kept_copies_too_many", "web_address_required", "kept_rules_changed", "kept_delivery_incomplete", "rate_limit_exceeded", "kept_label_failed", "kept_label_printer_unavailable", "kept_label_sheet_type_unavailable", "admission_busy", "rate_limited", "storage_failed", "inbox_full"];

describe("the words of a Kept delivery reason", () => {
  it("every code the route can answer is a sentence in en and de, an unknown code gets the generic sentence", async () => {
    const en = await words("en");
    const english = Object.fromEntries(KEPT_CODES.map((code) => [code, en.keptReason(code)]));
    const englishGeneric = en.keptReason("some_new_code");
    const de = await words("de");
    for (const code of KEPT_CODES) {
      expect(english[code], code).not.toBe(code);
      expect(de.keptReason(code), code).not.toBe(code);
      expect(de.keptReason(code), code).not.toBe(english[code]);
    }
    expect(englishGeneric).not.toBe("some_new_code");
    expect(englishGeneric).toMatch(/not handled/);
    expect(de.keptReason("some_new_code")).not.toBe(englishGeneric);
    expect(de.keptReason("some_new_code")).not.toBe("some_new_code");
  });
});
