// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-3 — Item page with the details from the integration before printing (#244), image through the hub image proxy (#28). Decision D10: person names hidden by default.

import { P4CSS, app, badge, btn, ic, icon, noPic, pic, statusBadge, views } from "../p4lib.mjs";
import { field, input, select, stepper } from "../lib.mjs";
import { labelThumb } from "../p3lib.mjs";

const hiddenPerson = `<span class="hidden-val"><span class="dots" aria-hidden="true">••••••</span>${badge("Hidden", "plain", "lock")}</span><br><span class="small muted">Person names are hidden for Snipe-IT. An admin can show them under Settings › Integrations › Snipe-IT.</span>`;
const rows = (o) => {
  const r = [
    ["Asset tag", `<code>AT-0107</code>`],
    ["Model", "Dell Latitude 5440"],
    ["Manufacturer", "Dell"],
    ["Serial", `<code>7XK2Q93</code>`],
    ["Category", "Laptops"],
    ["Status", statusBadge("Deployed")],
    ["Assigned to", o.shown ? `<span class="row g8 wrap-row">Sam Example <span class="muted small">(checked out 3 Nov 2026)</span></span>` : hiddenPerson],
    ["Location", "Office · Desk 4 <span class=\"muted small\">(default: Office)</span>"],
  ];
  if (!o.lean) r.push(["Company", "Example Co."], ["Supplier", "Example Supply GmbH"], ["Purchased", "14 Mar 2025 · EUR 1,249.00"], ["Last audit", "2 Oct 2026"], ["Next audit", "2 Apr 2027"]);
  return r;
};

function itemPage({ shown = false, lean = false, picState = "ok" }) {
  const picture = picState === "ok" ? pic("laptop", 72) : noPic(72, "image", picState === "err" ? "Image could not be loaded" : "No image");
  const all = rows({ shown, lean });
  const kv = all.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
  return `<div class="col g24">
  <header class="itemhead">${picture}<div class="col g4"><h1 class="title wrap">Laptop, 14 in</h1><p class="muted row g8 wrap-row">Snipe-IT · <code>AT-0107</code> · <a href="#">Open in Snipe-IT ${icon("external", 14)}</a></p></div></header>
  ${picState === "err" ? `<div class="note info" role="status">${icon("info", 18)}<div class="body"><span>The image could not be loaded from Snipe-IT. Everything else is shown.</span></div></div>` : ""}
  <div class="idgrid">
    <section class="panel col g12 a-prev" aria-labelledby="pv-h"><h2 class="section" id="pv-h">Preview</h2>${labelThumb({ title: "Laptop, 14 in", l2: "Asset AT-0107", l3: "Dell Latitude 5440", seed: "AT-0107", w: 260, h: 84 })}<p class="small muted">Layout: QR code with three lines, tape 24 mm.</p></section>
    <section class="panel col g16 a-print" aria-labelledby="pr-h"><h2 class="section" id="pr-h">Print</h2>
      ${field("Printer", select("Tape printer 1 (P-touch)"), "Ready · Tape 24 mm")}
      ${field("Layout", select("QR code with three lines"))}
      ${field("Copies", stepper("1", "×"))}
      <div class="row g8 wrap-row"><a class="btn primary" href="#">Print 1 label</a><a class="btn" href="#">${icon("cart", 18)}Add to cart</a></div></section>
    <section class="panel col g8 a-det" aria-labelledby="dt-h"><div class="row between wrap-row"><h2 class="section" id="dt-h">Details from Snipe-IT</h2><span class="small muted">Fresh from Snipe-IT, just now</span></div><dl class="kvx">${kv}</dl>
      ${lean ? `<p class="small muted">Fields Snipe-IT has no value for are left out.</p>` : ""}</section>
  </div></div>`;
}

export default {
  file: "p4-03-item-details",
  title: "P4-3 Item page with details",
  views: ["hidden", "shown", "noimage", "imgerror"],
  viewSpecs: [{ id: "hidden" }, { id: "shown" }, { id: "noimage" }, { id: "imgerror" }],
  css: P4CSS,
  body: () =>
    app({
      active: "Snipe-IT",
      content: views(
        {
          hidden: itemPage({}),
          shown: itemPage({ shown: true }),
          noimage: itemPage({ picState: "none", lean: true }),
          imgerror: itemPage({ picState: "err" }),
        },
        {
          hidden: [
            "New “Details from Snipe-IT” panel (#244) with the fixed fields of the integration: tag, model, manufacturer, serial, category, status, assignment, location (current and default), company, supplier, purchase date and cost, last and next audit. Built per integration from fixed fields, not a dump of the upstream record; money and dates follow the locale.",
            "<strong>D10:</strong> the person field (“Assigned to”) is hidden by default. The row stays, so the operator sees that there is something, with the value masked and one sentence on where an admin can change it. The status badge still says “Deployed”. The switch is per integration, in Settings (P4-4).",
            "The picture comes through the hub image proxy (#28): server-side fetch with the integration's token, size cap, cache; the browser never sees the upstream address or key. It sits next to the title so it is the first thing that confirms the right object.",
            "Order on a phone: title and picture, Preview, Print, then the details. The print controls are never pushed down by the details. On a wide screen Preview and Details stand left, Print right (as today).",
          ],
          shown: ["Switch on: the same row shows the name and when it was checked out. Nothing else changes. Names are demo data."],
          noimage: ["No image from the integration: a calm dashed placeholder, same size, no broken-image icon. Fields without a value are omitted, never shown as “None” (acceptance of #244): this asset has no company, supplier, purchase or audit data."],
          imgerror: ["The image proxy failed (upstream error or not an image): placeholder plus one quiet line. The details and printing are unaffected."],
        },
      ),
    }),
};
