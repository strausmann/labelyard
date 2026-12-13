// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P3-10 — Empty, error and expiry states of the cart / print inbox.

import { badge, btn, icon, note } from "../lib.mjs";
import { LINES, P3CSS, app, cartContent, ic, views } from "../p3lib.mjs";

const empty = `<div class="col g24"><header class="col g4"><h1 class="title">Cart</h1><p class="muted">The print inbox. Every device sees the same list, and other apps can add to it.</p></header>
  <section class="panel col g16 emptybox" aria-labelledby="em-h"><span class="emico">${ic("inbox", 40)}</span><h2 class="section" id="em-h">The print inbox is empty</h2>
  <p class="muted">Nothing waits to be printed. Labels get here in three ways:</p>
  <ul class="col g8 ways"><li><b>From an item.</b> Open an item and choose “Add to cart”.</li><li><b>From another app.</b> Let Grocy send its labels to the inbox in Settings › Integrations › Grocy › Labels.</li><li><b>From a sheet.</b> Scan a sheet and print what you collected onto it.</li></ul>
  <div class="row g8 wrap-row">${btn("Search items", "primary", "search")}${btn("Grocy label settings", "", "settings")}</div></section></div>`;

const full = cartContent({ sumLines: 212, sumLabels: 500, before: note("bad", "The print inbox is full: 500 of 500 labels.", "Print or remove some labels before adding more. Apps that try to add are told the inbox is full and nothing of their request is stored.", "x").replace('class="note bad"', 'class="note bad" role="alert"') });

const refreshFailed = cartContent({ before: `<div class="note bad" role="alert">${icon("x", 18)}<div class="body"><strong>The refresh did not finish.</strong><span>Spoolman and Snipe-IT did not answer. Nothing was changed and every line keeps its stored data.</span><span class="row g8 wrap-row" style="margin-top:8px"><a class="btn sm" href="#">${ic("refresh", 16)}Refresh again</a></span></div></div>` });

const expiring = cartContent({ before: `<div class="col g12"><div class="note warn" role="status">${icon("warn", 18)}<div class="body"><strong>2 labels expire in 3 days or less.</strong><span>Router, rack 2 expires in 2 days and Dish tabs, 60 pcs in 3 days. Lines are removed from the print inbox 30 days after they were added. Print them, or add them again later.</span></div></div>
  <div class="note info" role="note">${icon("info", 18)}<div class="body"><strong>2 labels expired and were removed.</strong><span>Fri 11 Dec, 03:10: two lines from Grocy were older than 30 days.</span></div></div></div>` });

const unreachable = cartContent({ flags: { 3: "fallback", 9: "fallback", 4: "unreachable" }, before: `<div class="note info" role="status">${icon("info", 18)}<div class="body"><strong>Spoolman did not answer.</strong><span>2 selected labels print from the data stored when they were added, marked “From stored data”. Spool #38 only has a name stored and cannot print until Spoolman answers. Settings › Print inbox decides this; with “current data only” none of the three would print.</span></div></div>` });

const claim = cartContent({ flags: { 1: "claim", 2: "claim", 3: "claim" }, before: `<div class="note warn" role="alert">${icon("warn", 18)}<div class="body"><strong>Another device is printing these lines.</strong><span>3 of the 7 selected labels are being printed from another device, started 40 seconds ago. Nothing was sent from here. Try again in a moment. A print that does not finish releases its lines after 5 minutes.</span><span class="row g8 wrap-row" style="margin-top:8px"><a class="btn sm" href="#">Try again</a></span></div></div>` });

export default {
  file: "p3-10-states",
  title: "P3-10 Empty, error and expiry states",
  views: ["empty", "full", "refresh-failed", "expiring", "unreachable", "claim"],
  viewSpecs: ["empty", "full", "refresh-failed", "expiring", "unreachable", "claim"].map((id) => ({ id })),
  css: P3CSS + `.emptybox{align-items:flex-start;max-width:44rem}.emico{display:inline-flex;align-items:center;justify-content:center;width:72px;height:72px;border-radius:50%;background:var(--sunken);color:var(--ink-2)}.ways{list-style:disc;padding-left:20px}.ways li{display:list-item}`,
  body: () =>
    app({
      cart: "",
      content: views(
        { empty, full, "refresh-failed": refreshFailed, expiring, unreachable, claim },
        {
          empty: ["Empty inbox: no list, no Print panel. The page says what to do: add from an item, let Grocy send labels, or scan a sheet. The top-bar cart icon shows no badge."],
          full: ["Inbox full (500 labels, copies included): the page says so and what to do. The refusal to apps is all-or-nothing (409). The button keeps working for printing."],
          "refresh-failed": ["A refresh that could not run: it says which sources did not answer and that nothing changed, with the way to retry."],
          expiring: ["Two notes: the warning three days before expiry (the two lines also carry “Expires in N days” badges), and the one-time note that lines expired and were removed. A line never disappears without one of the two."],
          unreachable: ["A source that does not answer: lines that print from stored data say so; a line with only a name stored says it cannot print until the source answers."],
          claim: ["Two devices printing the same lines: the second one is refused, nothing is sent twice, and the lines say where they are being printed."],
        },
      ),
    }),
};
