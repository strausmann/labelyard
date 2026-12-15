// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-7a — Paperless: ASN label job (#151). Sheets only, sheet type L4731REV, numbers that are not yet assigned, printed over IPP.

import { P4CSS, app, asnSheet, badge, crumbsP4, icon, ic, note, pageHeadP4, range, views } from "../p4lib.mjs";
import { field, input, select, stepper } from "../lib.mjs";

const seq = (hl) => `<p class="seqtext" aria-label="Numbers that will be printed">ASN00107, <span class="gap">00112</span>, <span class="nowrap">00118–00121</span>, <span class="then">then from</span> 00461</p>`;
const radio = (on, title, text) => `<div class="rad${on ? " on" : ""}" role="radio" aria-checked="${on}"><span class="dot"></span><span class="t"><b>${title}</b><span class="small muted">${text}</span></span></div>`;

function form({ mode = "new", amount = "partly", count = "50", cont = false, kb = false, down = false }) {
  const usedStarted = range(1, 149);
  const startedRow = (id, free, on) => `<div class="rad${on ? " on" : ""}" role="radio" aria-checked="${on}"><span class="dot"></span><span class="t"><b class="mono">${id}</b><span class="small muted">${free} free cells of 189 · last printed Fri 11 Dec 2026</span></span></div>`;
  return `<div class="col g24">${crumbsP4("Paperless", "Print ASN labels")}${pageHeadP4("Paperless", down ? ["Not reachable", "warn", "warn"] : undefined)}
  ${down ? `<div role="alert">${note("warn", "Paperless did not answer.", "Free numbers are always checked live against Paperless, so nothing can be printed right now. Nothing was reserved.", "warn")}</div>` : ""}
  <div class="jobsplit"><div class="col g16">
   <section class="panel col g16" aria-labelledby="j1"><h2 class="section" id="j1">Sheet</h2>
    ${field("Sheet type", select("L4731REV · 25.4 × 10 mm · 189 per sheet"), "Only sheet types whose labels can carry a QR code are offered. ASN labels print on sheets, never on tape or QL rolls.")}
    <div class="col g8" role="radiogroup" aria-label="Which sheet">${radio(mode === "new", "Prepare a new sheet", "A fresh sheet of this type, printed completely or partly. The rest stays free for later.")}${radio(mode === "use", "Use up a started sheet", "Fills every free cell of a partly used sheet, so it is finished.")}</div>
    ${mode === "new" ? `<div class="col g8"><div class="seg" role="radiogroup" aria-label="How much">${["Complete sheet (189)", "Partly"].map((o, i) => `<span class="opt${(i === 0) === (amount === "complete") ? " on" : ""}" role="radio" aria-checked="${(i === 0) === (amount === "complete")}">${o}</span>`).join("")}</div>
      ${amount === "partly" ? field("How many labels", `<div class="input is-focus"${kb ? " data-kbfocus" : ""}><span class="mono">${count}<i class="caret"></i></span><span class="unit">of 189</span></div>`, "The sheet shows 50 used and 139 free afterwards.") : ""}</div>`
      : `<div class="col g8" role="radiogroup" aria-label="Started sheets">${startedRow("L4731REV-0004", 40, true)}${startedRow("L4731REV-0003", 123, false)}</div>`}
   </section>
   <section class="panel col g16" aria-labelledby="j2"><h2 class="section" id="j2">Numbers</h2>
    <div class="col g8" role="radiogroup" aria-label="Numbering">${radio(!cont, "Fill gaps", "Prints the free numbers below the highest one first (6 here), then continues. Pick this when gaps are not on purpose.")}${radio(cont, "Only continue after the highest number", "Leaves gaps alone, for example numbers of deleted documents. Starts at ASN00461.")}</div>
    <dl class="kv"><dt>Format</dt><dd><code>ASN</code> + number, 5 digits (<code>ASN00107</code>) <a href="#">Change in Settings</a></dd><dt>Paperless prefix</dt><dd>${badge("Matches Paperless", "ok", "check")} <span class="small muted">checked 2 min ago</span></dd></dl>
   </section>
   <section class="panel col g16" aria-labelledby="j3"><h2 class="section" id="j3">Printer</h2>${field("Page printer", select("Office page printer · Tray 1"), "Page printers only. Prints over IPP, no browser print dialog. Calibration of this printer and tray is applied.")}</section>
  </div>
  <aside class="col g16" aria-label="What will be printed"><section class="panel col g12" aria-labelledby="pv"><h2 class="section" id="pv">What will be printed</h2>
    ${down ? `<p class="muted">Not available while Paperless does not answer.</p>` : `${cont ? `<p class="seqtext">ASN00461–00510</p>` : seq()}<p class="small muted" role="status">${mode === "new" && amount === "complete" ? "189 labels" : mode === "use" ? "40 labels · fills the 40 free cells" : cont ? "50 labels" : "50 labels"} · ${cont ? "all new, from ASN00461 to ASN00510" : mode === "use" ? "6 gaps filled, 34 new, from ASN00461 to ASN00494" : "6 gaps filled, 44 new, from ASN00461 to ASN00504"} · numbers checked live just now</p>
    ${asnSheet(mode === "use" ? { used: usedStarted, fresh: range(150, 189), sheet: "L4731REV-0004" } : { used: [], fresh: range(1, amount === "complete" ? 189 : Number(count)), sheet: "New sheet" })}`}
    <a class="btn primary${down ? " disabled" : ""}" href="#" style="width:100%">${mode === "use" ? "Print 40 labels onto L4731REV-0004" : amount === "complete" ? "Print 189 labels onto a new sheet" : `Print ${count} labels onto a new sheet`}</a>
    <p class="small muted">These numbers are reserved as printed, not yet scanned, when the job finishes. If the job fails they stay free.</p></section></aside></div></div>`;
}

