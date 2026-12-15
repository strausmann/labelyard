// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5a-2 — The secret dialog: generate in the browser, show once, copy, confirm; the rotate flow.

import { ADDRESS, FP_NEW, FP_OLD, P5CSS, SECRET, badge, btn, ic, icon, kept, tabContent, views } from "../p5alib.mjs";

const secretBox = (sel = false) => `<div class="secretbox${sel ? " sel" : ""}" tabindex="0" role="textbox" aria-readonly="true" aria-label="Secret, 64 characters" data-kbfocus><span class="sg">${SECRET.slice(0, 4).map((g) => `<span>${g}</span>`).join("")}</span><span class="sg">${SECRET.slice(4).map((g) => `<span>${g}</span>`).join("")}</span></div>`;
const confirm = (on) => `<label class="check"><span class="box${on ? " on" : ""}">${on ? icon("check", 14) : ""}</span><span>I copied the secret</span></label>`;

/** One dialog. kind: gen | copied | failed | rotate-shown | error | rotate-confirm */
function dialog(kind) {
  const rot = kind === "rotate-shown";
  const title = kind === "rotate-confirm" ? "Rotate the secret?" : kind === "error" ? "The secret was not saved" : rot ? "New secret for the Kept webhook" : "Secret for the Kept webhook";
  let body = "", foot = "";
  if (kind === "rotate-confirm") {
    body = `<p>Labelyard creates a new secret and shows it once. The current secret (fingerprint <code class="fp">${FP_OLD}</code>) keeps working for <b>60 minutes</b>, so you can change Kept without a failed print in between.</p>
      <p>After 60 minutes the current secret stops working. You can end that earlier with “Remove previous now”.</p>`;
    foot = `${btn("Cancel")}${btn("Rotate and show the new secret", "primary", "lock")}`;
  } else if (kind === "error") {
    body = `<div class="note bad" role="alert">${icon("x", 18)}<div class="body"><strong>Labelyard could not reach its server.</strong><span>Nothing changed: the old secret, if there was one, still works. No new secret was shown, so there is nothing to lose.</span></div></div>`;
    foot = `${btn("Close")}${btn("Try again", "primary")}`;
  } else {
    const copied = kind === "copied", failed = kind === "failed";
    body = `<div class="note ok" role="status">${icon("check", 18)}<div class="body"><strong>${rot ? "New secret saved." : "Secret saved."}</strong><span>Fingerprint <code class="fp">${rot ? FP_NEW : FP_OLD}</code>. Labelyard keeps it sealed and cannot show it again.${rot ? "" : ""}</span></div></div>
      ${rot ? `<div class="note warn" role="note">${icon("clock", 18)}<div class="body"><strong>The previous secret works until 15:41.</strong><span>Fingerprint <code class="fp">${FP_OLD}</code>. Change Kept within the hour, press Test webhook there, then remove the previous one on the page.</span></div></div>` : ""}
      <div class="field"><label>Secret: copy it now</label>${secretBox(failed)}
        <div class="row g8 wrap-row" style="margin-top:8px">${copied ? `<a class="btn okbtn" href="#">${icon("check", 18)}Copied</a>` : `<a class="btn" href="#">${ic("copy", 18)}Copy secret</a>`}<span class="small muted">64 characters, letters a to f and digits.</span></div>
        ${failed ? `<div class="note warn" role="alert" style="margin-top:8px">${icon("warn", 18)}<div class="body"><strong>The browser did not allow copying.</strong><span>This happens on an address without https. Select the secret above and copy it yourself: it is selected for you.</span></div></div>` : ""}</div>
      <div class="col g8"><h3 class="bold" style="font-size:15px">In Kept</h3><p class="muted">Location settings › Label webhook › Secret: paste it and save. Leave Header name empty. The address is <span class="mono wrap">${ADDRESS}</span>.</p></div>
      <div class="col g4">${confirm(copied)}<p class="hint">Closing without this loses the secret for good. If that happens, rotate again.</p></div>`;
    foot = `${btn("Close without copying", "link-btn")}<span class="grow"></span>${btn("Done", copied ? "primary" : "primary disabled")}`;
  }
  return `<div class="scrim sheet-on-phone" role="dialog" aria-modal="true" aria-labelledby="sd-h"><div class="dialog sdlg2"><header><h2 id="sd-h">${title}</h2></header><div class="body">${body}</div><footer>${foot}</footer></div></div>`;
}

