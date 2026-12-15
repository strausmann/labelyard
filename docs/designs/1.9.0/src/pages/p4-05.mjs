// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-5 — Snipe-IT: scanning a location label lists the assets at that location and prints labels for them (#236).

import { P4CSS, app, badge, crumbsP4, ic, icon, note, pic, statusBadge, views } from "../p4lib.mjs";
import { rowBox, triBox } from "../p3lib.mjs";
import { btn } from "../lib.mjs";

const A = [
  ["laptop", "Laptop, 14 in", "AT-0107", "Dell Latitude 5440", "Deployed"],
  ["monitor", "Monitor, 27 in", "AT-0113", "Dell U2723QE", "Ready to deploy"],
  ["dock", "Docking station", "AT-0121", "Dell WD22TB4", "Deployed"],
  ["router", "Router, rack 2", "AT-0042", "Edge R4", "Deployed"],
  ["cable", "Teal USB-C cable, 2 m", "AT-0188", "Cable CB-C2", "Ready to deploy"],
  ["monitor", "Monitor, 24 in", "AT-0131", "Dell P2422H", "Out for repair"],
];
const SUB = [
  ["dock", "Docking station", "AT-0152", "Dell WD19S", "Ready to deploy", "SH-A01-D03-B"],
  ["cable", "HDMI cable, 1 m", "AT-0160", "Cable HD-1", "Ready to deploy", "SH-A01-D03-B"],
];
const arow = (a, sel, sub = "") => `<li class="arow${sel ? " sel" : ""}"><span class="cb"><span class="box${sel ? " on" : ""}">${sel ? icon("check", 14) : ""}</span></span>${pic(a[0], 44)}<span class="info"><b>${a[1]}</b><span><code>${a[2]}</code> · ${a[3]}${sub ? ` · <span class="loc-name">${sub}</span>` : ""}</span></span><span class="st">${statusBadge(a[4])}</span></li>`;

function locPage({ sel = 3, sub = false, kids = true }) {
  const list = A.map((a, i) => arow(a, i < sel)).concat(sub ? SUB.map((a) => arow(a, false, a[5])) : []);
  const total = list.length;
  return `<div class="col g24">${crumbsP4("Snipe-IT", "Locations", "SH-A01-D03")}
  <header class="row between wrap-row g16"><div class="col g4"><div class="row g12 wrap-row"><h1 class="title wrap"><span class="loc-name">SH-A01-D03</span> — Desk drawer 3</h1>${badge("Location", "plain", "asset")}</div><p class="muted">Office › Shelf A01 · ${total - (sub ? 2 : 0)} assets here · <a href="#">Open in Snipe-IT ${icon("external", 14)}</a></p></div>
  ${btn("Print a label for this location", "", "qr")}</header>
  <div class="selbar" role="region" aria-label="Selection"><span class="row g8">${triBox(sel === 0 ? "off" : sel === total ? "on" : "mixed", "Select all")}<span class="bold">${sel} of ${total} selected</span></span><span class="grow"></span><a class="btn sm" href="#">${icon("cart", 16)}Add to cart</a><a class="btn primary sm" href="#" style="font-size:13px">Print ${sel} labels</a></div>
  <section aria-labelledby="as-h" class="col g8"><div class="row between wrap-row g12"><h2 class="section" id="as-h">Assets here</h2>
    <span class="row g8" role="group"><span class="sw2${sub ? " on" : ""}" role="switch" aria-checked="${sub}" aria-label="Include sub-locations"><i></i></span><span class="bold">Include sub-locations</span></span></div>
    ${sub ? `<p class="small muted">Includes the assets of 2 sub-locations. Their location is shown after each asset.</p>` : ""}
    <ul class="hits">${list.join("")}</ul><p class="small muted">${total} of ${total} shown</p></section>
  ${kids ? `<section class="panel col g8" aria-labelledby="ch-h"><h2 class="section" id="ch-h">Sub-locations</h2><ul class="col g4"><li><a class="btn link-btn" href="#"><span class="loc-name">SH-A01-D03-A</span>&nbsp;— Left tray · 4 assets</a></li><li><a class="btn link-btn" href="#"><span class="loc-name">SH-A01-D03-B</span>&nbsp;— Right tray · 2 assets</a></li></ul></section>` : ""}</div>`;
}
const msg = (title, text, body = "") => `<div class="col g24">${crumbsP4("Snipe-IT", "Locations", "Not found")}<header><h1 class="title">${title}</h1></header>${text}${body}</div>`;

export default {
  file: "p4-05-snipeit-location",
  title: "P4-5 Snipe-IT location scan",
  views: ["default", "sublocations", "several", "notfound", "down"],
  viewSpecs: [{ id: "default" }, { id: "sublocations" }, { id: "several" }, { id: "notfound" }, { id: "down" }],
  css: P4CSS,
  body: () =>
    app({
      active: "Snipe-IT",
      content: views(
        {
          default: locPage({}),
          sublocations: locPage({ sel: 0, sub: true }),
          several: msg("Which location?", `<p class="muted">Two locations in Snipe-IT carry the code <code>SH-A01</code>. Choose the one you scanned.</p>`, `<ul class="hits"><li class="hit"><span class="hthumb"><span class="pic">${ic("image", 22)}</span></span><span class="hmain"><b><span class="loc-name">SH-A01</span> — Shelf A01</b><span class="hfacts">Office › Warehouse · 31 assets</span></span><span class="hact"><a class="btn sm" href="#">Open</a></span></li><li class="hit"><span class="hthumb"><span class="pic">${ic("image", 22)}</span></span><span class="hmain"><b><span class="loc-name">SH-A01</span> — Shelf A01 (old)</b><span class="hfacts">Garage · 3 assets</span></span><span class="hact"><a class="btn sm" href="#">Open</a></span></li></ul>`),
          notfound: msg("No location with this code", note("info", "No location in Snipe-IT has the code “SH-Z99”.", "Snipe-IT was asked and answered. Check the code on the label, or search for the location by name.", "info"), `<div class="row g8 wrap-row">${btn("Search Snipe-IT", "primary", "search")}</div>`),
          down: msg("Snipe-IT could not be reached", note("warn", "The location “SH-A01-D03” could not be looked up.", "Snipe-IT did not answer, so nothing is known about this code. This is not “not found”.", "warn"), `<div class="row g8 wrap-row"><a class="btn" href="#">Try again</a><a class="btn link-btn" href="#">Open the Snipe-IT connection</a></div>`),
        },
        {
          default: [
            "Scanning a location label opens this page (#236): the code <code>SH-A01-D03</code> is resolved by name in Snipe-IT (exact match on the name or on “code — title”). It lists the assets at that location (name, tag, model, status), plus the sub-locations as links.",
            "Printing works like the cart: select some or all (tri-state box in the bar, 44 px rows), then “Add to cart” or print straight away with the usual printer and layout. “Print a label for this location” prints the location's own label.",
            "The count is stated (“3 of 6 selected”, “6 of 6 shown”); a long list is paged and says so.",
          ],
          sublocations: ["“Include sub-locations” is off by default because a room can have hundreds of them. On, the assets of the child locations are added and their location code follows the asset."],
          several: ["Several exact matches: the page asks which one, instead of guessing."],
          notfound: ["Only after a real search: “No location in Snipe-IT has the code …”. This message is never shown for a value that was never sent."],
          down: ["Unreachable or not set up gets its own message, so it cannot be read as “not found”."],
        },
      ),
    }),
};
