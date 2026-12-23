// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../../api/client";
import { initI18n } from "../../../i18n";
import { usePrintDialogErrorText } from "./errors";

async function textFor(error: unknown, lang: "en" | "de" = "en") {
  await initI18n(lang);
  const { result } = renderHook(() => usePrintDialogErrorText((i) => `Item ${i + 1}`), {
    wrapper: ({ children }) => <I18nProvider i18n={i18n}>{children}</I18nProvider>,
  });
  return result.current(error);
}

describe("print dialog error words", () => {
  it("a printer held after a device swap says an admin has to confirm it (sheet envelope)", async () => {
    const error = new ApiError(409, "printer-identity-mismatch", "server words", { printer_id: "p1" });
    expect(await textFor(error)).toBe(
      "This printer may be a different device now. An admin has to confirm it on the printer's page first.",
    );
  });

  it("a preview past the hub's render time limit says to try again later (#293), en and de", async () => {
    const error = new ApiError(504, "render-timeout", "server words");
    expect(await textFor(error)).toBe("The preview took too long. Try again later.");
    expect(await textFor(error, "de")).toBe("Die Vorschau hat zu lange gedauert. Versuch es später noch einmal.");
  });

  it("a preview without a free render slot says to try again later (#293), en and de", async () => {
    const error = new ApiError(503, "render-unavailable", "server words");
    expect(await textFor(error)).toBe("The hub cannot draw a preview right now. Try again later.");
    expect(await textFor(error, "de")).toBe(
      "Der Hub kann gerade keine Vorschau zeichnen. Versuch es später noch einmal.",
    );
  });

  it("too many previews, once the preview stopped asking, says to try again, never the code (#339), en and de", async () => {
    const error = new ApiError(429, "too-many-previews", "server words");
    expect(await textFor(error)).toBe("Too many previews right now. Try again in a moment.");
    expect(await textFor(error, "de")).toBe("Gerade laufen zu viele Vorschauen. Versuch es gleich noch einmal.");
  });

  it("a stray insufficient_cells says what to do next, never the code, en and de", async () => {
    const error = new ApiError(409, "insufficient_cells", "server words", { needed: 5, shortfall: 2 });
    expect(await textFor(error)).toBe("The sheet has no room for these labels. Choose a sheet with more free cells, or print fewer labels.");
    expect(await textFor(error, "de")).toBe("Auf dem Bogen ist kein Platz für diese Etiketten. Wähle einen Bogen mit mehr freien Zellen oder drucke weniger Etiketten.");
  });

  it("an ASN label that does not fit the cell says why and what to change, never the code, en and de", async () => {
    const small = new ApiError(422, "asn_label_qr_too_small", "server words");
    expect(await textFor(small)).toBe(
      "This label's text is too long for a QR code the cell can hold at a size a scanner reads. Shorten the prefix or the marker, or choose a sheet type with larger cells.",
    );
    expect(await textFor(small, "de")).toBe(
      "Der Text dieses Etiketts ist zu lang für einen QR-Code, den die Zelle in einer lesbaren Größe aufnehmen kann. Kürze das Präfix oder die Kennung, oder wähle einen Bogentyp mit größeren Zellen.",
    );
    const long = new ApiError(422, "asn_label_text_too_long", "server words");
    expect(await textFor(long)).toBe(
      "This label's text is too long to fit the cell in full. Shorten the prefix or the marker, or choose a sheet type with larger cells.",
    );
    expect(await textFor(long, "de")).toBe(
      "Der Text dieses Etiketts ist zu lang, um vollständig in die Zelle zu passen. Kürze das Präfix oder die Kennung, oder wähle einen Bogentyp mit größeren Zellen.",
    );
  });

  it("an unknown error ends in the fallback, never in the server's words", async () => {
    expect(await textFor(new ApiError(500, null, "HTTP 500"))).toBe("The labels could not be put on the sheet.");
  });
});