export default {
  file: "p4-07a-asn-job",
  title: "P4-7a Paperless ASN label job",
  views: ["new-partly", "new-complete", "use-up", "continue", "down"],
  viewSpecs: [{ id: "new-partly", kb: true }, { id: "new-complete" }, { id: "use-up" }, { id: "continue" }, { id: "down" }],
  css: P4CSS,
  body: () => app({ active: "Paperless", content: views({
    "new-partly": form({ kb: true }),
    "new-complete": form({ amount: "complete" }),
    "use-up": form({ mode: "use" }),
    continue: form({ cont: true }),
    down: form({ down: true }),
  }, {
    "new-partly": [
      "The ASN job of #151 with the maintainer's decisions of 14 Nov: sheets only, sheet type chosen per job (only types whose labels can carry a QR code), and two ways: <strong>prepare a new sheet</strong> (complete, or partly with a count; the rest stays free) or <strong>use up a started sheet</strong>. The page printer list holds page printers only; the job prints over IPP, no browser dialog, calibration applied.",
      "The numbers are always taken from <em>free</em>: neither assigned in Paperless (read live) nor printed-not-scanned nor lost. “Fill gaps” or “Only continue after the highest number” is chosen per job. The preview names the numbers in the issue's format: <code>ASN00107, 00112, 00118–00121, then from 00461</code>, with the count and where it ends. Gap numbers are marked green.",
      "Prefix (<code>ASN</code>) and zero padding (5 digits) are shown as configured, read-only here, with a link to Settings. The check against the prefix Paperless expects is shown as a badge.",
      "The sheet map shows the 7 × 27 cells: used (grey), this job (blue), free (white). Example numbers: 107, 112 and 118–121 are gaps, the highest number so far is 460.",
      "Phone with the on-screen keyboard open (390×500): the count field has focus and stays visible.",
    ],
    "new-complete": ["“Complete sheet (189)”: no count field; the button names the count."],
    "use-up": ["“Use up a started sheet”: pick one of the started sheets (free cells shown). The job prints exactly as many consecutive free numbers as there are free cells (40 here) and the sheet is then full. Used cells are grey, the 40 new labels blue."],
    continue: ["“Only continue after the highest number”: the gaps stay as they are; the list is one run."],
    down: ["Paperless unreachable: the numbers cannot be checked live, so printing is off and nothing is reserved. No stale guesses are used."],
  }) }),
};
