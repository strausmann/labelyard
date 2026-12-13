// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-6 — Rule editor (D21): AND conditions with typed operators and values, "Print" / "Do not print", up to four decisions, live sentence.

import { badge, btn, field, icon, input, note, select, seg, stepper } from "../lib.mjs";
import { P3CSS, ic, settingsFrame3, views } from "../p3lib.mjs";

const chip = (t, on) => `<span class="chip${on ? " on" : ""}" role="checkbox" aria-checked="${on}">${on ? icon("check", 14) : ""}${t}</span>`;
const enumVal = (on) => `<div class="chips" role="group" aria-label="Value">${["Product", "Stock entry", "Chore", "Battery", "Recipe"].map((t) => chip(t, on.includes(t))).join("")}</div>`;

const cond = (prop, op, val, { err = "", n = 1 } = {}) => `<li class="cond"><div class="field"><label>Property</label>${select(prop)}</div><div class="field"><label>Operator</label>${select(op)}</div>
  <div class="field vals"><label>Value</label>${val}${err ? `<p class="err">${icon("x", 16)}<span>${err}</span></p>` : ""}</div><a class="btn sm condrm" href="#" aria-label="Remove condition ${n}">${icon("trash", 16)}<span class="rm-t">Remove</span></a></li>`;

const decision = (n, { target = "Print now", printer = "Integration default (Tape printer 1)", sheet = null, sheetErr = "", layout = "Integration default (2 lines)", copies = 1, many = false }) => `<li class="dcard panel flat col g16"><div class="row between g8"><h4 class="bold">Decision ${n}</h4>${many ? `<a class="btn sm" href="#" aria-label="Remove decision ${n}">${icon("trash", 16)}<span class="rm-t">Remove</span></a>` : ""}</div>
  <div class="field"><label>What happens</label>${seg(["Print now", "Print in the inbox"], target)}</div>
  <div class="grid2">${field("Printer", select(printer), target === "Print in the inbox" ? "Only a hint: the line waits for a person either way." : "")}${sheet !== null ? field("Sheet type", sheet ? select(sheet) : select("Choose a sheet type"), "", sheetErr).replace('class="select"', `class="select${sheetErr ? " invalid" : ""}"`) : ""}</div>
  <div class="grid2">${field("Layout", select(layout))}${field("Copies", stepper(copies, ""))}</div></li>`;

const live = (text) => `<div class="sentence" role="status" aria-live="polite"><span class="small muted" style="display:block">This rule says</span>${text}</div>`;
const bar = (reason = "") => `<div class="savebar"><a class="btn primary${reason ? " disabled" : ""}" href="#">Save rule</a><a class="btn" href="#">Cancel</a><a class="btn" href="#">${ic("play", 18)}Test this rule</a>${reason ? `<span class="small bad-t" role="status">${icon("x", 14)} ${reason}</span>` : ""}</div>`;

const page = (v) => {
  const outSeg = (on) => `<div class="field"><label>Outcome</label>${seg(["Print", "Do not print"], on)}</div>`;
  const common = (name) => `<header class="col g4"><h2 class="title">${v.title}</h2>${badge("Grocy", "plain")}</header>${field("Name (optional)", input(name, { ph: !name }), "Empty: the rule is shown as a sentence.")}`;
  const conds = `<section class="col g12" aria-labelledby="cd-h"><div class="col g4"><h3 class="section" id="cd-h">When</h3><p class="small muted">All conditions must be true. For “or”, make two rules. No conditions: the rule fits every label.</p></div><ul class="col g12">${v.conds.join("")}</ul><div>${btn("Add condition", "sm", "plus")}</div></section>`;
  const dec =
    v.out === "Do not print"
      ? `<div class="note info" role="note">${icon("ban" in {} ? "info" : "info", 18)}<div class="body"><strong>Nothing happens to these labels.</strong><span>They are not stored, not printed and not recorded as a job. The call itself is still listed in the webhook log.</span></div></div>`
      : `<section class="col g12" aria-labelledby="dc-h"><div class="col g4"><h3 class="section" id="dc-h">Then</h3><p class="small muted">One decision per label to make: two decisions make two labels. Up to 4.</p></div><ul class="col g12">${v.decisions.join("")}</ul><div>${v.decisions.length >= 4 ? "" : btn("Add decision", "sm", "plus")}</div></section>`;
  return `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Print rules</a><span class="sep" aria-hidden="true">›</span><a href="#">Grocy</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${v.crumb}</span></nav>
   <div class="panel col g24 editor">${common(v.name)}${conds}${outSeg(v.out)}${dec}${live(v.sentence)}</div>${bar(v.reason)}</div>`;
};