const V = {
  generate: { page: "none", d: "gen" },
  copied: { page: "none", d: "copied" },
  "copy-failed": { page: "none", d: "failed" },
  "rotate-confirm": { page: "ok", d: "rotate-confirm" },
  "rotate-shown": { page: "ok", d: "rotate-shown" },
  error: { page: "none", d: "error" },
};
const NOTES = {
  generate: [
    "Press “Generate and set secret” and this dialog opens. The secret is made in the browser (<code>crypto.getRandomValues</code>, 64 hex characters), saved with one admin call and only then shown, so the secret on screen is always one that is stored. It is shown in two lines of four groups for reading aloud and checking; the groups are separate elements without spaces between them, so a manual selection copies the 64 characters with no gaps.",
    "“Done” stays disabled until “I copied the secret” is ticked, which makes losing it a deliberate act. “Close without copying” is the honest way out (the secret is already saved; rotating gives a new one). The dialog stays open while the person switches to Kept: the recipe in the spec says not to close it before pasting. Not drawn: a field to paste your own secret; the spec has the browser make it (B7). Open point: the spec names the confirm button “I have pasted it into Kept”; here the tick says “I copied the secret” and the button says “Done”, because Labelyard cannot know what was pasted.",
    "No text field has focus, so no keyboard shot. On a phone the dialog is a bottom sheet, the footer stays in view and the body scrolls.",
  ],
  copied: ["After Copy: the button turns into “Copied” with a check (not colour alone), the tick is set and Done is enabled. The tick is also set by hand."],
  "copy-failed": ["Copying can fail where the page is served over plain http (clipboard access needs https): the secret is selected and a note says to copy it by hand. This matters for a hub on a home network."],
  "rotate-confirm": ["Rotate asks first and explains the 60-minute overlap in plain words. Cancel leaves everything as it was; nothing is created until the button is pressed."],
  "rotate-shown": ["After rotating: same dialog with the new fingerprint and a second note for the previous secret (valid until 15:41). The page behind updates to the “rotated” state of P5a-1 when the dialog closes."],
  error: ["The save failed (network): nothing is shown, because a secret that was not saved must never be pasted into Kept. Try again makes a new one."],
};

export default {
  file: "p5a-02-kept-webhook-secret-dialog",
  title: "P5a-2 Kept webhook: secret dialog",
  views: Object.keys(V),
  modalViews: Object.keys(V),
  viewSpecs: Object.keys(V).map((id) => ({ id })),
  css: P5CSS + `.secretbox{display:flex;flex-direction:column;gap:6px;padding:14px 16px;border:1px solid var(--line-strong);border-radius:var(--r-2);background:var(--sunken);font-family:"Atkinson Hyperlegible Mono",monospace;font-weight:600;font-size:17px;line-height:1.3;user-select:all}
  .secretbox.sel{outline:2px solid var(--link);outline-offset:1px;background:var(--info-soft)}
  .secretbox .sg{display:flex;flex-wrap:wrap;gap:0 14px}.secretbox .sg span{display:inline-block}
  @media(max-width:639px){.secretbox{font-size:15px;padding:12px}.secretbox .sg{display:grid;grid-template-columns:repeat(2,max-content);gap:2px 22px}}
  .sdlg2{width:min(600px,100%)}.sdlg2 footer{align-items:center}.sdlg2 .grow{flex:1 1 0}
  .okbtn{border-color:var(--ok);color:var(--ok)}
  .check .box.on{background:var(--link);border-color:var(--link);color:#fff}
  @media(max-width:639px){.sdlg2 footer{justify-content:stretch}.sdlg2 footer .grow{display:none}.sdlg2 footer .btn.link-btn{order:2;flex:1 1 100%}}`,
  body: () => {
    const map = {};
    for (const [id, v] of Object.entries(V)) map[id] = tabContent(v.page).replace(/^/, "") + dialog(v.d);
    return kept(views(map, NOTES), []);
  },
};
