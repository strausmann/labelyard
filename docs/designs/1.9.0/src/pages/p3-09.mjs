// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-9 — Webhook call log (M17): list with filters, detail, a failed call with the replay confirmation.

import { badge, btn, field, icon, note, select } from "../lib.mjs";
import { CALLS, P3CSS, ic, outcomeBadge, settingsFrame3, views } from "../p3lib.mjs";

const filters = `<div class="row g12 wrap-row filters">${field("Integration", select("All"))}${field("Outcome", select("All"))}${field("Time", select("Last 14 days"))}<a class="btn" href="#" style="align-self:flex-end">Reset</a></div>`;

const rowOf = (c) => `<tr class="${c[9] === "bad" ? "badrow" : c[9] === "warn" ? "warnrow" : ""}"><td data-l="When"><a href="#" class="bold" style="color:var(--link)"><time title="${c[2]}">${c[1]}</time></a></td>
  <td data-l="Route"><span class="mono">${c[3]}</span><br><span class="small muted">${c[4] === "none" ? "no key" : "key: " + c[4]}</span></td>
  <td data-l="Answer"><span class="tnum bold">${c[5]}</span> ${outcomeBadge(c[6])}</td><td data-l="Now" class="wrap">${c[7]}</td><td data-l="Time" class="num">${c[8]} ms</td></tr>`;

const list = `<div class="col g16"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">Webhook log</span></nav>
  <header class="col g4"><h2 class="title">Webhook log</h2><p class="muted" style="max-width:46rem">Every call to a hub webhook, rejected ones too: when, from where, what it carried, what the hub did with it, and what became of the label. Kept 14 days or 2,000 calls. Keys and tokens are never stored.</p></header>
  ${filters}
  <div class="table-wrap"><table class="tbl cards"><thead><tr><th>When</th><th>Route</th><th>Answer</th><th>Label now</th><th class="num">Time</th></tr></thead><tbody>${CALLS.map(rowOf).join("")}</tbody></table></div>
  <p class="small muted">The “Label now” column is read live from the inbox or the job, so it is never out of date.</p></div>`;

const PAY_C2 = `{
  "grocycode": "grcy:s:5:5f1c9e",
  "product": "Wheat flour 1 kg",
  "due_date": "14.02.2027"
}`;
const RESP_C2 = `{
  "job_id": "7c1e…a4",
  "outcome": "printed",
  "item_ids": [],
  "job_ids": ["7c1e…a4"]
}`;
const PAY_C7 = `{
  "grocycode": "grcy:s:9:20ab44",
  "product": "Olive oil 1 l",
  "due_date": "30.06.2027"
}`;
const RESP_C7 = `{
  "error_code": "grocy_label_printer_unavailable",
  "error_message": "The printer for this label is not available."
}`;

const detail = (c, { pay, resp, links, replay, rule, status }) => `<div class="col g16"><nav class="crumbs" aria-label="Breadcrumb"><a href="#">Settings</a><span class="sep" aria-hidden="true">›</span><a href="#">Webhook log</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${c[1]}</span></nav>
  <header class="row between wrap-row g16"><div class="row g12 wrap-row"><h2 class="title">Call ${c[2].split(", ")[1].slice(0, 5)}</h2><span class="tnum bold" style="font-size:20px">${c[5]}</span>${outcomeBadge(c[6])}</div>${replay ? `<a class="btn" href="#">${ic("refresh", 18)}Replay this call</a>` : ""}</header>
  <div class="split-wide wide-side"><div class="col g16">
    <section class="panel col g12" aria-labelledby="pl-h"><h3 class="section" id="pl-h">What the call carried</h3><p class="small muted">Shown as text. Fields named token, key, secret, signature or password are replaced before anything is stored.</p><pre class="pre" tabindex="0" aria-label="Payload">${pay}</pre>
      <p class="small"><b>Replaced:</b> <span class="mono">query.token</span></p></section>
    <section class="panel col g12" aria-labelledby="an-h"><h3 class="section" id="an-h">What the hub answered</h3><pre class="pre" tabindex="0" aria-label="Answer">${resp}</pre></section></div>
   <div class="col g16"><section class="panel col g12" aria-labelledby="wh-h"><h3 class="section" id="wh-h">The call</h3><dl class="kvbox"><dt>Received</dt><dd>${c[2]}</dd><dt>Route</dt><dd><span class="mono">POST /api/v1/webhook/${c[3]}?token=[redacted]</span></dd><dt>Key</dt><dd>${c[4]}</dd><dt>From</dt><dd><span class="mono">198.51.100.23</span> · Grocy/4.2 (php)</dd><dt>Content</dt><dd>application/json · 96 bytes</dd><dt>Rule</dt><dd>${rule}</dd><dt>Time</dt><dd>${c[8]} ms of the 2 s Grocy waits</dd></dl></section>
    <section class="panel col g12" aria-labelledby="nw-h"><h3 class="section" id="nw-h">What became of it</h3><p class="bold">${status}</p>${links}</section></div></div></div>`;

