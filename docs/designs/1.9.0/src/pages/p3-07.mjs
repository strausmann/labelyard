// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-7 — Rule tester (D21, D22): three input modes; shows which rule hits and what would happen; prints and parks nothing.

import { badge, btn, field, icon, input, note, select, seg } from "../lib.mjs";
import { P3CSS, RULES, ic, sentence, settingsFrame3, views } from "../p3lib.mjs";

const props = (t, n, id) => `<dl class="kvbox"><dt>label_type</dt><dd><b>${t}</b></dd><dt>name</dt><dd><b>${n}</b></dd><dt>entity_id</dt><dd><b>${id}</b></dd></dl>`;

// rows: [rule index, "win" | "also" | "no", detail]
const ruleRow = (r, i, st, detail) => `<li class="trow ${st}"><span class="tn">${i + 1}</span><span class="tbody"><b>${r.name || sentence(r)}</b>${r.name ? `<span class="small muted">${sentence(r)}</span>` : ""}<span class="small ${st === "no" ? "muted" : ""}">${detail}</span></span>
  <span class="tst">${st === "win" ? badge("Wins", "ok", "check") : st === "also" ? badge("Fits, but a rule above wins", "plain", "check") : badge("Does not fit", "plain", "x")}</span></li>`;

const result = ({ rows, winner, words, warns, skip = false, propsHtml }) => `<section class="panel col g16" aria-labelledby="res-h"><div class="row between wrap-row g8"><h2 class="section" id="res-h">Result</h2>${badge("Nothing was printed or stored", "plain", "check")}</div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">What the hub read from the call</h3>${propsHtml}</div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">Rules, in order</h3><ul class="col g8">${rows.map((x) => ruleRow(RULES.grocy[x[0]], x[0], x[1], x[2])).join("")}
    <li class="trow other${winner === "default" ? " win" : ""}"><span class="tn"></span><span class="tbody"><b>Otherwise → the Grocy default</b><span class="small muted">${winner === "default" ? "Used, because no rule fits." : "Not used: a rule fits."}</span></span><span class="tst">${winner === "default" ? badge("Wins", "ok", "check") : ""}</span></li></ul></div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">What would happen</h3><div class="sentence ${skip ? "skipres" : ""}">${words}</div></div>
  ${warns.length ? `<div class="col g8"><h3 class="bold" style="font-size:15px">Warnings</h3>${warns.map((w) => note("warn", "", w, "warn")).join("")}</div>` : ""}</section>`;

const UNREACH = "Rule 5 is never reached: rule 4 has no conditions and fits every label.";
const sampleRes = result({
  propsHtml: props("stock entry", "Wheat flour 1 kg", "5"), winner: 1,
  rows: [[0, "win", "Label type is stock entry: yes."], [1, "no", "Label type is one of chore, battery: it is stock entry."], [2, "no", "Name contains test: “Wheat flour 1 kg” does not."], [3, "also", "No conditions: fits every label."], [4, "no", "Label type is recipe: it is stock entry."]],
  words: "Print now on <b>Office page printer</b>, sheet type <b>L4736</b>, layout <b>3 lines</b>, 1 copy. The label takes the next free cell of the fullest started sheet of that type, else a new sheet.",
  warns: [UNREACH],
});
const pasteRes = result({
  propsHtml: props("stock entry", "Wheat flour 1 kg", "5"), winner: 1,
  rows: [[0, "win", "Label type is stock entry: yes."], [1, "no", "Label type is one of chore, battery: it is stock entry."], [2, "no", "Name contains test: “Wheat flour 1 kg” does not."], [3, "also", "No conditions: fits every label."], [4, "no", "Label type is recipe: it is stock entry."]],
  words: "Print now on <b>Office page printer</b>, sheet type <b>L4736</b>, layout <b>3 lines</b>, 1 copy.",
  warns: ["Office page printer is switched off in Printers. A print now there would be refused with “printer unavailable”.", UNREACH],
});
const logRes = result({
  propsHtml: props("chore", "Clean the coffee machine", "9"), winner: 2 - 1,
  rows: [[0, "no", "Label type is stock entry: it is chore."], [1, "win", "Label type is one of chore, battery: yes."], [2, "no", "Name contains test: “Clean the coffee machine” does not."], [3, "also", "No conditions: fits every label."], [4, "no", "Label type is recipe: it is chore."]],
  words: "Wait in the <b>print inbox</b>, layout <b>2 lines</b>, 1 copy. Nothing prints until a person chooses it.",
  warns: [UNREACH],
});
const skipRes = result({
  propsHtml: props("product", "Test sample", "77"), winner: 3 - 1,
  rows: [[0, "no", "Label type is stock entry: it is product."], [1, "no", "Label type is one of chore, battery: it is product."], [2, "win", "Name contains test and label type is product: yes."], [3, "also", "No conditions: fits every label."], [4, "no", "Label type is recipe: it is product."]],
  words: "<b>Do not print.</b> The label is not stored and not printed; the hub answers “skipped”. The call is still listed in the webhook log.", skip: true,
  warns: [UNREACH],
});

