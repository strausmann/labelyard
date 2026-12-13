// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-5 — Rule list (D1, D21): /settings/rules, groups per integration, ordered rows, "Otherwise" default row.

import { badge, btn, icon, note } from "../lib.mjs";
import { P3CSS, RULES, ic, sentence, settingsFrame3, sw, views } from "../p3lib.mjs";

const KEPT = [
  { name: "Created", s: ["event is", "thing created"], out: "Print in the <b>inbox</b>, layout <b>2 lines</b>", badge: "Preset", on: true },
  { name: "Moved", s: ["event is", "thing moved"], out: "Print in the <b>inbox</b>, layout <b>2 lines</b>", badge: "Preset", on: true },
  { name: "Updated", s: ["event is", "thing updated"], out: "<b>Do not print</b>", badge: "Preset", on: true, skip: true },
];

const row = (r, i, n, int, { drag = false, drop = false } = {}) => `${drop ? '<li class="dropline" aria-hidden="true"></li>' : ""}<li class="rrow${r.never ? " never" : ""}${r.on ? "" : " off"}${drag ? " drag" : ""}">
  <span class="grip" role="img" aria-label="Drag to reorder">${ic("grip", 20)}</span>${sw(r.on, "Rule enabled")}
  <span class="rbody"><span class="rsum">${r.name ? `<b>${r.name}</b><span class="small muted">${sentence(r, int)}</span>` : `<b class="sent">${sentence(r, int)}</b>`}</span>
    <span class="row g8 wrap-row" style="gap:6px">${r.skip ? badge("Do not print", "plain", "ban") : ""}${r.badge ? badge(r.badge, r.badge === "Preset" ? "info" : "plain", r.badge === "Preset" ? "check" : "history") : ""}${r.never ? badge("Never reached", "warn", "warn") : ""}</span></span>
  <span class="racts"><span class="mv" role="img" aria-label="Move up">${ic("up", 20)}</span><span class="mv" role="img" aria-label="Move down">${ic("down", 20)}</span><a class="btn sm" href="#" aria-label="Edit rule">${ic("pencil", 16)}<span class="rm-t">Edit</span></a></span></li>`;

const otherwise = (text, never = false) => `<li class="rrow other${never ? " never" : ""}"><span class="grip" aria-hidden="true"></span><span class="sw2" aria-hidden="true"></span><span class="rbody"><span class="rsum"><b class="sent">Otherwise → ${text}</b></span>
  <span class="row g8 wrap-row" style="gap:6px">${badge("Integration default", "plain", "check")}${never ? badge("Never reached", "warn", "warn") : ""}</span></span><span class="racts"><a class="btn sm" href="#" aria-label="Edit the default">${ic("pencil", 16)}<span class="rm-t">Edit default</span></a></span></li>`;

const group = (name, rules, other, { add = true, extra = "", drag = false, restore = false } = {}) => `<section class="panel col g12 rgroup" aria-label="${name}"><header class="row between wrap-row g8"><div class="row g8"><span class="ico">${icon("chevron", 20)}</span><h2 class="section">${name}</h2>${badge(rules.length === 0 ? "No rules" : rules.length === 1 ? "1 rule" : `${rules.length} rules`, "plain")}</div><div class="row g8 wrap-row">${restore ? btn("Restore the preset rules", "sm") : ""}${add ? btn("Add rule", "sm", "plus") : ""}</div></header>
  ${rules.length === 0 ? `<div class="empty"><p class="bold">No rules yet</p><p class="small muted">Every ${name} label is handled by the default below. Add a rule to send some labels elsewhere, or not to print them.</p></div>` : ""}
  <ul class="rlist">${rules.map((r, i) => row(r, i, rules.length, name, { drag: drag && i === 1, drop: drag && i === 3 })).join("")}${other}</ul>${extra}</section>`;

