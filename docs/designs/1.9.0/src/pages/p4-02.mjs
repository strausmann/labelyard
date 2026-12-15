// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-2 — Search across all integrations (#343), opened from the top-bar search (#320). Results grouped per integration, with decision facts.

import { P4CSS, INTEG, app, hit, icon, ic, noPic, pic, searchInput, views, badge, kindBadge, statusBadge } from "../p4lib.mjs";
import { cartContent } from "../p3lib.mjs";

const G = {
  snipeit: [hit({ thumb: pic("cable"), title: "Teal USB-C cable, 2 m", kind: "Asset", facts: "<code>AT-0188</code> · Cable CB-C2 · SN 5H1J8K0", extra: `${statusBadge("Ready to deploy")}<span class="muted">Storage room</span>`, compact: true })],
  grocy: [hit({ thumb: pic("towel"), title: "Tea towel, teal", kind: "Product", facts: "Product · Kitchen drawer 2", extra: `<span class="muted">Stock: 6 pieces</span>`, compact: true }), hit({ thumb: pic("jar"), title: "Teal tea blend (loose)", kind: "Product", facts: "Product · Pantry shelf", extra: `<span class="muted">Stock: 2 × 100 g</span>`, compact: true })],
  spoolman: [hit({ thumb: pic("spool", 44, { color: "#2D9C9A" }), title: "PETG Teal 1.75 mm", kind: "Spool #41", facts: "PETG · Teal · Example Filaments", extra: `<span class="muted">780 g of 1000 g left</span>`, compact: true }), hit({ thumb: pic("spool", 44, { color: "#4DB6B2" }), title: "PLA Light teal 1.75 mm", kind: "Spool #52", facts: "PLA · Light teal · Example Filaments", extra: `<span class="muted">1000 g of 1000 g left</span>`, compact: true })],
  kept: [hit({ thumb: pic("box"), title: "BOX-031-002", kind: "Container", facts: "Teal storage box · IKEA SAMLA 11 l", extra: `<span class="muted">Garage › Shelf B</span>`, compact: true })],
  paperless: [hit({ thumb: pic("doc"), title: "Invoice 2026-114 · Teal Printing Ltd.", kind: "Document", facts: "Correspondent: Teal Printing Ltd. · 4 Nov 2026", extra: `<span class="muted">Tags: Invoice, Office</span>`, compact: true })],
};
const grp = (k, items, { count, bodyOverride = "" } = {}) => `<section class="group" aria-label="${INTEG[k].name}"><h3 class="ghead"><span class="gic">${icon(INTEG[k].icon, 20)}</span>${INTEG[k].name}<span class="cnt">${count ?? items.length} ${(count ?? items.length) === 1 ? "result" : "results"}</span></h3>${bodyOverride || `<ul class="hits">${items.join("")}</ul>`}</section>`;

const dialog = ({ q, summary, body, kb = false, footer = "", busy = false }) => `<div class="scrim sheet-on-phone" role="dialog" aria-modal="true" aria-labelledby="sd-h"><div class="dialog wide sdlg fullsheet"><header><h2 id="sd-h" class="sr-only">Search</h2><div class="row g8">${searchInput(q, { ph: "Search items in all integrations", kb, busy })}<a class="btn" href="#">Close</a></div><p class="small muted" role="status">${summary}</p></header><div class="body">${body}</div><footer><span class="small muted only-wide"><kbd>↑</kbd> <kbd>↓</kbd> move · <kbd>Enter</kbd> open · <kbd>Esc</kbd> close</span>${footer}</footer></div></div>`;

const back = () => cartContent({});

