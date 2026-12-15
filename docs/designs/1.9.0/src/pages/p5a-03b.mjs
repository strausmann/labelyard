// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5a-3b — Rule tester with the Kept source: Kept samples, recorded test webhooks, the label the winning decision would print.

import { P5CSS, RULE_ROWS, badge, field, ic, icon, input, note, select, seg, settingsFrame3, stepper, trueLabel, views } from "../p5alib.mjs";

const R = RULE_ROWS.en;
const ruleRow = (i, st, detail) => `<li class="trow ${st}"><span class="tn">${i + 1}</span><span class="tbody"><b>${R[i][0] || `Kept · ${R[i][1]}`}</b>${R[i][0] ? `<span class="small muted">Kept · ${R[i][1]} → ${R[i][2]}</span>` : ""}<span class="small ${st === "no" ? "muted" : ""}">${detail}</span></span>
  <span class="tst">${st === "win" ? badge("Wins", "ok", "check") : st === "also" ? badge("Fits, but a rule above wins", "plain", "check") : badge("Does not fit", "plain", "x")}</span></li>`;

const props = (p) => `<dl class="kvbox">${Object.entries(p).map(([k, v]) => `<dt>${k}</dt><dd><b>${v}</b></dd>`).join("")}</dl>`;

const result = ({ p, rows, defaultWins = false, words, preview, previewCap, notes = [] }) => `<section class="panel col g16" aria-labelledby="res-h"><div class="row between wrap-row g8"><h2 class="section" id="res-h">Result</h2>${badge("Nothing was printed or stored", "plain", "check")}</div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">What the hub read from the delivery</h3>${props(p)}</div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">Rules, in order</h3><ul class="col g8">${rows.map((r) => ruleRow(...r)).join("")}
   <li class="trow other${defaultWins ? " win" : ""}"><span class="tn"></span><span class="tbody"><b>Otherwise → the Kept default</b><span class="small muted">${defaultWins ? "Used, because no rule fits." : "Not used: a rule fits."}</span></span><span class="tst">${defaultWins ? badge("Wins", "ok", "check") : ""}</span></li></ul></div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">What would happen</h3><div class="sentence">${words}</div></div>
  <div class="col g8"><h3 class="bold" style="font-size:15px">The label this decision would print</h3><div class="prevbox2">${preview}</div><p class="small muted">${previewCap}</p></div>
  ${notes.map((n) => note("info", "", n, "info")).join("")}</section>`;

const head = `<header class="col g4"><h2 class="title">Test rules</h2><p class="muted" style="max-width:46rem">Try a Kept delivery against the rules without printing, storing or sending anything. The hub reads it the same way it reads a real call.</p></header>`;
const run = `<div class="row g8 wrap-row"><a class="btn primary" href="#">${ic("play", 18)}Run test</a><span class="small muted">Prints nothing and parks nothing.</span></div>`;
const modes = (on) => `<div class="field"><label>Input</label>${seg(["Sample values", "Paste payload", "From call log"], on)}</div>`;
const panel = (on, inner) => `<section class="panel col g16" aria-label="Input">${field("Integration", select("Kept"))}${modes(on)}${inner}${run}</section>`;

const PAYLOAD = `{
  "event": "label.print",
  "kind": "place",
  "short_code": "3PD8RX",
  "label_url": "https://kept.example.invalid/l/3PD8RX",
  "name": "Shelf B",
  "path": ["Home", "Workshop"],
  "location": { "name": "Home" },
  "copies": 1,
  "params": {},
  "details": { "place_kind": "shelf" },
  "test": false
}`;

const CALLS = [
  ["Test webhooks", [["Cordless drill · Home", "Today 14:02 · test from Kept", "Test", true], ["Cordless drill · Home", "Yesterday 18:31 · test from Kept", "Test", false]]],
  ["Deliveries", [["Camping gear box · Home", "Today 15:03 · parked", "Container", false], ["Shelf B · Home", "Yesterday 18:40 · printed", "Place", false]]],
];
const logList = `<div class="col g12" role="radiogroup" aria-label="Recorded Kept calls">${CALLS.map((g) => `<div class="col g8"><h3 class="small bold muted">${g[0]}</h3>${g[1].map((c) => `<div class="prow-c${c[3] ? " sel" : ""}" role="radio" aria-checked="${c[3]}"><span class="rd${c[3] ? " on" : ""}"></span><span class="col" style="gap:0;min-width:0;flex:1"><b class="wrap">${c[0]}</b><span class="small muted">${c[1]}</span></span>${badge(c[2], "plain")}</div>`).join("")}</div>`).join("")}</div><p class="small muted">Recorded calls come from the webhook log. A test webhook is Kept's invented sample; testing it prints nothing, just like Test webhook in Kept.</p>`;

const sample = panel("Sample values", `<div class="field"><label>Start from a Kept sample</label>${seg(["Thing", "Container", "Place"], "Container")}<p class="hint">Invented data, one per kind. Change any value below.</p></div>
  <div class="grid2">${field("Kind", select("Container"))}${field("Type", input("Box"))}</div>
  <div class="grid2">${field("Place kind", input("", { ph: true }).replace("<span class=\"faint\"></span>", '<span class="faint">Places only</span>'))}${field("Location", input("Home"))}</div>
  <div class="grid2">${field("Tags", input("outdoor, camping"))}${field("Parameters", input("", { ph: true }).replace("<span class=\"faint\"></span>", '<span class="faint">name=value; name=value</span>'))}</div>
  <div class="grid2"><div class="field"><label>Copies as sent by Kept</label>${stepper("2", "×")}<p class="hint">1 to 10. Kept's number wins; a rule cannot change it.</p></div>${field("Name on the label", input("Camping gear box", { kb: true, caret: true, focus: true }), "Only for the preview. Rules cannot test the name.")}</div>`) +
  result({
    p: { kind: "container", type: "Box", place_kind: "—", location: "Home", tags: "outdoor, camping", copies: "2", params: "—" },
    rows: [[0, "no", "Kind is thing: it is container."], [1, "no", "Kind is place and place kind is not shelf: it is container."], [2, "no", "Kind is place: it is container."], [3, "win", "Kind is container: yes."]],
    words: "Wait in the <b>print inbox</b>, layout <b>3 lines</b>, <b>2 copies</b> (as chosen in Kept). Nothing prints until a person chooses it. Boxes from several deliveries fill one sheet from the inbox.",
    preview: trueLabel("container"), previewCap: "As it will print later: QL 62 mm roll default, QR code with three lines, shown 4 px to the millimetre. The same preview as the print dialog.",
  });