const modes = (on) => `<div class="field"><label>Input</label>${seg(["Sample values", "Paste payload", "From call log"], on)}</div>`;
const head = `<header class="col g4"><h2 class="title">Test rules</h2><p class="muted" style="max-width:46rem">Try a label against the rules without printing, storing or sending anything. The hub reads it the same way it reads a real call.</p></header>`;
const run = `<div class="row g8 wrap-row">${`<a class="btn primary" href="#">${ic("play", 18)}Run test</a>`}<span class="small muted">Prints nothing and parks nothing.</span></div>`;
const panel = (on, inner) => `<section class="panel col g16" aria-label="Input">${field("Integration", select("Grocy"))}${modes(on)}${inner}${run}</section>`;

const PAYLOAD = `{
  "grocycode": "grcy:s:5:5f1c9e",
  "product": "Wheat flour 1 kg",
  "due_date": "14.02.2027"
}`;
const CALLS = [
  ["Sat 12 Dec, 17:41", "grocy/label", "Chore · Clean the coffee machine", "Parked", true],
  ["Sat 12 Dec, 17:38", "grocy/label", "Stock entry · Dish tabs, 60 pcs", "Printed", false],
  ["Fri 11 Dec, 09:12", "grocy/label", "Product · Rolled oats, organic, large flakes…", "Parked", false],
  ["Thu 10 Dec, 07:48", "grocy/label", "Battery · AA batteries", "Parked", false],
];
const logList = `<div class="col g8" role="radiogroup" aria-label="Recorded calls">${CALLS.map((c) => `<div class="prow-c${c[4] ? " sel" : ""}" role="radio" aria-checked="${c[4]}"><span class="rd${c[4] ? " on" : ""}"></span><span class="col" style="gap:0;min-width:0"><b class="wrap">${c[2]}</b><span class="small muted">${c[0]} · ${c[1]} · ${c[3]}</span></span></div>`).join("")}</div><p class="small muted">Recorded calls come from the webhook log. A rejected call has no readable payload and is not listed.</p>`;

const V = {
  sample: panel("Sample values", `<div class="grid2">${field("Label type", select("Stock entry"))}${field("Name", input("Wheat flour 1 kg", { kb: true, caret: true, focus: true }), "The name of the product, chore, battery or recipe.")}</div><div class="narrow">${field("Entity id", input("5"), "The product, chore, battery or recipe number.")}</div>`) + sampleRes,
  paste: panel("Paste payload", `${field("Payload", `<div class="textarea mono is-focus" data-kbfocus style="white-space:pre-wrap;font-size:13px;min-height:132px">${PAYLOAD}<i class="caret"></i></div>`, "The body Grocy sends, as JSON. Secrets in it are not stored.")}`) + pasteRes,
  log: panel("From call log", logList) + logRes,
  skip: panel("Sample values", `<div class="grid2">${field("Label type", select("Product"))}${field("Name", input("Test sample"))}</div><div class="narrow">${field("Entity id", input("77"))}</div>`) + skipRes,
};

export default {
  file: "p3-07-rule-tester",
  title: "P3-7 Rule tester",
  views: Object.keys(V),
  viewSpecs: [{ id: "sample", kb: true }, { id: "paste", kb: true }, { id: "log" }, { id: "skip" }],
  css: P3CSS + `.trow{display:grid;grid-template-columns:28px minmax(0,1fr) auto;gap:8px;align-items:start;padding:10px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}.trow .tn{font-weight:700;color:var(--ink-3);padding-top:2px}.trow .tbody{display:flex;flex-direction:column;gap:2px;min-width:0;overflow-wrap:anywhere}
  .trow.win{border-color:var(--ok);background:var(--ok-soft);box-shadow:inset 0 0 0 1px var(--ok)}.trow.no{opacity:.92}.trow.other{border-style:dashed;background:var(--sunken)}.tbody em{font-style:normal;font-weight:700;color:var(--link)}
  .skipres{background:var(--warn-soft)}@media(max-width:639px){.trow{grid-template-columns:24px minmax(0,1fr)}.trow .tst{grid-column:2}}
  .prow-c{display:flex;gap:12px;align-items:center;min-height:56px;padding:8px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}.prow-c.sel{border-color:var(--link);background:var(--info-soft)}.rd{width:22px;height:22px;border-radius:50%;border:2px solid var(--line-strong);flex:none;background:var(--surface)}.rd.on{border:6px solid var(--link)}`,
  body: () =>
    settingsFrame3(
      `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Print rules</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">Test rules</span></nav>${head}${views(Object.fromEntries(Object.entries(V).map(([k, v]) => [k, `<div class="col g24">${v}</div>`])), {
        sample: [
          "The tester spans every integration, so it has its own page (/settings/rules/test); the editor's “Test this rule” opens it filled in. Three ways to give it a label: sample values (a form made from the integration's properties), a pasted payload (run through the same extraction as a real call) or a recorded call.",
          "The result lists what the hub read, every rule in order with a match or the reason it does not fit, the winner (or the integration default), what would happen in words, and warnings. It writes nothing and says so. Admin only, because it shows configuration.",
        ],
        paste: ["Pasting the body Grocy sends. Phone, keyboard open: the focused payload field and the result area stay reachable."],
        log: ["Choosing a recorded call from the webhook log. This call is a chore, so rule 2 sends it to the inbox."],
        skip: ["The “do not print” result: rule 3 wins and the words say that nothing is stored or printed."],
      })}</div>`,
      { active: "Print rules" },
    ),
};