export default {
  file: "p4-02-search-all",
  title: "P4-2 Search across all integrations",
  views: ["results", "exact", "partial", "loading", "none", "down"],
  modalViews: ["results", "exact", "partial", "loading", "none", "down"],
  viewSpecs: [{ id: "results", kb: true }, { id: "exact" }, { id: "partial" }, { id: "loading" }, { id: "none" }, { id: "down" }],
  css: P4CSS + `.sdlg{width:min(760px,100%)}`,
  body: () =>
    app({
      content: views(
        {
          results: back() + dialog({ q: "teal", kb: true, summary: "7 results in 5 integrations · each result shows what you need to tell it apart", body: `<div class="col g12">${grp("snipeit", G.snipeit)}${grp("grocy", G.grocy)}${grp("spoolman", G.spoolman)}${grp("kept", G.kept)}${grp("paperless", G.paperless)}</div>` }),
          exact: back() + dialog({ q: "AT-0107", summary: "1 exact match · 1 more result", body: `<div class="col g12"><section class="group" aria-label="Exact match"><h3 class="ghead"><span class="gic">${icon("check", 20)}</span>Exact match<span class="cnt">ranked first</span></h3><ul class="hits">${hit({ thumb: pic("laptop"), title: "Laptop, 14 in", kind: "Asset · Snipe-IT", facts: "<code>AT-0107</code> · Dell Latitude 5440 · SN 7XK2Q93", extra: `${statusBadge("Deployed")}<span class="muted">Office · Desk 4</span>`, active: true, exact: true })}</ul></section>${grp("paperless", [hit({ thumb: pic("doc"), title: "Warranty letter · Dell Latitude 5440", kind: "Document", facts: "Mentions AT-0107 · 18 Mar 2025", extra: "", compact: true })])}</div>` }),
          partial: back() + dialog({ q: "teal", summary: "5 results in 4 of 5 integrations", body: `<div class="col g12"><div class="note info" role="status">${icon("info", 18)}<div class="body"><strong>Grocy did not answer in time.</strong><span>The other integrations are shown. <a href="#">Search Grocy again</a></span></div></div>${grp("snipeit", G.snipeit)}${grp("spoolman", G.spoolman)}${grp("kept", G.kept)}${grp("paperless", G.paperless)}<section class="group" aria-label="Grocy"><h3 class="ghead"><span class="gic">${icon("cart", 20)}</span>Grocy<span class="cnt faint">no answer</span></h3><p class="calm">${icon("warn", 18)}Not searched this time. This is not “no results”.</p></section></div>` }),
          loading: back() + dialog({ q: "teal", busy: true, summary: "Searching 5 integrations…", body: `<div class="col g12">${grp("snipeit", G.snipeit)}${grp("spoolman", G.spoolman)}<section class="group" aria-busy="true" aria-label="Grocy"><h3 class="ghead"><span class="gic">${icon("cart", 20)}</span>Grocy<span class="cnt">searching…</span></h3><ul class="hits"><li class="hit compact skeleton"><span class="hthumb">${noPic(44)}</span><span class="hmain"><span class="skel" style="width:50%"></span><span class="skel" style="width:70%"></span></span><span></span></li></ul></section><section class="group" aria-busy="true" aria-label="Kept"><h3 class="ghead"><span class="gic">${icon("archive", 20)}</span>Kept<span class="cnt">searching…</span></h3><ul class="hits"><li class="hit compact skeleton"><span class="hthumb">${noPic(44)}</span><span class="hmain"><span class="skel" style="width:40%"></span><span class="skel" style="width:60%"></span></span><span></span></li></ul></section></div>` }),
          none: back() + dialog({ q: "zqx", summary: "No results in 5 integrations", body: `<div class="panel flat col g8">${ic("image", 28)}<h3 class="section">No results for “zqx”</h3><p class="muted">Nothing in Snipe-IT, Grocy, Spoolman, Kept or Paperless. Try fewer letters, a model or an asset tag.</p></div>` }),
          down: back() + dialog({ q: "teal", summary: "No integration answered", body: `<div class="note warn" role="alert">${icon("warn", 18)}<div class="body"><strong>No integration could be reached.</strong><span>Nothing was searched. The hub may have lost its network, or the integrations are not set up. <a href="#">Open Settings › Integrations</a></span></div></div>` }),
        },
        {
          results: [
            "One query searches every set-up integration in parallel (bounded); a group per integration with its icon, name and result count (#343). A group without hits is left out of the list but counted in the summary. Nothing is cut silently: each group says its count; “Show all 12” appears when a group has more hits than shown.",
            "Each hit carries the facts to decide which object is meant: Snipe-IT tag, model, serial, status, location; Grocy product, location, stock; Spoolman material, colour, vendor, grams left; Kept place; Paperless correspondent and date. Same facts as the details on the item page (#244). The whole row opens the item; the cart button adds it.",
            "Opened from the top-bar search (#320). On a phone it is a full-height sheet; with the on-screen keyboard open (390×500 shot) the field and the first group stay visible and the list scrolls inside the sheet.",
          ],
          exact: ["An exact id, tag or label-link match is ranked first and says so, above the groups."],
          partial: ["An integration that does not answer is a calm notice with a way to retry, not an error page. The group says “no answer” so it cannot be read as “no results”."],
          loading: ["Groups appear as each integration answers. Waiting groups show one skeleton row."],
          none: ["No results is a plain answer."],
          down: ["Only when every integration fails is the page-level warning shown."],
        },
      ),
    }),
};
