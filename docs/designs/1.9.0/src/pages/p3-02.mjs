// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-2 — Sheet preview from the selection (M5): cell map, "Cell → item" list, next sheet, not printable, snapshot markers.

import { P3CSS, app, sheetCart, views } from "../p3lib.mjs";

export default {
  file: "p3-02-sheet-preview",
  title: "P3-2 Sheet preview from the selection",
  views: ["default", "highlight"],
  viewSpecs: [{ id: "default" }, { id: "highlight" }],
  css: P3CSS,
  body: () =>
    app({
      content: views(
        { default: sheetCart({}), highlight: sheetCart({ hl: 27 }) },
        {
          default: [
            "A page printer is chosen, so the cart page gets the sheet section below the list. Nine of the twelve selected labels fit on sheet L4736-0012 (a 4 × 8 sheet, 20 cells used, 3 reserved). The preview rebuilds, debounced, when the selection, a copies field or an accepted change moves.",
            "The picture and the list agree: cell numbers use the existing cell-number colour; “1 = cell number (not printed)”. Used, reserved, new labels and the sheet ID stay distinct. The list reads “Cell 23 → Grocy · Oat milk”; a line with four copies reads (1/4) to (3/4).",
            "“Next sheet” holds what did not fit, and shows a partly placed line as “1 of 4 copies”: three of its copies are on this sheet, one waits. These stay in the cart and stay selected. “Not printable here” lists a line this sheet type cannot render, with the reason.",
            "“snapshot” marks lines that print from their stored data because the source did not answer (freshness setting “current, with stored data as fallback”).",
            "The button counts placed labels only: “Print 9 of 12 labels onto L4736-0012”. On a phone the bar is sticky and the cell list collapses to its first three rows.",
          ],
          highlight: ["Hovering or focusing a list row (a tap on touch) outlines its cell in the picture, and the other way round: here cell 27 and its row."],
        },
      ),
    }),
};
