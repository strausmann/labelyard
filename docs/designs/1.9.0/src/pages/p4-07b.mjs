// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-7b — Paperless: the number overview with the three sets (#151): assigned, printed not yet scanned, free; stale reservations with Mark lost / Release.

import { P4CSS, app, badge, crumbsP4, icon, ic, note, pageHeadP4, views } from "../p4lib.mjs";

const STALE = [
  ["00246", "L4731REV-0003", 1, "2 Nov 2026", 41],
  ["00247", "L4731REV-0003", 2, "2 Nov 2026", 41],
  ["00248", "L4731REV-0003", 3, "2 Nov 2026", 41],
  ["00249", "L4731REV-0003", 4, "2 Nov 2026", 41],
  ["00250", "L4731REV-0003", 5, "2 Nov 2026", 41],
  ["00251", "L4731REV-0003", 6, "2 Nov 2026", 41],
];
const act = (n) => `<span class="actrow"><a class="btn sm" href="#">Mark lost</a><a class="btn sm link-btn" href="#" aria-label="Release ASN${n}">Release…</a></span>`;
const table = () => `<div class="table-wrap"><table class="tbl cards"><thead><tr><th>Number</th><th>Sheet · cell</th><th>Printed</th><th class="num">Not scanned for</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${STALE.map((r) => `<tr><td data-l="Number"><code>ASN${r[0]}</code></td><td data-l="Sheet · cell"><span><span class="mono">${r[1]}</span> · cell ${r[2]}</span></td><td data-l="Printed">${r[3]}</td><td data-l="Not scanned for" class="num">${r[4]} days</td><td data-l="" class="nolabel">${act(r[0])}</td></tr>`).join("")}</tbody></table></div>`;

const bar = `<div class="col g8"><div class="numline" role="img" aria-label="Number line 1 to 460: 237 assigned, 215 printed not yet scanned, 6 free gaps, 2 lost"><span class="nl-as" style="width:51.5%"></span><span class="nl-fr" style="margin-left:0"></span><span class="nl-pr" style="width:46.7%"></span><span class="nl-lo" style="width:3px"></span></div>
<div class="row g16 wrap-row"><span class="lg2"><i style="background:var(--link)"></i>Assigned</span><span class="lg2"><i style="background:repeating-linear-gradient(135deg,var(--info-soft) 0 4px,var(--surface) 4px 8px)"></i>Printed, not yet scanned</span><span class="lg2"><i style="background:var(--surface);border:2px solid var(--ok)"></i>Free gap</span><span class="lg2"><i style="background:var(--ink)"></i>Lost</span></div><p class="small muted">Numbers 1 to 460, highest number so far. Everything from 461 on is free.</p></div>`;

function page({ down = false }) {
  return `<div class="col g24">${crumbsP4("Paperless", "ASN numbers")}${pageHeadP4("Paperless", down ? ["Not reachable", "warn", "warn"] : undefined)}
  ${down ? `<div role="alert">${note("warn", "Paperless did not answer.", "The assigned numbers below are from the last check, Sun 13 Dec 2026, 13:58. They are not used to print anything until Paperless answers.", "warn")}</div>` : ""}
  <div class="row between wrap-row g12"><h2 class="section">Numbers</h2><a class="btn primary" href="#">${icon("plus", 18)}Print ASN labels</a></div>
  <div class="tiles3" role="list">
    <div class="tile big" role="listitem"><span class="n">237</span><span class="l"><b>Assigned</b> · in Paperless, checked ${down ? "13:58" : "just now"}</span></div>
    <div class="tile big" role="listitem"><span class="n">215</span><span class="l"><b>Printed, not yet scanned</b> · on 2 sheets</span></div>
    <div class="tile big" role="listitem"><span class="n">6 + open end</span><span class="l"><b>Free</b> · 107, 112, 118–121, and everything from 461</span></div></div>
  ${bar}
  <section class="col g12" aria-labelledby="st-h"><div class="row between wrap-row g12"><div class="col g4"><h2 class="section" id="st-h">Not scanned for 14 days or more</h2><p class="muted small">66 numbers from sheet L4731REV-0003. The limit is 14 days, set under Settings › Integrations › Paperless.</p></div></div>
  ${note("info", "A printed label still exists.", "Mark lost keeps the number out of use for good. Release makes it free again and needs your confirmation that the old label is destroyed.", "info")}
  ${table()}<div class="row g8 wrap-row"><a class="btn sm" href="#">Show the 60 other numbers</a><span class="small muted">6 of 66 shown</span></div></section>
  <section class="panel flat col g8" aria-labelledby="lo-h"><h2 class="section" id="lo-h">Lost</h2><p class="muted">2 numbers: <code>ASN00056</code>, <code>ASN00090</code>. They never appear in a later job.</p></section></div>`;
}
const dialog = () => `<div class="scrim sheet-on-phone" role="alertdialog" aria-modal="true" aria-labelledby="rl-h" aria-describedby="rl-d"><div class="dialog"><header><h2 id="rl-h">Release ASN00246?</h2></header>
  <div class="body"><p id="rl-d">Printed on <span class="mono">L4731REV-0003</span>, cell 1, on 2 Nov 2026 and never scanned. If you release it, it can be printed again. If the old label is used after that, Paperless gets this number twice.</p>
  <label class="check"><span class="box">${""}</span><span>I confirm that the old label for ASN00246 has been destroyed.</span></label>
  <p class="hint">Without the confirmation the number cannot be released. “Mark lost” keeps it out of use and needs no confirmation.</p></div>
  <footer><a class="btn" href="#">Mark lost instead</a><a class="btn disabled" href="#" aria-disabled="true">Release</a><a class="btn primary" href="#">Cancel</a></footer></div></div>`;

export default {
  file: "p4-07b-asn-numbers",
  title: "P4-7b Paperless ASN number overview",
  views: ["overview", "release", "down"],
  modalViews: ["release"],
  viewSpecs: [{ id: "overview" }, { id: "release" }, { id: "down" }],
  css: P4CSS,
  body: () => app({ active: "Paperless", content: views({ overview: page({}), release: page({}) + dialog(), down: page({ down: true }) }, {
    overview: [
      "The three sets of #151, each with its count: <strong>assigned</strong> (read live from Paperless: <code>archive_serial_number</code> only), <strong>printed, not yet scanned</strong> (recorded by the hub per sheet and cell when a job completes) and <strong>free</strong> (the gaps and everything above the highest number). A fourth, small set, <strong>lost</strong>, never comes back. The number line draws all of them; the legend does not rely on colour alone (hatching, border, black).",
      "Stale reservations: printed numbers not seen in Paperless after the configured time are listed as “not scanned for N days”, with sheet and cell. Per number two actions: <strong>Mark lost</strong> (the default and the plain button; the number is never reused) and <strong>Release…</strong> (a quieter link; opens the confirmation).",
      "Open decision for the plan, not for approval: marking many numbers one by one is slow when a whole sheet went missing. A selection with “Mark selected lost” would help; it is not in the issue, so it is not drawn.",
      "On a phone the table becomes labelled cards; the actions sit on their own line, 44 px high.",
    ],
    release: ["Release asks for an explicit confirmation that the old label has been destroyed (maintainer decision of 14 Nov). The Release button stays disabled until the box is ticked; the API refuses without it too. “Mark lost instead” is one tap away."],
    down: ["Paperless unreachable: the last known numbers are shown with their time, clearly marked, and “Print ASN labels” stays available only to look at (the job page refuses to print, see P4-7a)."],
  }) }),
};
