// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-8 — Integration default tab: Settings › Integrations › Grocy › Labels, now a default plus a summary of the rules.

import { badge, btn, field, icon, note, select, seg } from "../lib.mjs";
import { CALLS, P3CSS, RULES, ic, outcomeBadge, sentence, settingsFrame3, views } from "../p3lib.mjs";
import { crumbs, pageHead, tabBar } from "../parts.mjs";

const decision = (page) => `<section class="panel col g16" aria-labelledby="df-h"><div class="col g4"><h3 class="section" id="df-h">Default</h3><p class="muted">What happens to a Grocy label that no rule picks. Rules are checked first, in order.</p></div>
  <div class="field"><label>What happens</label>${seg(["Print now", "Print in the inbox"], "Print now")}</div>
  <div class="grid2">${field("Printer", select(page ? "Office page printer" : "Tape printer 1 (P-touch)"))}${page ? field("Sheet type", select("L4736 (4 × 8 cells)"), "A label takes the next free cell of the fullest started sheet of this type, else a new sheet.") : ""}</div>
  <div class="grid2">${field("Layout", select("2 lines (name and code)"))}</div>
  <div class="row g8 wrap-row">${btn("Save", "primary")}</div></section>`;

const summary = `<section class="panel col g12" aria-labelledby="rs-h"><div class="row between wrap-row g8"><h3 class="section" id="rs-h">Rules for Grocy</h3><a class="btn sm" href="#">${icon("pencil", 16)}Edit rules</a></div>
  <p class="muted">5 rules, checked in this order. The first one that fits a label decides.</p>
  <ol class="col g8 rsum-l">${RULES.grocy.map((r, i) => `<li class="rs${r.never ? " never" : ""}"><span class="tn">${i + 1}</span><span class="col" style="gap:4px;min-width:0"><span class="wrap">${r.name ? `<b>${r.name}</b> · ` : ""}${sentence(r, "Grocy").replace(/^Grocy · /, "")}</span><span class="row g8 wrap-row" style="gap:6px">${r.badge ? badge(r.badge, "plain", "history") : ""}${r.never ? badge("Never reached", "warn", "warn") : ""}${r.skip ? badge("Do not print", "plain", "ban") : ""}</span></span></li>`).join("")}</ol></section>`;

const cfg = `<section class="panel col g12" aria-labelledby="cf-h"><h3 class="section" id="cf-h">In Grocy's config.php</h3>
    <p>Add these lines to Grocy's <code>data/config.php</code> and replace <code>&lt;print-key&gt;</code> with an API key of this hub.</p>
    <pre class="cfg" tabindex="0" role="region" aria-label="Lines for Grocy's config.php"><code>Setting('FEATURE_FLAG_LABEL_PRINTER', true);
Setting('LABEL_PRINTER_WEBHOOK', 'https://labels.example.invalid/api/v1/webhook/grocy/label?token=&lt;print-key&gt;');
Setting('LABEL_PRINTER_RUN_SERVER', true);
Setting('LABEL_PRINTER_HOOK_JSON', true);</code></pre>
    <div>${btn("Copy lines")}</div>
    <div class="note info" style="flex-direction:column">${badge("About the key", "warn", "warn")}<span>Use a key with the print scope, restricted to the label printer. Grocy writes the address with the key to its own log, and shows it to the Grocy user when the hub refuses a label or does not answer within 2 seconds.</span><span>Create the key under <a href="#">Access and keys</a>.</span></div></section>`;

const calls = `<section class="panel col g12" aria-labelledby="lc-h"><div class="row between wrap-row g8"><h3 class="section" id="lc-h">Last calls</h3><a class="btn sm" href="#">Open the call log</a></div>
  <ul class="col g8">${CALLS.filter((c) => c[3] === "grocy/label").slice(0, 5).map((c) => `<li class="lcall${c[9] === "bad" ? " badrow" : ""}"><time title="${c[2]}">${c[1]}</time><span>${outcomeBadge(c[6])}</span><span class="small muted wrap">${c[7]}</span></li>`).join("")}</ul></section>`;

const tab = (page) => `<div class="col g16">${crumbs("grocy", "Labels")}${pageHead("grocy", "ok")}${tabBar("grocy", "Labels")}
  <section class="panel col g12" aria-label="Labels"><div class="row between wrap-row g8"><h3 class="section">Grocy labels</h3>${badge("On", "ok", "check")}</div>
    <p class="muted">Grocy can send its own labels to this hub: products, stock entries, chores, batteries and recipes. The default and the rules below decide what happens to each one.</p>
    <div class="field"><label>Print Grocy's labels</label><span class="check"><span class="box on">${icon("check", 14)}</span><span>On</span></span><p class="hint">While this is off, the hub refuses labels from Grocy.</p></div></section>
  ${note("info", "Your earlier settings were moved.", "The old per-label-type table became the default below and 2 rules marked “Migrated”. Labels print exactly as before.", "info")}
  ${decision(page)}${summary}${cfg}${calls}</div>`;

export default {
  file: "p3-08-grocy-labels-default",
  title: "P3-8 Settings: Grocy labels (default and rules)",
  views: ["default", "page"],
  viewSpecs: [{ id: "default" }, { id: "page" }],
  css: P3CSS + `.cfg{margin:0;max-width:100%;overflow-x:auto;border-radius:var(--r-2);background:var(--sunken);padding:12px;font-size:13px}.cfg code{font-family:"Atkinson Hyperlegible Mono",monospace}.note.info .badge{align-self:flex-start}
  .rs{display:grid;grid-template-columns:28px minmax(0,1fr);gap:8px;padding:10px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface);font-size:13px}.rs.never{background:var(--sunken);color:var(--ink-3)}.rs .tn{font-weight:700;color:var(--ink-3)}.rs em{font-style:normal;font-weight:700;color:var(--link)}
  .lcall{display:grid;grid-template-columns:8.5rem auto minmax(0,1fr);gap:12px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:var(--r-2);font-size:13px}.lcall.badrow{background:var(--bad-soft)}
  @media(max-width:639px){.lcall{grid-template-columns:minmax(0,1fr) auto}.lcall .small{grid-column:1/-1}}`,
  body: () =>
    settingsFrame3(
      views({ default: tab(false), page: tab(true) }, {
        default: [
          "The Labels tab (address unchanged: <code>/settings/integrations/grocy/labels</code>) keeps the enable switch and the config.php lines with the key advice. The per-label-type table is gone: the default decision replaces it (what happens, printer, layout), and the rules sit on their own page. The tab shows a read-only summary of the Grocy rules in order, with “Edit rules” to the central page, and the last calls with a link to the call log.",
          "Installations that already used the Grocy label webhook see a note: their per-type settings became the default plus “Migrated” rules, and labels print exactly as before. A newly set-up integration has no stored default and parks in the inbox on any printer kind until someone changes it.",
          "Phone: panels stack; the summary rows and the call rows wrap.",
        ],
        page: ["When the default's printer is a page printer, the sheet type appears. A tape printer has no sheet type, so the field is not shown (view default)."],
      }),
      { active: "Integrations" },
    ),
};
