// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-3 — Scan to sheet (M3): the sheet page's new action, the cart state it leads to, and the empty-inbox variant.

import { badge, btn, icon, note } from "../lib.mjs";
import { P3CSS, SHEET, app, ic, sheetCart, sheetPicture, views } from "../p3lib.mjs";

const sheetPage = (empty) => `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Sheets</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${SHEET}</span></nav>
  <header class="row between wrap-row g16"><div class="row g12 wrap-row"><h1 class="title mono" style="font-weight:700">${SHEET}</h1>${badge("In use · 20 of 32 cells", "info", "sheets")}</div>${btn("Add labels by hand", "", "plus")}</header>
  ${note("ok", "Sheet scanned just now.", "You scanned this sheet's QR code on this device.", "check")}
  ${
    empty
      ? `<section class="panel col g12" aria-labelledby="pi-h"><h2 class="section" id="pi-h">Print inbox</h2><p class="muted">The print inbox is empty, so there is nothing to put on this sheet. Add items from an item page, or let another app park labels, then scan again.</p><div class="row g8 wrap-row">${btn("Open the cart", "", "cart")}</div></section>`
      : `<section class="panel col g12 inboxact" aria-labelledby="pi-h"><h2 class="section" id="pi-h">Print inbox</h2><p class="muted">15 labels wait in the print inbox, 7 of them parked by Grocy. Your selection on this device (12 labels) is placed on this sheet; 9 fit now.</p>
        <div class="row g8 wrap-row"><a class="btn primary" href="#">${ic("inbox", 20)}Print the inbox onto this sheet (15 labels)</a>${btn("Choose what to print", "", "cart")}</div></section>`
  }
  <div class="split-wide wide-side"><section class="panel col g12" aria-label="Cells">${sheetPicture({ plain: true })}</section>
    <section class="panel col g12" aria-labelledby="sd-h"><h2 class="section" id="sd-h">Sheet</h2><dl class="kv"><dt>Sheet type</dt><dd>L4736 · 4 × 8 cells</dd><dt>Created</dt><dd>Fri 4 Dec 2026, 10:12</dd><dt>Last printed</dt><dd>Fri 11 Dec 2026, 16:02 on Office page printer</dd><dt>Cells</dt><dd>20 used · 3 reserved · 9 free</dd><dt>Tray</dt><dd>Tray 1</dd></dl></section></div></div>`;

export default {
  file: "p3-03-scan-to-sheet",
  title: "P3-3 Scan to sheet",
  views: ["sheet", "sheet-empty", "cart"],
  viewSpecs: [{ id: "sheet" }, { id: "sheet-empty" }, { id: "cart" }],
  css: P3CSS + `.inboxact{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}.inboxact .btn.primary{height:48px}`,
  body: () =>
    app({
      tab: "Sheets",
      content: views(
        { sheet: sheetPage(false), "sheet-empty": sheetPage(true), cart: sheetCart({ scanned: true }) },
        {
          sheet: [
            "Scanning a sheet's QR code still opens the sheet page (the scan resolver is synchronous and cannot read the inbox). The sheet page gains a prominent “Print the inbox onto this sheet (N labels)” action when the inbox is not empty; it leads to /cart?sheet=" + SHEET + ". The extra tap keeps the sheet's own status and notices in view.",
            "The label count in the button is the whole inbox (15 labels); the text under the heading says what will be placed: the device's selection, and how many fit.",
          ],
          "sheet-empty": ["Empty inbox: no action, and a plain explanation of what to do."],
          cart: ["The state after the tap: the sheet is preselected (a note says the sheet was scanned), the page printer that last printed onto it is chosen, the preview is already built from the current selection. One more tap on the bar prints."],
        },
      ),
    }),
};
