// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5b-5 — Rule editor, Kept decision: the six styles and the direction instead of the generic layouts; Classic shows its two selects.

import { P5CSS, badge, btn, field, ic, icon, input, note, select, seg, settingsFrame3, views } from "../p5alib.mjs";
import { P5B2CSS, STYLE_LISTBOX, classicFields, dirSeg, resolve, styleName, typeLabel, presetLabel } from "../p5b2lib.mjs";

const chip = (t, on) => `<span class="chip${on ? " on" : ""}" role="checkbox" aria-checked="${on}">${on ? icon("check", 14) : ""}${t}</span>`;
const cond = (prop, op, val, n) => `<li class="cond"><div class="field"><label>Property</label>${prop}</div><div class="field"><label>Operator</label>${select(op)}</div><div class="field vals"><label>Value</label>${val}</div><a class="btn sm condrm" href="#" aria-label="Remove condition ${n}">${icon("trash", 16)}<span class="rm-t">Remove</span></a></li>`;

function decision({ style, dir = "auto", type = "qr_three_lines", preset = "compact", list = false, migrated = false }) {
  const ctl = list ? `<div class="select is-focus up" data-kbfocus><span>${styleName(style)}</span></div>${STYLE_LISTBOX(style)}` : select(styleName(style));
  const classic = style === "classic" ? classicFields({ type, preset, fieldFn: field, selectFn: select, hintType: migrated ? "Stored with the rule before the update." : "", hintPreset: migrated ? "Stored with the rule before the update." : "" }) : "";
  return `<li class="dcard panel flat col g16"><div class="row between g8"><h4 class="bold">Decision 1</h4>${migrated ? badge("Migrated: Classic", "info") : ""}</div>
   <div class="field"><label>What happens</label>${seg(["Print now", "Print in the inbox"], "Print now")}</div>
   <div class="grid2">${field("Printer", select("Tape printer 1 (P-touch)"))}</div>
   <div class="grid2">${field("Style", ctl, "The six Kept styles. The label follows the loaded tape, roll or sheet cell.")}${field("Copies", `<div class="input locked"><span>As chosen in Kept</span><span class="lockline">${icon("lock", 16)}</span></div>`, "Kept's print dialog sets the number. A rule cannot change it.")}</div>
   ${classic}
   <div class="field"><label>Direction</label>${dirSeg({ med: "ql62", style: style === "tower" ? "tower" : "kept", dir }).replace(/<p class="why">[\s\S]*?<\/p>/, "")}<p class="hint">If the loaded medium cannot print this direction, the other one is used and the call log says so. The Tower is always across.</p></div></li>`;
}

const page = (o) => `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Print rules</a><span class="sep" aria-hidden="true">›</span><a href="#">Kept</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${o.crumb}</span></nav>
  <div class="panel col g24 editor"><header class="col g4"><h2 class="title">Rule: ${o.crumb}</h2>${badge("Kept", "plain")}</header>
  ${field("Name (optional)", input(o.crumb), "Empty: the rule is shown as a sentence.")}
  <section class="col g12" aria-labelledby="cd-h"><div class="col g4"><h3 class="section" id="cd-h">When</h3><p class="small muted">All conditions must be true. For “or”, make two rules.</p></div><ul class="col g12">
   ${cond(`<div class="select"><span>Kind</span></div>`, "is", `<div class="chips" role="group" aria-label="Value">${chip("Thing", o.kindOn === "thing")}${chip("Container", o.kindOn === "container")}${chip("Place", o.kindOn === "place")}</div>`, 1)}
   ${o.kb ? cond(`<div class="select"><span>Place kind</span></div>`, "is not", input("shelf", { focus: true, caret: true, kb: true }), 2) : ""}</ul><div>${btn("Add condition", "sm", "plus")}</div></section>
  <div class="field"><label>Outcome</label>${seg(["Print", "Do not print"], "Print")}</div>
  <section class="col g12" aria-labelledby="dc-h"><div class="col g4"><h3 class="section" id="dc-h">Then</h3><p class="small muted">One decision per label to make: two decisions make two labels. Up to 4. Copies are not part of a Kept decision.</p></div><ul class="col g12">${decision(o.dec)}</ul><div>${btn("Add decision", "sm", "plus")}</div></section>
  <div class="sentence" role="status" aria-live="polite"><span class="small muted" style="display:block">This rule says</span>${o.sentence}</div></div>
  <div class="savebar"><a class="btn primary" href="#">Save rule</a><a class="btn" href="#">Cancel</a><a class="btn" href="#">${ic("play", 18)}Test this rule</a></div></div>`;