const paste = panel("Paste payload", field("Payload", `<div class="textarea mono is-focus" data-kbfocus style="white-space:pre-wrap;font-size:13px;min-height:200px">${PAYLOAD}<i class="caret"></i></div>`, "The body Kept sends, as JSON. Fields Labelyard does not read are ignored and not stored.")) +
  result({
    p: { kind: "place", type: "—", place_kind: "shelf", location: "Home", tags: "—", copies: "1", params: "—" },
    rows: [[0, "no", "Kind is thing: it is place."], [1, "no", "Kind is place: yes. Place kind is not shelf: it is shelf."], [2, "win", "Kind is place: yes."], [3, "no", "Kind is container: it is place."]],
    words: "Print now on <b>Label printer QL (62 mm roll)</b>, layout <b>3 lines</b>, <b>1 copy</b> (as sent by Kept).",
    preview: trueLabel("place"), previewCap: "QL 62 mm roll, QR code with three lines. The place's path above the shelf is “Workshop”; the location name “Home” is left off on purpose.",
  });

const log = panel("From call log", logList) +
  result({
    p: { kind: "thing", type: "Power tool", place_kind: "—", location: "Home", tags: "—", copies: "1", params: "—" },
    rows: [[0, "win", "Kind is thing: yes."], [1, "no", "Kind is place and place kind is not shelf: it is thing."], [2, "no", "Kind is place: it is thing."], [3, "no", "Kind is container: it is thing."]],
    words: "Print now on <b>Label printer QL (62 mm roll)</b>, layout <b>3 lines</b>, <b>1 copy</b> (as sent by Kept).",
    preview: trueLabel("thing"), previewCap: "QL 62 mm roll, QR code with three lines. Line 3 is where the thing is.",
    notes: ["This is Kept's sample from Test webhook (“Cordless drill” in “Home”). Testing it here prints nothing, and nothing was printed when Kept sent it."],
  });

const V = { sample, paste, log };

export default {
  file: "p5a-03b-kept-rule-tester",
  title: "P5a-3b Rule tester with Kept",
  views: Object.keys(V),
  viewSpecs: [{ id: "sample", kb: true }, { id: "paste", kb: true }, { id: "log" }],
  css: P5CSS + `.trow{display:grid;grid-template-columns:28px minmax(0,1fr) auto;gap:8px;align-items:start;padding:10px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}.trow .tn{font-weight:700;color:var(--ink-3);padding-top:2px}.trow .tbody{display:flex;flex-direction:column;gap:2px;min-width:0;overflow-wrap:anywhere}
  .trow.win{border-color:var(--ok);background:var(--ok-soft);box-shadow:inset 0 0 0 1px var(--ok)}.trow.other{border-style:dashed;background:var(--sunken)}.tbody em{font-style:normal;font-weight:700;color:var(--link)}
  @media(max-width:639px){.trow{grid-template-columns:24px minmax(0,1fr)}.trow .tst{grid-column:2}}
  .prow-c{display:flex;gap:12px;align-items:center;min-height:56px;padding:8px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}.prow-c.sel{border-color:var(--link);background:var(--info-soft)}.rd{width:22px;height:22px;border-radius:50%;border:2px solid var(--line-strong);flex:none;background:var(--surface)}.rd.on{border:6px solid var(--link)}
  .prevbox2{padding:16px;border-radius:var(--r-2);background:var(--sunken);overflow-x:auto}.kvbox dd{font-size:13px}`,
  body: () =>
    settingsFrame3(
      `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Print rules</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">Test rules</span></nav>${head}${views(Object.fromEntries(Object.entries(V).map(([k, v]) => [k, `<div class="col g24">${v}</div>`])), {
        sample: [
          "The tester of P3-7 with the Kept source. Sample values: a picker for the three kinds (invented data) and the form of the seven Kept properties. “Name on the label” is not a rule property; it is only there so the preview can be drawn, and the hint says so (open point: the spec lists no such field, the tester needs it for B16).",
          "Copies: the stepper is “Copies as sent by Kept”, 1 to 10, and the result says the number comes from Kept. The result adds one block to P3-7: the label the winning decision would print, drawn with the existing preview at true proportions. Nothing is printed or stored, and the result says so. Phone, keyboard open: the focused field and the result stay reachable.",
        ],
        paste: ["Pasting the body Kept sends, exactly as it arrives (fields the hub does not read are ignored). The hub reads kind, place kind, location, copies and the rest as it does for a real call. Rule 2 shows why it does not fit: the shelf is a shelf. Keyboard open on a phone."],
        log: ["From call log: recorded Kept calls in two groups. Test webhooks come first because they are the quickest way to try a rule set: the operator presses Test webhook in Kept and finds the invented sample here. The test sample is one kind (a thing); the Kept samples of the first view cover the other two."],
      })}</div>`,
      { active: "Print rules" },
    ),
};
