// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P4-4 — Settings › Integrations › Snipe-IT › Connection: the new switch "Show person names" (D10), off by default.

import { note } from "../lib.mjs";
import { actionBar, connectionPanel, crumbs, pageHead, sealed, settingsFrame, tabBar } from "../parts.mjs";
import { P4CSS, ic, icon, views } from "../p4lib.mjs";
import { sw } from "../p3lib.mjs";

const panel = (on) => `<section class="panel col g12" aria-labelledby="pn-h"><h2 class="section" id="pn-h">Item details</h2>
  <div class="sw3"><span class="sw2${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-labelledby="pn-l pn-d"><i></i></span><div class="col g4"><b id="pn-l">Show person names</b>
  <p class="muted" id="pn-d">${on ? "On: item pages and search results show who an asset is checked out to." : "Off: item pages and search results hide who an asset is checked out to. Names are personal data."}</p>
  <p class="small muted">${on ? `${icon("info", 14)} Applies to everyone who can look up Snipe-IT items, from the next page load.` : "Applies to everyone who can look up Snipe-IT items. Everything else about the item stays visible."}</p></div></div></section>`;

const N = {
    off: [
      "Decision D10: person names are hidden by default, with a switch per integration. The switch sits in its own “Item details” panel on the integration's page, below the connection; the page stays single-tab for Snipe-IT (no tab bar, as in P2-4).",
      "One line says what it does and why it is off (personal data). The switch is a real switch with a label and a description, 44 px target, and saves with the page's Save button like the other fields (so it takes part in the unsaved-changes guard).",
      "Only admins see this page. Today Snipe-IT is the only integration with a person field (“Assigned to”); a switch appears on another integration's page as soon as it has one.",
    ],
    on: ["Switch on, unsaved: the page's Save bar is active. The explanation changes to say what is now shown."],
};

const page = (on) => settingsFrame(
  `<div class="col g16">${crumbs("snipeit", "Connection")}${pageHead("snipeit", "ok")}${tabBar("snipeit", "Connection")}
  <div role="status">${note("ok", "Connected", "Snipe-IT answered. Last checked 2 min ago.")}</div>
  <section class="panel col g16" aria-label="Connection">${connectionPanel("snipeit", { secret: sealed("API key") })}</section>
  ${panel(on)}${actionBar({ dirty: on })}</div>`,
  { notes: N[on ? 'on' : 'off'] },
);

export default {
  file: "p4-04-person-names-switch",
  title: "P4-4 Settings: show person names",
  views: ["off", "on"],
  viewSpecs: [{ id: "off" }, { id: "on" }],
  css: P4CSS,
  body: () => views({ off: page(false), on: page(true) }),
};