const NOTES = {
  editor: ["The rule editor of P5a-3a with the layout field replaced: a Kept decision offers only the six styles (Kept style, Name first, Headline, Kind bar, Tower, Classic) and the direction (Automatic, Across, Along), no generic layouts (M9). Copies stay a read-only “As chosen in Kept”. The sentence under the form restates the rule in words.", "Unlike the print dialog the editor cannot know which tape or roll will be loaded when the rule fires, so the direction control has no disabled states here; a hint says what happens when the medium cannot print the choice. The Place kind field is focused in the 390 × 500 shot (on-screen keyboard); the field and the Save bar stay in view."],
  styles: ["The style select open, each entry with its one-line description."],
  classic: ["A rule migrated from rc.2: its stored layout (content type “QR code with two lines”, preset “Compact”) becomes the style Classic with those two values, shown in the two selects with a note that they were stored with the rule. Nothing about the rule changes until it is edited. The migration table is spec 9.2."],
  tower: ["The Tower chosen: the direction is fixed to Across, so the control shows it chosen and the other two options disabled; the hint repeats that the Tower is always across."],
};
const S1 = "Kept · kind is <em>thing</em> → print now on <em>Tape printer 1 (P-touch)</em>, style <em>Kept style</em>, direction <em>Automatic</em>, copies as chosen in Kept";
export default {
  file: "p5b-05-kept-rule-editor",
  title: "P5b-5 Rule editor, Kept styles",
  views: ["editor", "styles", "classic", "tower"],
  viewSpecs: [{ id: "editor", kb: true }, { id: "styles" }, { id: "classic" }, { id: "tower" }],
  css: P5CSS + P5B2CSS + `.cond{display:grid;grid-template-columns:minmax(0,11rem) minmax(0,11rem) minmax(0,1fr) auto;gap:12px;align-items:start;padding:12px;border-radius:var(--r-2);background:var(--sunken)}.cond .condrm{margin-top:22px}
  .chips{display:flex;flex-wrap:wrap;gap:6px}.chip{display:inline-flex;align-items:center;gap:6px;min-height:44px;padding:0 14px;border:1px solid var(--line-strong);border-radius:999px;background:var(--surface);font-size:13px;font-weight:700;color:var(--ink-2)}.chip.on{background:var(--info-soft);border-color:var(--link);color:var(--ink)}.chip svg{width:14px;height:14px}
  .dcard{border:1px solid var(--line)}.editor{max-width:60rem}.dcard .dc{max-width:none}
  @media(max-width:1023px){.cond{grid-template-columns:minmax(0,1fr)}.cond .condrm{margin-top:0;justify-self:start}}
  .editor header .badge{align-self:flex-start}.savebar{max-width:60rem;margin:0}@media(max-width:1023px){.savebar{margin:0 -16px}}`,
  body: () => settingsFrame3(views({
    editor: page({ crumb: "Things on tape", kindOn: "thing", kb: true, dec: { style: "kept" }, sentence: S1 }),
    styles: page({ crumb: "Things on tape", kindOn: "thing", dec: { style: "kept", list: true }, sentence: S1 }),
    classic: page({ crumb: "Boxes wait for a sheet", kindOn: "container", dec: { style: "classic", type: "qr_two_lines", preset: "compact", migrated: true }, sentence: "Kept · kind is <em>container</em> → print now on <em>Tape printer 1 (P-touch)</em>, style <em>Classic</em> (<em>QR code with two lines</em>, <em>Compact</em>), direction <em>Automatic</em>, copies as chosen in Kept" }),
    tower: page({ crumb: "Places as towers", kindOn: "place", dec: { style: "tower", dir: "across" }, sentence: "Kept · kind is <em>place</em> → print now on <em>Tape printer 1 (P-touch)</em>, style <em>Tower</em>, direction <em>Across</em>, copies as chosen in Kept" }),
  }, NOTES), { active: "Print rules" }),
};
