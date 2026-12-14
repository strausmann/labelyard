// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { initI18n } from "../../i18n";
import { useEntryText } from "./useEntryText";

async function failedText(values: Record<string, string>, lang: "en" | "de") {
  await initI18n(lang);
  const { result } = renderHook(() => useEntryText(), {
    wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
  });
  return result.current({ textKey: "job.failed", values: { title: "Box", printer: "QL", ...values } });
}

describe("a failed job's entry (#389)", () => {
  it("says a stored error code in the app's words, with the flags the printer reported", async () => {
    const values = { error: "printer_error: The printer reports an error: jammed", errorDetail: JSON.stringify({ flags: ["jammed"] }) };
    expect(await failedText(values, "en")).toBe("Box failed: The printer reports: Tape jammed — clear it to print. Fix it on the printer and retry.");
    const de = await failedText(values, "de");
    expect(de).not.toMatch(/The printer|jammed/);
  });

  it("an error without a known code keeps the stored text", async () => {
    expect(await failedText({ error: "Printer reported: cover open" }, "en")).toBe("Box failed: Printer reported: cover open");
    expect(await failedText({ error: "weird_code: something odd" }, "en")).toBe("Box failed: weird_code: something odd");
  });
});

describe("a printer the hub could not wire (#401)", () => {
  const text = async (lang: "en" | "de", wiring: string) => {
    await initI18n(lang);
    const { result } = renderHook(() => useEntryText(), {
      wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
    });
    return result.current({ textKey: "printer.not_wired", values: { printer: "Desk inkjet", wiring } });
  };

  it("names the reason in words, never the code", async () => {
    expect(await text("en", "discovery_failed")).toBe("Desk inkjet: Not wired: the printer did not answer when the hub looked for it");
    expect(await text("de", "discovery_failed")).toBe("Desk inkjet: Nicht angebunden: der Drucker hat nicht geantwortet, als der Hub ihn gesucht hat");
  });

  it("says the general sentence for a missing or unknown code", async () => {
    expect(await text("en", "")).toBe("Desk inkjet: Not wired: the hub is not connected to this printer");
    expect(await text("en", "a_future_code")).toBe("Desk inkjet: Not wired: the hub is not connected to this printer");
  });
});

describe("an offline printer (newcomer walkthrough, 1.8.0-rc.1)", () => {
  const text = async (lang: "en" | "de", detail: string) => {
    await initI18n(lang);
    const { result } = renderHook(() => useEntryText(), {
      wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
    });
    return result.current({ textKey: "printer.offline", values: { printer: "Kitchen QL", detail, reasons: "" } });
  };

  it("names an SNMP failure in words, never the exception class", async () => {
    const en = await text("en", "SnmpQueryError");
    expect(en).toContain("No answer over SNMP (UDP 161)");
    expect(en).not.toContain("SnmpQueryError");
    const de = await text("de", "SnmpQueryError");
    expect(de).toContain("Keine Antwort über SNMP (UDP 161)");
    expect(de).not.toContain("SnmpQueryError");
  });
});

describe("the print inbox's entries (P3-11)", () => {
  const text = async (lang: "en" | "de", textKey: string, values: Record<string, string>) => {
    await initI18n(lang);
    const { result } = renderHook(() => useEntryText(), {
      wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
    });
    return result.current({ textKey, values });
  };

  it("says what waits, what expires and what was removed", async () => {
    expect(await text("en", "inbox.waiting", { count: "7" })).toBe("7 labels wait in the print inbox");
    expect(await text("en", "inbox.waiting", { count: "1" })).toBe("1 label waits in the print inbox");
    expect(await text("en", "inbox.expiring", { count: "2", days: "3" })).toBe("2 labels expire in 3 days or less");
    expect(await text("en", "inbox.expiring", { count: "1", days: "1" })).toBe("1 label expires in 1 day or less");
    expect(await text("en", "inbox.expired", { count: "2" })).toBe("2 labels expired and were removed");
    expect(await text("en", "inbox.expired", { count: "" })).toBe("Labels expired and were removed");
  });

  it("says them in German", async () => {
    expect(await text("de", "inbox.waiting", { count: "7" })).toBe("7 Etiketten warten im Druck-Eingang");
    expect(await text("de", "inbox.expiring", { count: "2", days: "3" })).toBe("2 Etiketten laufen in 3 Tagen oder früher ab");
    expect(await text("de", "inbox.expired", { count: "2" })).toBe("2 Etiketten sind abgelaufen und wurden entfernt");
  });
});
