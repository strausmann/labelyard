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

  it("a refused ASN job says what to do, en and de, never the code or the server's words", async () => {
    const cases: [string, string, string][] = [
      [
        "asn_number_taken",
        "A number of this page is held or assigned now, so the page cannot be printed again. Nothing was reserved.",
        "Eine Nummer dieser Seite wird jetzt vom Hub gehalten oder ist in Paperless vergeben, daher lässt sich die Seite nicht noch einmal drucken. Es wurde nichts reserviert.",
      ],
      [
        "asn_series_changed",
        "The connection or the series of these labels was changed or removed after they were made, so the same labels cannot be printed again. Print a new page.",
        "Die Verbindung oder die Serie dieser Etiketten wurde nach dem Druck geändert oder entfernt, daher lassen sich dieselben Etiketten nicht noch einmal drucken. Drucke eine neue Seite.",
      ],
      [
        "asn_preview_stale",
        "This list is out of date: a number is taken, or the cells of the sheet changed since you looked. Look at the new list and print again.",
        "Diese Liste ist veraltet: Eine Nummer ist vergeben, oder die Zellen des Bogens haben sich geändert, seit du nachgesehen hast. Sieh dir die neue Liste an und drucke erneut.",
      ],
      [
        "asn_previewed_invalid",
        "The list of numbers is not valid. Ask for a new preview.",
        "Die Liste der Nummern ist ungültig. Erstelle eine neue Vorschau.",
      ],
      [
        "asn_reading",
        "The numbers of this series are still being read from Paperless. Try again in a moment.",
        "Die Nummern dieser Serie werden noch aus Paperless gelesen. Versuche es gleich noch einmal.",
      ],
      [
        "asn_series_exhausted",
        "This series has no free numbers left. Widen the range of the series or use another series.",
        "Diese Serie hat keine freien Nummern mehr. Erweitere den Bereich der Serie oder nimm eine andere Serie.",
      ],
      [
        "asn_series_short",
        "This series has fewer free numbers left than this job needs. Ask for fewer labels or widen the range of the series.",
        "Diese Serie hat weniger freie Nummern, als dieser Auftrag braucht. Wähle weniger Etiketten oder erweitere den Bereich der Serie.",
      ],
      [
        "asn_sheet_full",
        "This sheet has no free cell left. Choose another sheet or prepare a new one. If you pressed twice, the first request is printing.",
        "Auf diesem Bogen ist keine Zelle mehr frei. Wähle einen anderen Bogen oder bereite einen neuen vor. Hast du zweimal gedrückt, wird die erste Anfrage gerade gedruckt.",
      ],
      [
        "asn_sheet_not_usable",
        "This sheet cannot take ASN labels. Choose an active ASN sheet of the chosen sheet type.",
        "Dieser Bogen kann keine ASN-Etiketten aufnehmen. Wähle einen aktiven ASN-Bogen des gewählten Bogentyps.",
      ],
    ];
    for (const [code, en, de] of cases) {
      const error = new ApiError(409, code, "server words");
      expect(await textFor(error)).toBe(en);
      expect(await textFor(error, "de")).toBe(de);
    }
  });

  it("a short or used-up series gives the advice its kind of job can follow, en and de", async () => {
    const short = (fill: string) =>
      new ApiError(422, "asn_series_short", "server words", { exhausted: false, available: 2, requested: 5, mode: "fill_gaps", fill });
    // A started sheet has no count to lower; a whole new sheet can be asked for with a count.
    expect(await textFor(short("use_up"))).toBe(
      "This series has fewer free numbers left than this sheet has free cells. Choose a sheet with fewer free cells, prepare a new sheet with a count, or widen the range of the series.",
    );
    expect(await textFor(short("use_up"), "de")).toBe(
      "Diese Serie hat weniger freie Nummern, als dieser Bogen freie Zellen hat. Wähle einen Bogen mit weniger freien Zellen, bereite einen neuen Bogen mit einer Anzahl vor oder erweitere den Bereich der Serie.",
    );
    expect(await textFor(short("complete"))).toBe(
      "This series has fewer free numbers left than a whole sheet takes. Prepare a sheet with a count instead, or widen the range of the series.",
    );
    expect(await textFor(short("complete"), "de")).toBe(
      "Diese Serie hat weniger freie Nummern, als ein ganzer Bogen braucht. Bereite stattdessen einen Bogen mit einer Anzahl vor oder erweitere den Bereich der Serie.",
    );
    expect(await textFor(short("count"))).toBe(
      "This series has fewer free numbers left than this job needs. Ask for fewer labels or widen the range of the series.",
    );
    const exhausted = new ApiError(422, "asn_series_exhausted", "server words", { exhausted: true, available: 0, requested: 5, mode: "continue", fill: "count" });
    expect(await textFor(exhausted)).toBe(
      "Nothing is left above the highest number of this series. If gaps are left below it, fill them instead. Otherwise widen the range of the series or use another series.",
    );
    expect(await textFor(exhausted, "de")).toBe(
      "Über der höchsten Nummer dieser Serie ist nichts mehr frei. Sind darunter noch Lücken frei, fülle sie stattdessen. Sonst erweitere den Bereich der Serie oder nimm eine andere Serie.",
    );
  });

  it("a count above the room names the room, and still reads well without it, en and de", async () => {
    const withRoom = new ApiError(422, "asn_count_above_room", "server words", { field: "count", room: 188 });
    expect(await textFor(withRoom)).toBe(
      "This sheet cannot take that many labels. Choose a smaller number (188 at most) or a sheet type with more cells.",
    );
    expect(await textFor(withRoom, "de")).toBe(
      "Auf diesen Bogen passen nicht so viele Etiketten. Wähle eine kleinere Anzahl (höchstens 188) oder einen Bogentyp mit mehr Zellen.",
    );
    // A sheet type whose cells are all taken by its own code: no number can be named, so none is.
    const none = new ApiError(422, "asn_count_above_room", "server words", { field: "count", room: 0 });
    expect(await textFor(none)).toBe(
      "A sheet of this type has no free cell for a label. Choose a sheet type with more cells.",
    );
    expect(await textFor(none, "de")).toBe(
      "Auf einen Bogen dieses Typs passt kein Etikett. Wähle einen Bogentyp mit mehr Zellen.",
    );
    const bare = new ApiError(422, "asn_count_above_room", "server words");
    expect(await textFor(bare)).toBe(
      "This sheet cannot take that many labels. Choose a smaller number or a sheet type with more cells.",
    );
    expect(await textFor(bare, "de")).toBe(
      "Auf diesen Bogen passen nicht so viele Etiketten. Wähle eine kleinere Anzahl oder einen Bogentyp mit mehr Zellen.",
    );
  });

  it("an unknown error ends in the fallback, never in the server's words", async () => {
    expect(await textFor(new ApiError(500, null, "HTTP 500"))).toBe("The labels could not be put on the sheet.");
  });
});
