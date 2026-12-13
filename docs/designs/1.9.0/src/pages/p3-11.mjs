// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-11 — Notification centre entries for waiting, expiring and expired inbox lines (derived in the browser, plus one hub notice).

import { badge, icon } from "../lib.mjs";
import { P3CSS, app, cartContent, ic, views } from "../p3lib.mjs";

const entry = (kind, ic2, title, text, meta, action) => `<li class="nent ${kind}"><span class="nic">${icon(ic2, 20)}</span><span class="col" style="gap:2px;min-width:0"><b>${title}</b><span class="small muted wrap">${text}</span><span class="small faint">${meta}</span>${action ? `<a href="#" class="small bold" style="color:var(--link)">${action}</a>` : ""}</span></li>`;

const panel = `<div class="scrim notif-scrim" role="dialog" aria-modal="true" aria-labelledby="nt-h"><div class="notif">
  <header class="row between g8"><h2 id="nt-h">Notifications</h2><a class="btn sm" href="#">Mark all as read</a></header>
  <ul class="col g8">
   ${entry("warn", "clock", "2 labels expire in 3 days or less", "Router, rack 2 and Dish tabs, 60 pcs. Lines leave the print inbox 30 days after they were added.", "Today", "Open the cart")}
   ${entry("info", "tray", "7 labels wait in the print inbox", "Parked by other apps. Nothing prints until you choose it.", "Today", "Open the cart")}
   ${entry("info", "info", "2 labels expired and were removed", "From the print inbox, Fri 11 Dec 2026, 03:10.", "Fri 11 Dec", "")}
   ${entry("warn", "warn", "Tape printer 2 reports material low", "Printers", "Sat 12 Dec", "Open printers")}
  </ul></div></div>`;

export default {
  file: "p3-11-notifications",
  title: "P3-11 Notification centre entries",
  views: ["default"],
  modalViews: ["default"],
  viewSpecs: [{ id: "default" }],
  css: P3CSS + `.notif-scrim{justify-content:flex-end!important;align-items:flex-start!important;padding-top:64px!important}
  .notif{width:min(400px,100%);display:flex;flex-direction:column;gap:12px;padding:16px;border:1px solid var(--line-strong);border-radius:var(--r-3);background:var(--surface);box-shadow:0 18px 50px rgba(0,0,0,.28);max-height:calc(100dvh - 80px);overflow:auto}.notif h2{font-size:20px}
  .nent{display:flex;gap:12px;padding:12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface)}.nic{display:flex;align-items:center;justify-content:center;width:36px;height:36px;border-radius:50%;flex:none;background:var(--sunken);color:var(--ink-2)}
  .nent.warn .nic{background:var(--warn-soft);color:var(--warn)}.nent.info .nic{background:var(--info-soft);color:var(--link)}
  @media(max-width:639px){.notif-scrim{padding:56px 0 0!important}.notif{width:100%;border-radius:var(--r-3) var(--r-3) 0 0;min-height:calc(100dvh - 56px)}}`,
  body: () =>
    app({
      bell: "3",
      content: views({ default: cartContent({}) + panel }, {
        default: [
          "The centre derives its entries in the browser, so the inbox adds one input: the summary of the inbox. Waiting: “N labels wait in the print inbox” counts labels that other apps parked (not those you added yourself). Expiring: “N labels expire in 3 days or less” (warning). A changed count is a new entry, as the centre already works.",
          "Removal at expiry cannot be worked out from what is left, so the hub writes one note (“N labels expired and were removed”), served with the existing hub notes. An older version ignores a note kind it does not know.",
          "On a phone the centre is a full-height sheet from the top bar. Each entry opens the cart.",
        ],
      }),
    }),
};
