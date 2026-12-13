// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-4 — Refresh and diff (M7): summary after a refresh, one changed line with before/after labels and a field diff,
// the stale-version message, and the explanation for the "stored data only" freshness mode.

import { badge, btn, icon, note } from "../lib.mjs";
import { P3CSS, app, cartContent, ic, labelThumb, views } from "../p3lib.mjs";

const FLAGS = { 3: "changed", 5: "changed", 8: "changed", 4: "unreachable", 9: "deleted" };

const banner = (extra = "") => `<section class="panel col g12 refbar" aria-labelledby="rf-h"><div class="row g12 wrap-row between"><h2 class="section" id="rf-h">3 of 12 changed · 1 unreachable · 1 deleted at the source</h2></div>
  <p class="small muted">Refreshed just now. Nothing was changed yet: each line keeps its stored data until you accept the new data. The 5 lines from Grocy and by hand have no source to ask and are not counted as changed.</p>
  <p class="small muted">The print uses current data anyway (Settings › Print inbox: “current, stored data if the source does not answer”). The refresh lets you look at the changes first.</p>
  <div class="row g8 wrap-row"><a class="btn primary" href="#">Accept all changes (3)</a><a class="btn" href="#">Keep all</a></div>${extra}</section>`;

const snapshotBanner = `<div class="note info" role="note">${icon("info", 18)}<div class="body"><strong>Stored data only</strong><span>Printing uses the data stored when each line was added, and never asks the source. Refreshing is the only way that data changes: use “Refresh data”, look at the changes, then accept or keep each one.</span></div></div>`;

const diffRow = (label, a, b) => `<li class="drow"><span class="dl">${label}</span><span class="old">${a}</span><span class="ar">${ic("arrow", 14)}</span><span class="new">${b}</span></li>`;

const dialog = (stale) => `<div class="scrim sheet-on-phone" role="dialog" aria-modal="true" aria-labelledby="dd-h"><div class="dialog wide fullsheet">
  <header class="row between g12"><div class="col g4"><h2 id="dd-h">Router, rack 2</h2><span class="small muted">Snipe-IT · <span class="mono">AT-0042</span></span></div>${badge("2 fields changed", "info", "pencil")}</header>
  <div class="body">
    ${stale ? note("bad", "This item changed since the refresh.", "Refresh again to see the current difference. Nothing was written.", "x") : ""}
    <div class="ba"><figure class="col g8" style="margin:0"><figcaption class="bold">Stored now</figcaption>${labelThumb({ title: "Router, rack 2", l2: "Asset AT-0042", l3: "Location: Rack 2", seed: "AT-0042", w: 250, h: 78 })}</figure>
      <figure class="col g8" style="margin:0"><figcaption class="bold">After accepting</figcaption>${labelThumb({ title: "Router, rack 3 (core)", l2: "Asset AT-0042", l3: "Location: Rack 3", seed: "AT-0042", w: 250, h: 78 })}</figure></div>
    <div class="col g8"><h3 class="bold" style="font-size:15px">Changed fields</h3><ul class="diff">${diffRow("Title", "Router, rack 2", "Router, rack 3 (core)")}${diffRow("Location", "Rack 2", "Rack 3")}</ul><p class="small muted">Only changed fields are listed. The tag and the code are the same.</p></div>
  </div>
  <footer>${stale ? `<a class="btn primary" href="#">${ic("refresh", 18)}Refresh data</a>` : `<a class="btn" href="#">Keep stored data</a><a class="btn primary" href="#">Accept</a>`}<a class="btn link-btn" href="#">Close</a></footer></div></div>`;

export default {
  file: "p3-04-refresh-diff",
  title: "P3-4 Refresh and diff",
  views: ["summary", "detail", "stale", "snapshot"],
  modalViews: ["detail", "stale"],
  viewSpecs: [{ id: "summary" }, { id: "detail" }, { id: "stale" }, { id: "snapshot" }],
  css: P3CSS + `.ba{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}@media(max-width:639px){.ba{grid-template-columns:minmax(0,1fr)}}
  .diff{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:var(--r-2);overflow:hidden}.drow{display:grid;grid-template-columns:5.5rem minmax(0,1fr) auto minmax(0,1fr);gap:8px;align-items:center;padding:10px 12px;border-bottom:1px solid var(--line);font-size:13px;overflow-wrap:anywhere}.drow:last-child{border-bottom:0}
  .drow .dl{font-weight:700;color:var(--ink-2)}.old{text-decoration:line-through;color:var(--ink-3)}.new{background:var(--ok-soft);color:var(--ink);padding:1px 6px;border-radius:4px;justify-self:start}.drow .ar{color:var(--ink-3)}
  @media(max-width:639px){.drow{grid-template-columns:minmax(0,1fr) auto minmax(0,1fr)}.drow .dl{grid-column:1/-1}}
  .refbar{border-color:var(--link)}`,
  body: () =>
    app({
      content: views(
        {
          summary: cartContent({ flags: FLAGS, before: banner() }),
          detail: cartContent({ flags: FLAGS, before: banner() }) + dialog(false),
          stale: cartContent({ flags: FLAGS, before: banner() }) + dialog(true),
          snapshot: cartContent({ before: snapshotBanner }),
        },
        {
          summary: [
            "After “Refresh data” (print scope) the page states the result in one sentence and marks lines: Changed, Source unreachable, Deleted at the source. Only lines that can be looked up again are checked; Grocy webhook lines and lines made by hand have no source and are not counted. Nothing is written until the user accepts (M7).",
            "“Accept all changes” needs no per-item confirmation; “Keep all” changes nothing. Opening a Changed line (tap the badge or the name) shows the detail.",
          ],
          detail: ["Before and after as rendered labels, side by side on a wide screen and stacked on a phone (a full-height sheet), then only the changed fields: old struck through, new highlighted. Accept writes the new data and rebuilds the sheet preview; Keep leaves the stored data."],
          stale: ["If the line was edited after the refresh the accept is refused and nothing is written: “This item changed since the refresh. Refresh again.”, with the button."],
          snapshot: ["With the freshness setting “stored data only” the page explains that refreshing is the only way data changes. With the other two settings the summary explains that printing uses current data anyway and the refresh shows the changes first."],
        },
      ),
    }),
};