const okLinks = `<ul class="col g8"><li><a href="#" class="bold" style="color:var(--link)">Job 7c1e…a4</a><br><span class="small muted">Sheet L4736-0012, cell 25 · Done</span></li><li><a href="#" class="bold" style="color:var(--link)">Sheet L4736-0012</a></li></ul>`;
const badLinks = `<p class="small muted">No job and no inbox line: the call was refused before anything was made.</p>`;

const replayModal = `<div class="scrim sheet-on-phone" role="alertdialog" aria-modal="true" aria-labelledby="rp-h" aria-describedby="rp-d"><div class="dialog">
  <header><h2 id="rp-h">Replay this call?</h2></header>
  <div class="body"><p id="rp-d">The stored payload is run through the rules as they are now, as if Grocy had sent it again. If a rule says “print now”, it prints. The result is a new record in the log, linked to this one.</p>
    ${note("warn", "Check first", "Office page printer was switched off when this call came in. It is now on, so this call would print on sheet L4736-0012.", "warn")}</div>
  <footer><a class="btn" href="#">Cancel</a><a class="btn primary" href="#">Replay call</a></footer></div></div>`;

const FAILED = detail(CALLS[6], { pay: PAY_C7, resp: RESP_C7, links: badLinks, replay: true, rule: "Rule 1: label type is stock entry", status: "Not printed: Office page printer was switched off" });

export default {
  file: "p3-09-webhook-log",
  title: "P3-9 Webhook call log",
  views: ["list", "detail", "failed", "replay"],
  modalViews: ["replay"],
  viewSpecs: [{ id: "list" }, { id: "detail" }, { id: "failed" }, { id: "replay" }],
  css: P3CSS + `.filters .field{min-width:11rem}.badrow td{background:var(--bad-soft)}.warnrow td{background:var(--warn-soft)}.tbl.cards td time{white-space:nowrap}
  @media(max-width:639px){.tbl.cards tr.badrow{background:var(--bad-soft)}.tbl.cards tr.warnrow{background:var(--warn-soft)}.filters .field{flex:1 1 100%}}`,
  body: () =>
    settingsFrame3(
      views(
        {
          list: list,
          detail: detail(CALLS[1], { pay: PAY_C2, resp: RESP_C2, links: okLinks, replay: false, rule: "Rule 1: label type is stock entry", status: "Printed on sheet L4736-0012, cell 25" }),
          failed: FAILED,
          replay: FAILED + replayModal,
        },
        {
          list: [
            "Admin only: /settings/webhook-log. Every call to the Grocy label webhook, the two older webhooks and the inbox add route made with a key is one row, rejected calls too (a 401 is highlighted red, a 503 amber). Filters: integration, outcome, time. “Label now” is read live from the inbox line or the job, never copied. Phone: rows become labelled cards.",
          ],
          detail: ["The call as the hub saw it: the payload as text with secrets already replaced, the hub's answer, the rule that decided, how long it took (Grocy waits 2 seconds), and links to the job and the sheet it produced."],
          failed: ["A call refused for a configuration reason (printer switched off) can be replayed after the cause is fixed. This is the last, cuttable task of the package. No replay for failed authentication."],
          replay: ["The replay asks first, because it can print, and says what would happen now."],
        },
      ),
      { active: "Webhook log" },
    ),
};