const V = {
  one: {
    title: "New rule", crumb: "New rule", name: "", out: "Print",
    conds: [cond("Label type", "is one of", enumVal(["Stock entry"])), cond("Name", "contains", input("milk", { focus: true, caret: true, kb: true }), { n: 2 })],
    decisions: [decision(1, { sheet: "L4736 (4 × 8 cells)", printer: "Office page printer", layout: "3 lines" })],
    sentence: "Grocy · label type is <em>stock entry</em> and name contains <em>milk</em> → print now on <em>Office page printer</em>, sheet type <em>L4736</em>, layout <em>3 lines</em>, 1 copy",
  },
  two: {
    title: "Rule: Products on tape and in the inbox", crumb: "Products on tape and in the inbox", name: "Products on tape and in the inbox", out: "Print",
    conds: [cond("Label type", "is", enumVal(["Product"]).replace(/role="group"/, 'role="group"'))],
    decisions: [decision(1, { layout: "QR only", many: true }), decision(2, { target: "Print in the inbox", printer: "Integration default (no printer)", layout: "Integration default (2 lines)", copies: 2, many: true })],
    sentence: "Grocy · label type is <em>product</em> → print now on <em>Tape printer 1 (P-touch)</em>, layout <em>QR only</em>; and print in the <em>inbox</em>, layout <em>2 lines</em>, 2 copies",
  },
  skip: {
    title: "Rule: Skip test labels", crumb: "Skip test labels", name: "Skip test labels", out: "Do not print",
    conds: [cond("Name", "contains", input("test")), cond("Label type", "is", enumVal(["Product"]), { n: 2 })],
    decisions: [],
    sentence: "Grocy · name contains <em>test</em> and label type is <em>product</em> → <em>do not print</em>",
  },
  errors: {
    title: "New rule", crumb: "New rule", name: "", out: "Print", reason: "2 fields need attention",
    conds: [cond("Label type", "is one of", enumVal(["Stock entry"])), cond("Name", "contains", input("Enter a value", { ph: true, invalid: true, focus: true, kb: true }), { n: 2, err: "Enter a value. An empty text would fit every label." })],
    decisions: [decision(1, { printer: "Office page printer", sheet: "", sheetErr: "Choose a sheet type. Office page printer prints onto sheets.", layout: "3 lines" })],
    sentence: "Grocy · label type is <em>stock entry</em> and name contains <em>…</em> → print now on <em>Office page printer</em>, sheet type <em>…</em>, layout <em>3 lines</em>, 1 copy",
  },
};
const body = Object.fromEntries(Object.entries(V).map(([k, v]) => [k, page(v)]));

export default {
  file: "p3-06-rule-editor",
  title: "P3-6 Rule editor",
  views: Object.keys(V),
  viewSpecs: [{ id: "one", kb: true }, { id: "two" }, { id: "skip" }, { id: "errors", kb: true }],
  css: P3CSS + `.cond{display:grid;grid-template-columns:minmax(0,11rem) minmax(0,11rem) minmax(0,1fr) auto;gap:12px;align-items:start;padding:12px;border-radius:var(--r-2);background:var(--sunken)}.cond .condrm{margin-top:22px}
  .chips{display:flex;flex-wrap:wrap;gap:6px}.chip{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 14px;border:1px solid var(--line-strong);border-radius:999px;background:var(--surface);font-size:13px;font-weight:700;color:var(--ink-2)}.chip.on{background:var(--info-soft);border-color:var(--link);color:var(--ink)}.chip svg{width:14px;height:14px}
  .dcard{border:1px solid var(--line)}.bad-t{color:var(--bad);display:inline-flex;gap:4px;align-items:center}.editor{max-width:60rem}
  @media(max-width:1023px){.cond{grid-template-columns:minmax(0,1fr);position:relative}.cond .condrm{margin-top:0;justify-self:start}}
  .editor header .badge{align-self:flex-start}.savebar{max-width:60rem;margin:0}@media(max-width:1023px){.savebar{margin:0 -16px}}`,
  body: () =>
    settingsFrame3(
      views(body, {
        one: [
          "The rule editor is a real page (/settings/rules/grocy/new), not a dialog, so the phone keyboard, reload and the back button behave. Name is optional. Conditions: property, then an operator that fits the property (enum: is, is not, is one of, is none of; text: also contains, starts with, is set; number: also less than, greater than), then a value control of the right kind (chips for an enum, a text field, a number). All conditions must be true.",
          "“Print” has one to four decisions. Each says what happens (print now or print in the inbox), the printer (“Integration default” or a printer), the sheet type (only for print now on a page printer), the layout (“Integration default” or one the integration offers) and the copies. There is no cut control yet: it arrives with P5. The live sentence under the form restates the rule; “Test this rule” opens the tester filled in.",
          "Phone, keyboard open (390 × 500 shot): the focused field and the Save bar stay visible; condition rows stack, decisions are cards.",
        ],
        two: ["Two decisions make two labels: here a tape label and two inbox copies for every product label."],
        skip: ["“Do not print” replaces the decisions: nothing is stored or printed. The call still shows in the webhook log."],
        errors: ["Validation: each field says what is wrong, Save is disabled and says why. A page printer needs a sheet type. An empty text value is refused because it would fit every label."],
      }),
      { active: "Print rules" },
    ),
};
