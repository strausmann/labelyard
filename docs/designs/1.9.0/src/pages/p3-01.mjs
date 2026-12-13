// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-1 — Cart / print inbox with selection (M1, M4, M15). Now = Sun 13 Dec 2026, 11:30.

import { P3CSS, app, cartContent, views } from "../p3lib.mjs";
import { note } from "../lib.mjs";

export default {
  file: "p3-01-cart-inbox",
  title: "P3-1 Cart / print inbox",
  views: ["default", "readonly", "german", "copies"],
  viewSpecs: [{ id: "default" }, { id: "readonly" }, { id: "german" }, { id: "copies", kb: true }],
  css: P3CSS,
  body: () =>
    app({
      content: views(
        {
          default: cartContent({}),
          readonly: cartContent({ ro: true, sel: [1, 2, 3], before: note("info", "This session cannot print.", "You can add items and choose what to print here. Printing needs a print key.") }),
          german: cartContent({ lang: "de" }),
          copies: cartContent({ editId: 3 }),
        },
        {
          default: [
            "The cart page keeps its structure (list left, Print panel right, one column below 1280 px). The list is now the server's print inbox: the same on the phone and the desktop, and other apps can add to it (M1).",
            "Selection (M4): header tri-state box, “Clear selection” while anything is selected, the whole row toggles (not the name link, the copies field or Remove), 44 px targets. The button names count and total in labels, copies included: “Print 7 of 12 labels”. All twelve lines carry one copy here so the example reads literally; the sheet pages use a cart where one line has four copies.",
            "Badges: “from Grocy” means another app parked the line, “Incomplete” is a line whose data is only a name (moved from the old local cart while its source was down). “Expires in 2 days” shows from 3 days on; every line shows when it was added and when it expires. The image line has no usable checkbox until the image print path exists (P5), and says so.",
            "Phone (390 px): printer first, then the list; a sticky bottom bar holds the count, “Clear selection” and the print button.",
          ],
          readonly: ["Read-only session (SSO or Basic bypass downgrade): the list is visible, items can be added and selected, but there is no print button, no copies field and no Remove (M15). The page says printing needs a print key."],
          german: ["German strings, to check text length: “7 von 12 Etiketten drucken”, “Auswahl aufheben”, “Läuft in 2 Tagen ab”. Item names are data and stay as they are."],
          copies: ["The copies field of line 3 has focus on a phone: with the on-screen keyboard open the field and the print bar stay visible. Copies are sent debounced with the line's version."],
        },
      ),
    }),
};
