// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-6 — Kept (#173, read-only): the agreed container label, 62 mm roll, QR plus three lines, two copies per box.

import { P4CSS, app, badge, btn, ic, icon, kindBadge, note, pic, views } from "../p4lib.mjs";
import { qr } from "../p3lib.mjs";
import { field, select, stepper } from "../lib.mjs";

const U = 5; // px per mm on screen for the close-up
const label = ({ qrSeed, l1, l2, l3, h = 17 }) => `<div class="truelabel" style="--u:${U}px;width:${62 * U}px;height:${h * U}px;gap:${U * 1.5}px;padding:0 ${U * 1.5}px">${qr(qrSeed, 13 * U)}<div class="col" style="gap:0;min-width:0"><b style="font-size:${U * 4.2}px;line-height:1.05;white-space:nowrap">${l1}</b><span style="font-size:${U * 2.9}px;line-height:1.15;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${l2}</span><span style="font-size:${U * 2.1}px;line-height:1.2;color:#4A463F;white-space:nowrap">${l3}</span></div></div>`;
const dims = (l) => `<div class="col g4" style="width:${62 * U + 2}px;max-width:100%"><div class="dim"><span>62 mm</span><i></i></div><div class="row g8">${l}<div class="dimv" style="height:${17 * U}px"><span>17 mm</span><i></i></div></div></div>`;

const KINDS = {
  container: { title: "BOX-022-001", sub: "Kept · Container", qr: "kept:7KQ4MZ", l1: "BOX-022-001", l2: "IKEA SAMLA 22 l", l3: "Kept 7KQ-4MZ", badge: "Container", note: "Agreed format, tested on a QL-820NWB. Two copies per box, one for each side.", copies: 2, loc: "Garage › Shelf B", status: "agreed" },
  place: { title: "Shelf B", sub: "Kept · Place", qr: "kept:3PD8RX", l1: "Shelf B", l2: "Garage › Workshop", l3: "Kept 3PD-8RX", badge: "Place", note: "Proposed: the place's name and its path (decision of 23 Nov 2026).", copies: 1, loc: "Garage › Workshop", status: "proposed" },
  thing: { title: "Cordless drill", sub: "Kept · Thing", qr: "kept:9WM2LC", l1: "Cordless drill", l2: "In BOX-022-001", l3: "Kept 9WM-2LC", badge: "Thing", note: "Proposed: the thing's name and where it is (decision of 23 Nov 2026).", copies: 1, loc: "Garage › Shelf B › BOX-022-001", status: "proposed" },
};

function page(k) {
  const d = KINDS[k];
  const map = k === "container" ? [["QR code", "<code>&lt;Kept address&gt;/l/&lt;short code&gt;</code>, the /l/ address Kept prints itself", "https://kept.example/l/7KQ4MZ"], ["Line 1 (large)", "name of the thing", "BOX-022-001"], ["Line 2 (medium)", "brand and model; a leading “Box ” and a size in brackets are dropped", "IKEA SAMLA 22 l"], ["Line 3 (small)", "“Kept ” and the printed short code", "Kept 7KQ-4MZ"]] : null;
  return `<div class="col g24"><header class="col g4"><div class="row g12 wrap-row"><h1 class="title wrap">${d.title}</h1>${badge(d.badge, "plain", "archive")}${d.status === "proposed" ? badge("Proposed", "warn", "pencil") : ""}</div><p class="muted">${d.sub} · ${d.loc} · <a href="#">Open in Kept ${icon("external", 14)}</a></p></header>
  <div class="idgrid">
   <section class="panel col g12 a-prev" aria-labelledby="pv-h"><h2 class="section" id="pv-h">Preview</h2>${dims(label({ qrSeed: d.qr, l1: d.l1, l2: d.l2, l3: d.l3 }))}<p class="small muted">${d.note}</p><p class="small muted">Shown 5 px to the millimetre. QL 62 mm roll, “compact” layout, QR code with three lines.</p></section>
   <section class="panel col g16 a-print" aria-labelledby="pr-h"><h2 class="section" id="pr-h">Print</h2>${field("Printer", select("Label printer QL (62 mm roll)"), "Ready · 62 mm continuous")}${field("Layout", select("QR code with three lines · compact"))}${field("Copies", stepper(String(d.copies), "×"), d.copies === 2 ? "Two labels: one for each side of the box." : "")}<div class="row g8 wrap-row"><a class="btn primary" href="#">Print ${d.copies} ${d.copies === 1 ? "label" : "labels"}</a><a class="btn" href="#">${icon("cart", 18)}Add to cart</a></div></section>
   ${map ? `<section class="panel col g8 a-det" aria-labelledby="mp-h"><h2 class="section" id="mp-h">Where each line comes from</h2><dl class="kvx" style="grid-template-columns:9rem minmax(0,1fr)">${map.map((m) => `<dt>${m[0]}</dt><dd>${m[1]}<br><span class="muted small">Example: <code>${m[2]}</code></span></dd>`).join("")}</dl>${note("info", "The place is left off on purpose.", "Boxes move. The QR always opens the current place in Kept.", "info")}</section>` : `<section class="panel col g8 a-det"><h2 class="section">Kept is read-only</h2><p class="muted">The hub reads Kept's data and prints the label. It changes nothing in Kept.</p></section>`}
  </div></div>`;
}

export default {
  file: "p4-06-kept-label",
  title: "P4-6 Kept container label",
  views: ["container", "place", "thing"],
  viewSpecs: [{ id: "container" }, { id: "place" }, { id: "thing" }],
  css: P4CSS,
  body: () => app({ active: "", content: views({ container: page("container"), place: page("place"), thing: page("thing") }, {
    container: [
      "The label the operator approved on a real QL-820NWB (#173): 62 mm continuous roll, compact layout, content type “QR code with three lines”, about 62 × 17 mm, two copies per box (one per side). The preview is drawn at 5 px to the millimetre with the real proportions and the real line sources, on white as printed.",
      "The table shows where each line comes from in Kept, so the operator can check a label without opening Kept. The place is left off on purpose; the QR resolves to the current place.",
      "Open question for the issue (not for this mockup): Kept's “labelPrinted” flag stays false when the hub prints, so Kept would offer the box again under “print unprinted”. Whether the hub marks it is decided in #173.",
    ],
    place: ["The decision of 23 Nov 2026 also prints places and things. Their lines are a proposal on the same layout (marked “Proposed”): a place with its name and path, a thing with its name and where it is."],
    thing: ["Same layout for a thing. A container may also show a contents hint later; the approved container label has none."],
  }) }),
};
