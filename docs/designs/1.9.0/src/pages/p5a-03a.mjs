// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5a-3a — Rule editor with the Kept source: the seven properties, the four layouts, copies replaced by a note.

import { P5CSS, badge, btn, field, ic, icon, input, select, seg, settingsFrame3, views } from "../p5alib.mjs";

const chip = (t, on) => `<span class="chip${on ? " on" : ""}" role="checkbox" aria-checked="${on}">${on ? icon("check", 14) : ""}${t}</span>`;
const cond = (prop, op, val, n) => `<li class="cond"><div class="field"><label>Property</label>${prop}</div><div class="field"><label>Operator</label>${select(op)}</div><div class="field vals"><label>Value</label>${val}</div><a class="btn sm condrm" href="#" aria-label="Remove condition ${n}">${icon("trash", 16)}<span class="rm-t">Remove</span></a></li>`;

const PROPS = [["Kind", "choice", "Thing, container or place"], ["Type", "text", "Power tool, Box"], ["Place kind", "text", "Shelf, room (places only)"], ["Location", "text", "The Kept location, for example Home"], ["Tags", "text", "Use “contains”"], ["Copies", "number", "1 to 10, as chosen in Kept"], ["Parameters", "text", "name=value pairs, use “contains”: printer=garage"]];
const listbox = `<div class="listbox propbox" role="listbox" aria-label="Property">${PROPS.map((p, i) => `<div class="o${i === 2 ? " sel" : ""}" role="option" aria-selected="${i === 2}"><span class="col" style="gap:0;min-width:0"><b>${p[0]}</b><span class="small muted wrap">${p[2]}</span></span><span class="badge plain">${p[1]}</span></div>`).join("")}</div>`;

const decision = `<li class="dcard panel flat col g16"><div class="row between g8"><h4 class="bold">Decision 1</h4></div>
  <div class="field"><label>What happens</label>${seg(["Print now", "Print in the inbox"], "Print now")}</div>
  <div class="grid2">${field("Printer", select("Tape printer 1 (P-touch)"))}</div>
  <div class="grid2">${field("Layout", select("QR code with two lines"), "Four layouts: three lines, two lines, one line, QR code only.")}${field("Copies", `<div class="input locked"><span>As chosen in Kept</span><span class="lockline">${icon("lock", 16)}</span></div>`, "Kept's print dialog sets the number. A rule cannot change it.")}</div></li>`;

const page = (open) => `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Print rules</a><span class="sep" aria-hidden="true">›</span><a href="#">Kept</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">Rooms and areas on tape</span></nav>
  <div class="panel col g24 editor"><header class="col g4"><h2 class="title">Rule: Rooms and areas on tape</h2>${badge("Kept", "plain")}</header>
  ${field("Name (optional)", input("Rooms and areas on tape"), "Empty: the rule is shown as a sentence.")}
  <section class="col g12" aria-labelledby="cd-h"><div class="col g4"><h3 class="section" id="cd-h">When</h3><p class="small muted">All conditions must be true. For “or”, make two rules.</p></div><ul class="col g12">
   ${cond(`<div class="select"><span>Kind</span></div>`, "is", `<div class="chips" role="group" aria-label="Value">${chip("Thing", false)}${chip("Container", false)}${chip("Place", true)}</div>`, 1)}
   ${cond(open ? `<div class="select is-focus up"><span>Place kind</span></div>${listbox}` : `<div class="select"><span>Place kind</span></div>`, "is not", input("shelf", { focus: !open, caret: !open, kb: !open }), 2)}</ul><div>${btn("Add condition", "sm", "plus")}</div></section>
  <div class="field"><label>Outcome</label>${seg(["Print", "Do not print"], "Print")}</div>
  <section class="col g12" aria-labelledby="dc-h"><div class="col g4"><h3 class="section" id="dc-h">Then</h3><p class="small muted">One decision per label to make: two decisions make two labels. Up to 4. Copies are not part of a Kept decision.</p></div><ul class="col g12">${decision}</ul><div>${btn("Add decision", "sm", "plus")}</div></section>
  <div class="sentence" role="status" aria-live="polite"><span class="small muted" style="display:block">This rule says</span>Kept · kind is <em>place</em> and place kind is not <em>shelf</em> → print now on <em>Tape printer 1 (P-touch)</em>, layout <em>QR code with two lines</em>, copies as chosen in Kept</div></div>
  <div class="savebar"><a class="btn primary" href="#">Save rule</a><a class="btn" href="#">Cancel</a><a class="btn" href="#">${ic("play", 18)}Test this rule</a></div></div>`;

export default {
  file: "p5a-03a-kept-rule-editor",
  title: "P5a-3a Rule editor with Kept",
  views: ["editor", "properties"],
  viewSpecs: [{ id: "editor", kb: true }, { id: "properties" }],
  css: P5CSS + `.cond{display:grid;grid-template-columns:minmax(0,11rem) minmax(0,11rem) minmax(0,1fr) auto;gap:12px;align-items:start;padding:12px;border-radius:var(--r-2);background:var(--sunken)}.cond .condrm{margin-top:22px}
  .chips{display:flex;flex-wrap:wrap;gap:6px}.chip{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 14px;border:1px solid var(--line-strong);border-radius:999px;background:var(--surface);font-size:13px;font-weight:700;color:var(--ink-2)}.chip.on{background:var(--info-soft);border-color:var(--link);color:var(--ink)}.chip svg{width:14px;height:14px}
  .dcard{border:1px solid var(--line)}.editor{max-width:60rem}.propbox{margin-top:4px}.propbox .o{gap:12px;padding:8px 12px}
  @media(max-width:1023px){.cond{grid-template-columns:minmax(0,1fr)}.cond .condrm{margin-top:0;justify-self:start}}
  .editor header .badge{align-self:flex-start}.savebar{max-width:60rem;margin:0}@media(max-width:1023px){.savebar{margin:0 -16px}}`,
  body: () =>
    settingsFrame3(
      views({ editor: page(false), properties: page(true) }, {
        editor: [
          "The rule editor of P3-6 with the Kept source registered. Same page, same conditions, same decision cards; what changes is the content. The first condition is a choice (Thing, Container, Place); the second is a text condition on “Place kind”, the field with the on-screen keyboard open in the 390 × 500 shot.",
          "Copies: the Copies field is replaced by a read-only box “As chosen in Kept” with the reason below it (B2, operator question Q1). The person who presses Print in Kept picks the number; a rule cannot multiply or replace it. The live sentence says the same in words. Open point (Q1): if the operator wants “at least two per box” for deliveries, this box becomes a field again.",
          "Layout offers the four content types Kept labels can have (three lines, two lines, one line, QR code only); there are no preset rules (B15). The sentence under the form restates the rule; “Test this rule” opens the tester (P5a-3b) with the Kept samples.",
        ],
        properties: ["The property list for Kept: Kind, Type, Place kind, Location, Tags, Copies, Parameters. Each shows its type and a hint; nothing else of the delivery can be tested (no id, no name, no notes). The list is a listbox with the current choice marked."],
      }),
      { active: "Print rules" },
    ),
};