const page = (drag) => `<div class="col g24"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">Print rules</span></nav>
  <header class="row between wrap-row g16"><div class="col g4"><h2 class="title">Print rules</h2><p class="muted" style="max-width:46rem">One ordered set of rules decides, for each label another app sends, whether it prints now, waits in the inbox or is not printed. The first rule that fits wins; everything else follows the integration's default.</p></div><a class="btn" href="#">${ic("play", 18)}Test rules</a></header>
  ${group("Grocy", RULES.grocy, otherwise("Print now on <b>Tape printer 1 (P-touch)</b>, layout <b>2 lines</b>", true), { drag })}
  ${group("Kept", KEPT, otherwise("Print in the <b>inbox</b>, layout <b>2 lines</b>"), { restore: true })}
  ${group("Fridge Assistant", [], otherwise("Print in the <b>inbox</b>, layout <b>2 lines</b>"))}</div>`;

export default {
  file: "p3-05-rule-list",
  title: "P3-5 Print rules: the list",
  views: ["default", "drag"],
  viewSpecs: [{ id: "default" }, { id: "drag" }],
  css: P3CSS + `.rgroup .ico{display:inline-flex;color:var(--ink-3)}.rlist{display:flex;flex-direction:column;gap:6px}
  .rrow{display:grid;grid-template-columns:36px 44px minmax(0,1fr) auto;gap:4px 8px;align-items:center;padding:6px 8px 6px 2px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}
  .rrow.off .rsum{opacity:.6}.rrow.never{background:var(--sunken)}.rrow.never .rsum{color:var(--ink-3)}.rrow.other{background:var(--sunken);border-style:dashed}
  .grip{display:flex;align-items:center;justify-content:center;height:44px;color:var(--ink-3);cursor:grab}
  .rbody{display:flex;flex-direction:column;gap:4px;min-width:0;padding:4px 0}.rsum{display:flex;flex-direction:column;gap:2px;overflow-wrap:anywhere}.sent{font-weight:700;font-size:15px}.sent em,.rsum em{font-style:normal;font-weight:700;color:var(--link)}
  .racts{display:flex;align-items:center;gap:4px}.mv{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;border:1px solid var(--line-strong);border-radius:var(--r-2);background:var(--surface);color:var(--ink-2)}
  .rrow.drag{box-shadow:0 10px 30px rgba(0,0,0,.25);border-color:var(--link);transform:rotate(-.4deg);background:var(--surface)}.dropline{height:3px;border-radius:2px;background:var(--link);margin:2px 0}
  .empty{padding:16px;border:1px dashed var(--line-strong);border-radius:var(--r-2);text-align:left}
  @media(max-width:639px){.rrow{grid-template-columns:36px 44px minmax(0,1fr);grid-template-areas:"g s b" ". a a"}.rrow .grip{grid-area:g}.rrow .sw2{grid-area:s}.rrow .rbody{grid-area:b}.rrow .racts{grid-area:a;justify-content:flex-end}.rrow.other .racts{justify-content:flex-start}.rm-t{display:inline}}`,
  body: () =>
    settingsFrame3(
      views(
        { default: page(false), drag: page(true) },
        {
          default: [
            "A new settings page, /settings/rules, reached from a new “Print rules” section of Settings (and from each integration's Labels tab, section P3-8). One page holds the whole rule set, grouped by integration, because the order matters and the first match wins. Rules of different integrations never compete, so each group has its own order.",
            "Each row: drag handle and move up/down buttons (the buttons are for keyboard and touch), enable switch, the rule as a sentence (or its name with the sentence under it), badges. “Never reached” marks rules below a rule without conditions; the default (“Otherwise”) is the last row of a group and cannot be moved. Here, the Grocy rule “Everything else waits in the inbox” has no conditions, so the recipe rule and the default after it are never reached.",
            "Grocy's two rows marked “Migrated from Grocy label settings” are the rules the update created from the old per-label-type table: labels print exactly as before. P3 ships only the Grocy source. Kept (with its preset rules, one of them “Do not print”) and Fridge Assistant (no rules yet) are shown to check the layout; their sources arrive in P5.",
            "Phone: a row is three lines: handle and switch with the sentence, then move up, move down and Edit under it.",
          ],
          drag: ["A row being dragged: lifted, with the drop position marked. The move buttons do the same without dragging."],
        },
      ),
      { active: "Print rules" },
    ),
};
