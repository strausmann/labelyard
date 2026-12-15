// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-1 — Free-text search in one integration (#242), thumbnails through the hub image proxy (#28).

import { P4CSS, DELL, app, hit, icon, ic, note, noPic, pageHeadP4, searchInput, views, badge } from "../p4lib.mjs";

const T = {
  en: { label: "Search or enter an ID", hint: "Type at least 2 characters. An asset tag, number or label link opens that item directly.", keys: "to move", open: "to open", count: (n) => `${n} results for “dell”`, sec: "Results" },
  de: { label: "Suchen oder ID eingeben", hint: "Mindestens 2 Zeichen eingeben. Ein Asset-Tag, eine Nummer oder ein Etikettenlink öffnet das Objekt direkt.", keys: "zum Wechseln", open: "zum Öffnen", count: (n) => `${n} Ergebnisse für „dell“`, sec: "Ergebnisse" },
};

function page({ q = "dell", body, lang = "en", kb = false, busy = false, focus = true, ph = false }) {
  const t = T[lang];
  return `<div class="col g24">${pageHeadP4("Snipe-IT")}
  <section class="col g8" aria-labelledby="s-h"><h2 class="sr-only" id="s-h">${t.label}</h2>
    <label class="bold" style="font-size:13px">${t.label}</label>
    ${searchInput(ph ? "" : q, { ph: t.label, focus, kb, busy })}
    <p class="hint" id="s-hint">${t.hint}</p></section>
  ${body}</div>`;
}
const list = (items, de) => `<section class="col g8" aria-labelledby="r-h"><div class="row between wrap-row"><h2 class="section" id="r-h">${de ? T.de.sec : T.en.sec}</h2><span class="small muted" role="status">${(de ? T.de : T.en).count(items.length)}</span></div>
  <ul class="hits" role="listbox" aria-label="Snipe-IT results">${items.map((i) => hit({ ...i, de })).join("")}</ul>
  <p class="hintline only-wide"><span><kbd>↑</kbd> <kbd>↓</kbd> ${(de ? T.de : T.en).keys}</span><span><kbd>Enter</kbd> ${(de ? T.de : T.en).open}</span></p></section>`;
const skeleton = () => `<section class="col g8" aria-busy="true"><h2 class="section">Results</h2><ul class="hits" role="status" aria-label="Searching Snipe-IT">${[0, 1, 2].map(() => `<li class="hit skeleton"><span class="hthumb">${noPic(56)}</span><span class="hmain"><span class="skel" style="width:46%"></span><span class="skel" style="width:78%"></span><span class="skel" style="width:34%"></span></span><span></span></li>`).join("")}</ul><p class="small muted">Searching Snipe-IT…</p></section>`;

export default {
  file: "p4-01-search-one",
  title: "P4-1 Search in one integration",
  views: ["results", "loading", "none", "error", "start", "german"],
  viewSpecs: [{ id: "results", kb: true }, { id: "loading" }, { id: "none" }, { id: "error" }, { id: "start" }, { id: "german" }],
  css: P4CSS,
  body: () =>
    app({
      active: "Snipe-IT",
      content: views(
        {
          results: page({ body: list(DELL(), false), kb: true }),
          loading: page({ body: skeleton(), busy: true }),
          none: page({ q: "dlel", body: `<section class="col g12" aria-live="polite"><div class="panel flat col g8">${ic("image", 28)}<h2 class="section">No results for “dlel”</h2><p class="muted">Snipe-IT has no asset, location or model with this text. Check the spelling, or search for a model, serial number or asset tag.</p></div></section>` }),
          error: page({ body: `<div role="alert">${note("warn", "Snipe-IT could not be reached.", "The search did not get an answer. Nothing was changed. Check the connection in Settings, then search again.", "warn")}</div><div class="row g8 wrap-row"><a class="btn" href="#">Search again</a><a class="btn link-btn" href="#">Open the Snipe-IT connection</a></div>` }),
          start: page({ q: "", focus: true, ph: true, body: `<section class="panel flat col g8"><h2 class="section">Recently opened</h2><ul class="hits" style="background:transparent">${hit({ thumb: noPic(56), title: "Router, rack 2", kind: "Asset", facts: "<code>AT-0042</code> · Edge R4 · SN 1R9A0C3", extra: "" })}${hit({ thumb: noPic(56), title: "Laptop, 14 in", kind: "Asset", facts: "<code>AT-0107</code> · Dell Latitude 5440", extra: "" })}</ul></section>` }),
          german: page({ lang: "de", q: "dell", body: list(DELL(true), true) }),
        },
        {
          results: [
            "The page's one field becomes “Search or enter an ID” (#242). Something that looks like an asset tag, number, label link or <code>loc:…</code> still opens the item directly, with no list. Anything else shows hits as you type (about 300 ms after the last key), at least 2 characters.",
            "A hit shows: thumbnail (hub image proxy, #28), title, kind badge, the decision line (tag, model, serial) and a second line (status badge, location). The whole row opens the item; the cart button on the right adds it without opening. 44 px targets, arrow keys and Enter on a keyboard, the first hit is the active option.",
            "Thumbnails are demo drawings. The browser never gets the integration's address or token: it loads <code>/api/v1/lookup/&lt;integration&gt;/&lt;id&gt;/image</code> from the hub. A hit without an image (fourth row) shows a quiet placeholder, not a broken picture.",
            "Phone with the on-screen keyboard open (390×500 shot): the field stays at the top, the first hits stay visible, the cart buttons are icon-only.",
          ],
          loading: ["Skeleton rows keep the list height steady. The old results stay until the new ones arrive when the query only grows."],
          none: ["No results is a normal answer, not an error: neutral panel, one sentence on what to try. The query is shown in the heading only."],
          error: ["Upstream down: the page says so in plain words, nothing is claimed as “not found”. The query is not echoed in the message (#242)."],
          start: ["Before typing: the field has focus and the hint; the last opened items are offered (browser-local, as today)."],
          german: ["German strings to check text length: “Suchen oder ID eingeben”, “Genauer Treffer”, “In den Warenkorb”. Item names are data and stay."],
        },
      ),
    }),
};
