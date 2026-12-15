// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-7d — Paperless: connections and ASN series (#151). ADDED AFTER OPERATOR DECISION 2026-12-15: the series picker in the ASN job and the
// connection and series lists in Settings › Integrations › Paperless. Not part of the approval of 2026-12-15; needs its own approval.

import { P4CSS, app, badge, crumbsP4, icon, note, pageHeadP4, views } from "../p4lib.mjs";
import { field, input } from "../lib.mjs";
import { actionBar, crumbs, pageHead, settingsFrame } from "../parts.mjs";

const SERIES = [
  { c: "Family Paperless", p: "ASN", name: "Mine", m: "", from: 1, to: 9999, pad: 5, next: "ASN00461", note: "5 free gaps below the highest number", on: true },
  { c: "Family Paperless", p: "ASN", name: "Shared", m: "GEM", from: 20000, to: 29999, pad: 5, next: "ASN-GEM-20107", note: "no gaps, continues after 20106" },
  { c: "Business Paperless", p: "BIZ", name: "Invoices", m: "", from: 1, to: 99999, pad: 6, next: "BIZ000812", note: "own numbers, separate from the family instance" },
  { c: "Family Paperless", p: "ASN", name: "Archive", m: "ARC", from: 30000, to: 30099, pad: 5, next: "—", note: "range used up", full: true },
];
const rad = (s) => `<div class="rad${s.on ? " on" : ""}${s.full ? " disabled" : ""}" role="radio" aria-checked="${!!s.on}"${s.full ? ' aria-disabled="true"' : ""}><span class="dot"></span><span class="t"><b>${s.name} <span class="muted small">· ${s.c}</span></b><span class="small muted">Numbers ${s.from.toLocaleString("en")}–${s.to.toLocaleString("en")} · next free <code>${s.next}</code></span><span class="small muted">${s.note}</span></span></div>`;

const picker = () => `<div class="col g24">${crumbsP4("Paperless", "Print ASN labels")}${pageHeadP4("Paperless")}
  <section class="panel col g16" aria-labelledby="sp-h"><h2 class="section" id="sp-h">Series</h2>
   <p class="muted small">A series keeps its numbers apart, for example yours, shared ones and business ones. Each prints its own marker after the Paperless prefix and takes numbers only from its own range.</p>
   <div class="col g8" role="radiogroup" aria-label="Series">${SERIES.map(rad).join("")}</div>
   <dl class="kv"><dt>Label text</dt><dd><code>ASN00461</code> <span class="small muted">prefix of the connection + number</span></dd><dt>Numbers</dt><dd class="small muted">Free numbers are read from Paperless live and only inside this range.</dd></dl>
  </section></div>`;

const row = (s) => `<tr><td data-l="Name"><b>${s.name}</b></td><td data-l="Marker">${s.m ? `<code>${s.m}</code>` : `<span class="muted">none</span>`}</td><td data-l="Range"><span class="mono">${s.from}–${s.to}</span></td><td data-l="Digits" class="num">${s.pad}</td><td data-l="Looks like"><code>${s.c.startsWith("B") ? "BIZ" : "ASN"}${s.m ? "-" + s.m + "-" : ""}${String(s.from + 106).padStart(s.pad, "0")}</code></td><td><span class="actrow"><a class="btn sm" href="#">Edit</a><a class="btn sm link-btn" href="#">Delete</a></span></td></tr>`;
const connection = (name, prefix, state, list) => `<section class="panel col g12" aria-label="${name}"><div class="row between wrap-row g12"><div class="col g4"><h3 class="section">${name}</h3><p class="small muted">Paperless prefix <code>${prefix}</code> · read-only token (sealed)</p></div><div class="row g8 wrap-row">${state}<a class="btn sm" href="#">Edit connection</a></div></div>
  <div class="table-wrap"><table class="tbl cards"><thead><tr><th>Name</th><th>Marker</th><th>Range</th><th class="num">Digits</th><th>Looks like</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${list.map(row).join("")}</tbody></table></div>
  <div class="row g8 wrap-row"><a class="btn sm" href="#">${icon("plus", 16)}Add series</a></div></section>`;

const settingsPage = (editor) => settingsFrame(`<div class="col g16">${crumbs("paperless", "Connection")}${pageHead("paperless", "ok")}
  <p class="muted">Each connection is one Paperless instance with its own prefix and its own numbers. Series split the numbers of one instance, so the ranges of its series must not overlap.</p>
  ${connection("Family Paperless", "ASN", badge("Connected", "ok", "check"), SERIES.filter((s) => s.c.startsWith("F")))}
  ${connection("Business Paperless", "BIZ", badge("Connected", "ok", "check"), SERIES.filter((s) => s.c.startsWith("B")))}
  <div class="row g8 wrap-row"><a class="btn" href="#">${icon("plus", 18)}Add Paperless connection</a></div>
  ${editor ? `<section class="panel col g16" aria-labelledby="ed-h"><h2 class="section" id="ed-h">Edit series “Shared”</h2>
   ${field("Marker", input("G3M", { focus: true, invalid: true, mono: true }), "Letters only, up to 8. Digits would be read by Paperless as part of the number.", "Letters only: remove the digit.")}
   ${field("Numbers from", input("20000", { mono: true }))}${field("Numbers to", input("9000", { mono: true, invalid: true }), "", "This range overlaps the series “Mine” (1–9,999) on the same connection. Choose numbers that no other series of Family Paperless uses.")}
   ${field("Digits", input("5", { mono: true }), "Zero padding, 3 to 10.")}
   <div role="alert">${note("warn", "Not saved.", "Fix the two entries above. Ranges of series on one connection must not overlap.", "warn")}</div></section>` : ""}
  ${actionBar({ dirty: !!editor })}</div>`, { notes: editor ? [
    "ADDED AFTER OPERATOR DECISION 2026-12-15. Series editor with both validation errors: a marker with a digit is refused (Paperless removes every non-digit and parses the rest, so the digit would corrupt the number) and ranges on the same connection must not overlap. Series on different connections may overlap, they are different number spaces.",
  ] : [
    "ADDED AFTER OPERATOR DECISION 2026-12-15. Several Paperless connections, each with its own prefix and integer number space, token sealed and read-only, probe per connection. Under each connection its series: name, marker (letters only, shown after the prefix: ASN-GEM-20107), range and digits. The “Looks like” column shows the label text of the 107th number.",
  ] });

export default {
  file: "p4-07d-asn-series",
  title: "P4-7d Paperless connections and ASN series (added after operator decision 2026-12-15)",
  views: ["picker", "settings", "editor"],
  viewSpecs: [{ id: "picker" }, { id: "settings" }, { id: "editor" }],
  css: P4CSS,
  body: () => views({
    picker: app({ active: "Paperless", content: picker(), notes: [
      "ADDED AFTER OPERATOR DECISION 2026-12-15. The series picker is the first panel of the ASN job (above Sheet and Numbers of P4-7a). Each series shows its connection, its range and the next free number; a used-up range is disabled with its reason. Free numbers, “Fill gaps” and “Only continue after the highest number” work inside the chosen series' range.",
      "The label text always starts with the prefix of the connection (Paperless would not recognise it otherwise); a series with a marker adds it after the prefix: ASN-GEM-20107.",
    ] }),
    settings: settingsPage(false),
    editor: settingsPage(true),
  }),
};
