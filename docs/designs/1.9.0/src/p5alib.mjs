// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pieces shared by the P5a mockups (Kept label webhook). "Now" in every P5a page is Tue 15 Dec 2026, 15:12.
// All hosts, names, codes and the "secret" are invented. The secret is drawn from words that are obviously not random
// (the real one comes from crypto.getRandomValues in the browser and is never stored in a mockup).
import { badge, btn, field, icon, input, note, select, seg, stepper } from "./lib.mjs";
import { P4CSS, ic } from "./p4lib.mjs";
import { qr, settingsFrame3, sw, views } from "./p3lib.mjs";

export { P4CSS, badge, btn, field, ic, icon, input, note, qr, select, seg, settingsFrame3, stepper, sw, views };

export const ADDRESS = "https://labels.example.invalid/api/v1/webhook/kept/label";
export const FP_OLD = "9e4b27d1";
export const FP_NEW = "b81f06ac";
/** 8 groups of 8 hex characters. Obviously invented. */
export const SECRET = ["decafbad", "0badc0de", "feedface", "c0ffee00", "badc0ded", "deadbeef", "facefeed", "0ddba115"];

// ---------- text, English and German (the German view checks text length; everything else is English) ----------
const TX = {
  en: {
    settings: "Settings", integrations: "Integrations", kept: "Kept", tabConn: "Connection", tabHook: "Label webhook", openPage: "Open Kept page",
    connected: "Connected", notset: "Not set up", on: "On", off: "Off",
    title: "Receive Kept labels",
    desc: "When someone presses Print in Kept, Kept sends the label here. Your rules below decide where it prints, or whether it waits in the print inbox.",
    swNeedsSecret: "Set a secret first. The webhook can only be switched on once it has a secret.",
    swOn: "On: Labelyard accepts labels from Kept that carry a valid signature.",
    swOff: "Off: Labelyard refuses every call from Kept with “service unavailable”. The secret is kept.",
    lastDelivery: "Last delivery", lastTest: "Last test", none: "None yet", noneSub: "Labels from Kept show up here.", noneTest: "Press Test webhook in Kept to try the address and secret.",
    connectH: "Connect Kept", connectSub: "Paste the address and the secret into Kept: Location settings › Label webhook.",
    address: "Address", addressHint: "Kept posts every label to this address.", copy: "Copy", copied: "Copied",
    secret: "Secret", noSecret: "No secret yet", gen: "Generate and set secret",
    genHint: "Labelyard makes the secret in your browser and shows it once. It is stored sealed and can never be shown again.",
    secretSet: "A secret is set", fp: "Fingerprint", changed: "Changed", rotate: "Rotate secret", remove: "Remove secret",
    fpHint: "The fingerprint tells secrets apart. It is not the secret.",
    prev: "Previous secret", prevLeft: "29 min left", prevUntil: "valid until 15:41", removePrev: "Remove previous now",
    prevHint: "Both secrets work until then. Change the secret in Kept, press Test webhook there, then remove the previous one.",
    setupH: "Settings in Kept",
    setup: [
      ["Where", "Kept › Location settings › Label webhook › Set up a webhook."],
      ["Header name", "Leave it empty. Labelyard checks the signature only, so the secret never travels over the network."],
      ["Private addresses", "Labelyard on your home network? In Kept, Admin › Sign-up › Allow private addresses must be on."],
      ["Clocks", "Both servers need the right time. Labelyard refuses a signature that is more than 5 minutes off."],
    ],
    noConn: "Works without the Kept connection.", noConnText: "Labels arrive and print without it. With the connection (Connection tab) the QR code uses your Kept web address and lines in the print inbox can be refreshed.",
    otherH: "Otherwise", otherSub: "What happens to a Kept label that no rule picks. Rules are checked first, in order.",
    what: "What happens", printNow: "Print now", inbox: "Print in the inbox", layout: "Layout", layoutVal: "QR code with three lines",
    copiesH: "Copies", copiesVal: "As chosen in Kept", copiesHint: "The person who presses Print in Kept picks the number. A rule cannot change it.",
    otherNew: "New setup: Kept labels wait in the print inbox until you add rules or change this.", save: "Save",
    rulesH: "Rules for Kept", editRules: "Edit rules", newRule: "New rule", rulesCount: "4 rules, checked in this order. The first one that fits a label decides.",
    noRules: "No rules yet. Every Kept label waits in the print inbox. Examples you can build in the rule editor:",
    ex: ["Things go to the QL roll: kind is thing → print now on the roll.", "Rooms and areas go to the tape: kind is place and place kind is not shelf → print now on the P-touch.", "Boxes wait for a sheet: kind is container → print in the inbox, so several boxes fill one sheet."],
    callsH: "Last calls", callsOpen: "Open the call log", noCalls: "No calls yet. Deliveries from Kept and test results are listed here.",
    oPrinted: "Printed", oParked: "Parked", oTest: "Test", oRefused: "Refused",
  },
  de: {
    settings: "Einstellungen", integrations: "Integrationen", kept: "Kept", tabConn: "Verbindung", tabHook: "Label-Webhook", openPage: "Kept-Seite öffnen",
    connected: "Verbunden", notset: "Nicht eingerichtet", on: "An", off: "Aus",
    title: "Kept-Labels empfangen",
    desc: "Wenn jemand in Kept auf Drucken tippt, schickt Kept das Label hierher. Deine Regeln unten entscheiden, wo es gedruckt wird oder ob es im Druck-Eingang wartet.",
    swNeedsSecret: "Lege zuerst ein Geheimnis fest. Ohne Geheimnis lässt sich der Webhook nicht einschalten.",
    swOn: "An: Labelyard nimmt Labels von Kept an, die eine gültige Signatur tragen.",
    swOff: "Aus: Labelyard weist jeden Aufruf von Kept mit „Dienst nicht verfügbar“ ab. Das Geheimnis bleibt erhalten.",
    lastDelivery: "Letzte Lieferung", lastTest: "Letzter Test", none: "Noch keine", noneSub: "Labels aus Kept erscheinen hier.", noneTest: "Tippe in Kept auf Webhook testen, um Adresse und Geheimnis zu prüfen.",
    connectH: "Kept verbinden", connectSub: "Trage Adresse und Geheimnis in Kept ein: Standort-Einstellungen › Label-Webhook.",
    address: "Adresse", addressHint: "Kept schickt jedes Label per POST an diese Adresse.", copy: "Kopieren", copied: "Kopiert",
    secret: "Geheimnis", noSecret: "Noch kein Geheimnis", gen: "Geheimnis erzeugen und festlegen",
    genHint: "Labelyard erzeugt das Geheimnis in deinem Browser und zeigt es einmal an. Es wird verschlüsselt gespeichert und nie wieder angezeigt.",
    secretSet: "Ein Geheimnis ist festgelegt", fp: "Fingerabdruck", changed: "Geändert", rotate: "Geheimnis erneuern", remove: "Geheimnis entfernen",
    fpHint: "Der Fingerabdruck hilft, Geheimnisse zu unterscheiden. Er ist nicht das Geheimnis.",
    prev: "Vorheriges Geheimnis", prevLeft: "noch 29 Min.", prevUntil: "gültig bis 15:41", removePrev: "Vorheriges jetzt entfernen",
    prevHint: "Bis dahin gelten beide Geheimnisse. Stelle Kept um, tippe dort auf Webhook testen und entferne dann das vorherige.",
    setupH: "Einstellungen in Kept",
    setup: [
      ["Wo", "Kept › Standort-Einstellungen › Label-Webhook › Webhook einrichten."],
      ["Header-Name", "Leer lassen. Labelyard prüft nur die Signatur, das Geheimnis wird dadurch nie über das Netz übertragen."],
      ["Private Adressen", "Läuft Labelyard in deinem Heimnetz? Dann muss in Kept unter Admin › Registrierung „Private Adressen erlauben“ an sein."],
      ["Uhrzeit", "Beide Server brauchen die richtige Zeit. Labelyard weist eine Signatur ab, die mehr als 5 Minuten abweicht."],
    ],
    noConn: "Funktioniert ohne die Kept-Verbindung.", noConnText: "Labels kommen an und drucken auch ohne sie. Mit der Verbindung (Reiter Verbindung) nutzt der QR-Code deine Kept-Webadresse, und Zeilen im Druck-Eingang lassen sich aktualisieren.",
    otherH: "Sonst", otherSub: "Was mit einem Kept-Label passiert, das keine Regel trifft. Zuerst werden die Regeln der Reihe nach geprüft.",
    what: "Was passiert", printNow: "Sofort drucken", inbox: "In den Druck-Eingang", layout: "Layout", layoutVal: "QR-Code mit drei Zeilen",
    copiesH: "Kopien", copiesVal: "Wie in Kept gewählt", copiesHint: "Wer in Kept auf Drucken tippt, wählt die Anzahl. Eine Regel kann sie nicht ändern.",
    otherNew: "Neu eingerichtet: Kept-Labels warten im Druck-Eingang, bis du Regeln anlegst oder das hier änderst.", save: "Speichern",
    rulesH: "Regeln für Kept", editRules: "Regeln bearbeiten", newRule: "Neue Regel", rulesCount: "4 Regeln, in dieser Reihenfolge geprüft. Die erste, die zu einem Label passt, entscheidet.",
    noRules: "Noch keine Regeln. Jedes Kept-Label wartet im Druck-Eingang. Beispiele für den Regel-Editor:",
    ex: ["Dinge auf die QL-Rolle: Art ist Ding → sofort auf der Rolle drucken.", "Räume und Bereiche auf das Band: Art ist Ort und Ortsart ist nicht Regal → sofort auf dem P-touch drucken.", "Kisten warten auf einen Bogen: Art ist Behälter → in den Druck-Eingang, damit mehrere Kisten einen Bogen füllen."],
    callsH: "Letzte Aufrufe", callsOpen: "Aufruf-Protokoll öffnen", noCalls: "Noch keine Aufrufe. Lieferungen aus Kept und Testergebnisse stehen hier.",
    oPrinted: "Gedruckt", oParked: "Wartet", oTest: "Test", oRefused: "Abgewiesen",
  },
};

const RULES = {
  en: [
    ["Things on the roll", "kind is <em>thing</em>", "Print now on <b>Label printer QL (62 mm roll)</b>, layout <b>3 lines</b>"],
    ["Rooms and areas on tape", "kind is <em>place</em> and place kind is not <em>shelf</em>", "Print now on <b>Tape printer 1 (P-touch)</b>, layout <b>2 lines</b>"],
    ["", "kind is <em>place</em>", "Print now on <b>Label printer QL (62 mm roll)</b>, layout <b>3 lines</b>"],
    ["Boxes wait for a sheet", "kind is <em>container</em>", "Print in the <b>inbox</b>, layout <b>3 lines</b>"],
  ],
  de: [
    ["Dinge auf die Rolle", "Art ist <em>Ding</em>", "Sofort auf <b>Etikettendrucker QL (Rolle 62 mm)</b>, Layout <b>3 Zeilen</b>"],
    ["Räume und Bereiche auf das Band", "Art ist <em>Ort</em> und Ortsart ist nicht <em>Regal</em>", "Sofort auf <b>Bandgerät 1 (P-touch)</b>, Layout <b>2 Zeilen</b>"],
    ["", "Art ist <em>Ort</em>", "Sofort auf <b>Etikettendrucker QL (Rolle 62 mm)</b>, Layout <b>3 Zeilen</b>"],
    ["Kisten warten auf einen Bogen", "Art ist <em>Behälter</em>", "In den <b>Druck-Eingang</b>, Layout <b>3 Zeilen</b>"],
  ],
};
export const RULE_ROWS = RULES;

// [when, full time, outcome, text]
const CALLS = {
  en: {
    ok: [
      ["4 min ago", "Tue 15 Dec 2026, 15:08:21", "printed", "Thing · Cordless drill → printed on Label printer QL (62 mm roll)"],
      ["9 min ago", "Tue 15 Dec 2026, 15:03:44", "parked", "Container · Camping gear box → waiting in the inbox, 2 copies"],
      ["Today 14:02", "Tue 15 Dec 2026, 14:02:10", "test", "Test webhook → answered 200, nothing printed"],
      ["Today 14:01", "Tue 15 Dec 2026, 14:01:37", "refused", "The signature does not match. Check the secret in Kept."],
      ["Yesterday 18:40", "Mon 14 Dec 2026, 18:40:12", "printed", "Place · Shelf B → printed on Label printer QL (62 mm roll)"],
    ],
    rot: [
      ["2 min ago", "Tue 15 Dec 2026, 15:10:05", "printed", "Thing · Cordless drill → printed on Label printer QL (62 mm roll)"],
      ["3 min ago", "Tue 15 Dec 2026, 15:09:30", "test", "Test webhook → answered 200, nothing printed"],
      ["Today 13:20", "Tue 15 Dec 2026, 13:20:48", "refused", "The signature is too old or too new. Check that both clocks are right."],
      ["Today 13:19", "Tue 15 Dec 2026, 13:19:02", "refused", "The signature is too old or too new. Check that both clocks are right."],
      ["Yesterday 18:40", "Mon 14 Dec 2026, 18:40:12", "printed", "Place · Shelf B → printed on Label printer QL (62 mm roll)"],
    ],
  },
  de: {
    ok: [
      ["vor 4 Min.", "Di 15. Dez. 2026, 15:08:21", "printed", "Ding · Akkuschrauber → gedruckt auf Etikettendrucker QL (Rolle 62 mm)"],
      ["vor 9 Min.", "Di 15. Dez. 2026, 15:03:44", "parked", "Behälter · Kiste Campingausrüstung → wartet im Druck-Eingang, 2 Kopien"],
      ["Heute 14:02", "Di 15. Dez. 2026, 14:02:10", "test", "Webhook-Test → Antwort 200, nichts gedruckt"],
      ["Heute 14:01", "Di 15. Dez. 2026, 14:01:37", "refused", "Die Signatur stimmt nicht. Prüfe das Geheimnis in Kept."],
      ["Gestern 18:40", "Mo 14. Dez. 2026, 18:40:12", "printed", "Ort · Regal B → gedruckt auf Etikettendrucker QL (Rolle 62 mm)"],
    ],
  },
};

const outcome = (o, t) => (o === "printed" ? badge(t.oPrinted, "ok", "check") : o === "parked" ? badge(t.oParked, "info", "tray") : o === "test" ? badge(t.oTest, "plain", "check") : badge(t.oRefused, "bad", "x"));

// ---------- the tab ----------
const tabs = (t) => `<nav class="tabs" aria-label="Kept sections"><a class="t" href="#">${t.tabConn}</a><a class="t on" href="#" aria-current="page">${t.tabHook}</a></nav>`;
const crumbs = (t) => `<nav class="crumbs" aria-label="Breadcrumb"><a href="#">${t.settings}</a><span class="sep" aria-hidden="true">›</span><a href="#">${t.integrations}</a><span class="sep" aria-hidden="true">›</span><a href="#">${t.kept}</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${t.tabHook}</span></nav>`;
const head = (t, conn) => `<header class="row between wrap-row g16"><div class="row g12 wrap-row"><h2 class="title">${t.kept}</h2>${conn ? badge(t.connected, "ok", "check") : badge(t.notset, "plain", "info")}</div>${btn(t.openPage, "", "link")}</header>`;

const statusPanel = (t, state) => {
  const on = state !== "none";
  const sub = state === "none" ? t.swNeedsSecret : t.swOn;
  const dl = state === "none" ? [t.none, t.noneSub] : state === "ok" ? [t.lang === "de" ? "vor 4 Min." : "4 min ago", t.lang === "de" ? "Gedruckt · Akkuschrauber auf der Rolle" : "Printed · Cordless drill on the QL roll"] : ["2 min ago", "Printed · Cordless drill on the QL roll"];
  const lt = state === "none" ? [t.none, t.noneTest] : state === "ok" ? [t.lang === "de" ? "Heute 14:02" : "Today 14:02", t.lang === "de" ? "Antwort 200. Nichts gedruckt." : "Answered 200. Nothing printed."] : ["Today 15:09", "Answered 200. Nothing printed."];
  return `<section class="panel col g16" aria-labelledby="st-h"><div class="sw3"><span class="sw2${on ? " on" : " dis"}" role="switch" aria-checked="${on}"${on ? "" : ' aria-disabled="true"'} aria-labelledby="st-h st-d"><i></i></span>
   <div class="col g4"><div class="row g8 wrap-row"><h3 class="section" id="st-h">${t.title}</h3>${on ? badge(t.on, "ok", "check") : badge(t.off, "plain", "ban")}</div><p class="muted" id="st-d">${t.desc}</p><p class="small muted">${icon("info", 14)} ${sub}</p></div></div>
   <div class="stats"><div class="stat"><span class="small muted">${t.lastDelivery}</span><b>${dl[0]}</b><span class="small muted">${dl[1]}</span></div><div class="stat"><span class="small muted">${t.lastTest}</span><b>${lt[0]}</b><span class="small muted">${lt[1]}</span></div></div></section>`;
};

const secretBlock = (t, state) => {
  if (state === "none")
    return field(t.secret, `<div class="row g12 wrap-row"><span class="muted">${icon("lock", 16)} ${t.noSecret}</span>${btn(t.gen, "primary", "lock")}</div>`, t.genHint);
  const fp = state === "ok" ? FP_OLD : FP_NEW;
  const when = state === "ok" ? (t.lang === "de" ? "Mo 14. Dez. 2026, 18:20" : "Mon 14 Dec 2026, 18:20") : t.lang === "de" ? "Heute, 14:41" : "Today, 14:41";
  const main = `<div class="row g12 wrap-row between"><div class="col g4"><span class="row g8 wrap-row"><b>${icon("lock", 16)} ${t.secretSet}</b></span><span class="small muted">${t.fp} <code class="fp">${fp}</code> · ${t.changed} ${when}</span></div><div class="row g8 wrap-row">${btn(t.rotate)}${btn(t.remove, "danger")}</div></div>`;
  const prev =
    state === "rot"
      ? `<div class="prevbox col g8" role="status"><div class="row between wrap-row g8"><span class="row g8 wrap-row"><b>${icon("clock", 16)} ${t.prev}</b><span class="small muted">${t.fp} <code class="fp">${FP_OLD}</code></span></span>${btn(t.removePrev, "sm")}</div>
        <div class="row between g8"><b>${t.prevLeft}</b><span class="small muted">${t.prevUntil}</span></div>
        <div class="cdbar" role="progressbar" aria-valuemin="0" aria-valuemax="60" aria-valuenow="29" aria-label="${t.prev}: ${t.prevLeft}"><i style="width:48%"></i></div>
        <p class="small muted">${t.prevHint}</p></div>`
      : "";
  return field(t.secret, `<div class="col g12">${main}${prev}</div>`, t.fpHint);
};

const connectPanel = (t, state) => `<section class="panel col g16" aria-labelledby="cn-h"><div class="col g4"><h3 class="section" id="cn-h">${t.connectH}</h3><p class="muted">${t.connectSub}</p></div>
  ${field(t.address, `<div class="row g8 wrap-row urlrow"><div class="input urlin"><span class="mono">${ADDRESS}</span></div><a class="btn" href="#">${ic("copy", 18)}${t.copy}</a></div>`, t.addressHint)}
  ${secretBlock(t, state)}
  <div class="setup col g8" role="group" aria-label="${t.setupH}"><h4 class="bold">${t.setupH}</h4><dl class="kvx setupdl">${t.setup.map((r) => `<dt>${r[0]}</dt><dd>${r[1]}</dd>`).join("")}</dl></div>
  ${state === "none" ? `<div class="note info" role="note">${icon("info", 18)}<div class="body"><strong>${t.noConn}</strong><span>${t.noConnText}</span></div></div>` : ""}</section>`;

const otherPanel = (t, state) => `<section class="panel col g16" aria-labelledby="ot-h"><div class="col g4"><h3 class="section" id="ot-h">${t.otherH}</h3><p class="muted">${t.otherSub}</p></div>
  <div class="field"><label>${t.what}</label>${seg([t.printNow, t.inbox], t.inbox)}${state === "none" ? `<p class="hint">${t.otherNew}</p>` : ""}</div>
  <div class="grid2">${field(t.layout, select(t.layoutVal))}${field(t.copiesH, `<div class="input locked"><span>${t.copiesVal}</span><span class="lockline">${icon("lock", 16)}</span></div>`, t.copiesHint)}</div>
  <div class="row g8 wrap-row">${btn(t.save, "primary")}</div></section>`;

const rulesPanel = (t, state) => {
  const rows = RULES[t.lang];
  const body =
    state === "none"
      ? `<p class="muted">${t.noRules}</p><ul class="col g8 exl">${t.ex.map((e) => `<li class="rs ex"><span class="tn">${icon("plus", 14)}</span><span class="wrap">${e}</span></li>`).join("")}</ul>`
      : `<p class="muted">${t.rulesCount}</p><ol class="col g8 rsum-l">${rows.map((r, i) => `<li class="rs"><span class="tn">${i + 1}</span><span class="wrap">${r[0] ? `<b>${r[0]}</b> · ` : ""}${t.kept} · ${r[1]} → ${r[2]}</span></li>`).join("")}</ol>`;
  return `<section class="panel col g12" aria-labelledby="ru-h"><div class="row between wrap-row g8"><h3 class="section" id="ru-h">${t.rulesH}</h3><div class="row g8 wrap-row">${state === "none" ? "" : `<a class="btn sm" href="#">${icon("pencil", 16)}${t.editRules}</a>`}<a class="btn sm${state === "none" ? " primary" : ""}" href="#">${icon("plus", 16)}${t.newRule}</a></div></div>${body}</section>`;
};

const callsPanel = (t, state) => {
  const rows = state === "none" ? [] : (CALLS[t.lang][state] ?? CALLS.en[state]);
  const body = rows.length
    ? `<ul class="col g8">${rows.map((c) => `<li class="lcall${c[2] === "refused" ? " badrow" : ""}"><time title="${c[1]}">${c[0]}</time><span>${outcome(c[2], t)}</span><span class="small wrap">${c[3]}</span></li>`).join("")}</ul>`
    : `<p class="muted">${t.noCalls}</p>`;
  return `<section class="panel col g12" aria-labelledby="lc-h"><div class="row between wrap-row g8"><h3 class="section" id="lc-h">${t.callsH}</h3><a class="btn sm" href="#">${t.callsOpen}</a></div>${body}</section>`;
};

/** The whole tab. state: none (not set up), ok (enabled and healthy), rot (secret rotated, previous still valid). */
export function tabContent(state, lang = "en") {
  const t = { ...TX[lang], lang };
  return `<div class="col g16 p5tab">${crumbs(t)}${head(t, state !== "none")}${tabs(t)}${statusPanel(t, state)}${connectPanel(t, state)}${otherPanel(t, state)}${rulesPanel(t, state)}${callsPanel(t, state)}</div>`;
}

export const kept = (content, notes) => settingsFrame3(content, { active: "Integrations", notes });

// ---------- label drawn at true proportions (62 mm roll), as in P4-6 ----------
const U = 4;
export const KLABEL = {
  thing: { qr: "kept:9WM2LC", l1: "Cordless drill", l2: "Northwind PX-18", l3: "Workshop › Shelf B", h: 17 },
  container: { qr: "kept:7KQ4MZ", l1: "Camping gear box", l2: "Stackbox 22 l", l3: "Kept 7KQ-4MZ", h: 17 },
  place: { qr: "kept:3PD8RX", l1: "Shelf B", l2: "Workshop", l3: "Kept 3PD-8RX", h: 17 },
};
export function trueLabel(k) {
  const d = KLABEL[k];
  return `<div class="col g4" style="width:${62 * U + 2}px;max-width:100%"><div class="dim"><span>62 mm</span><i></i></div><div class="row g8"><div class="truelabel" style="--u:${U}px;width:${62 * U}px;max-width:100%;height:${d.h * U}px;gap:${U * 1.5}px;padding:0 ${U * 1.5}px">${qr(d.qr, 13 * U)}<div class="col" style="gap:0;min-width:0"><b style="font-size:${U * 4.2}px;line-height:1.05;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${d.l1}</b><span style="font-size:${U * 2.9}px;line-height:1.15;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${d.l2}</span><span style="font-size:${U * 2.1}px;line-height:1.2;color:#4A463F;white-space:nowrap">${d.l3}</span></div></div><div class="dimv" style="height:${d.h * U}px"><span>${d.h} mm</span><i></i></div></div></div>`;
}

export const P5CSS =
  P4CSS +
  `
.p5tab{max-width:60rem}
.sw2.dis{opacity:.5}
.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.stat{display:flex;flex-direction:column;gap:2px;padding:12px 14px;border-radius:var(--r-2);background:var(--sunken);min-width:0}
.stat b{font-size:18px;font-weight:700}
@media(max-width:639px){.stats{grid-template-columns:minmax(0,1fr)}}
.urlrow{align-items:stretch}
.urlin{flex:1 1 20rem;min-width:0;height:auto;justify-content:flex-start;background:var(--sunken)}
.urlin .mono{font-size:13px;overflow-wrap:anywhere}
.fp{font-size:13px;padding:1px 6px;border-radius:var(--r-1);background:var(--sunken);border:1px solid var(--line)}
.prevbox{padding:12px 14px;border-radius:var(--r-2);border:1px solid var(--warn);background:var(--accent-soft)}
.cdbar{height:10px;border-radius:5px;background:var(--surface);border:1px solid var(--line-strong);overflow:hidden}
.cdbar i{display:block;height:100%;background:var(--warn)}
.setup{padding:12px 14px;border-radius:var(--r-2);background:var(--sunken)}
.setupdl{grid-template-columns:9rem minmax(0,1fr);font-size:14px}
.setupdl dt,.setupdl dd{border-bottom-color:var(--line)}
@media(max-width:639px){.setupdl{grid-template-columns:minmax(0,1fr)}.setupdl dt{padding-bottom:0;border-bottom:0}.setupdl dd{padding-top:2px}}
.rs{display:grid;grid-template-columns:28px minmax(0,1fr);gap:8px;padding:10px 12px;border:1px solid var(--line);border-radius:var(--r-2);background:var(--surface);font-size:13px}
.rs .tn{font-weight:700;color:var(--ink-3);display:flex;align-items:flex-start;padding-top:2px}
.rs em{font-style:normal;font-weight:700;color:var(--link)}
.rs.ex{background:var(--sunken);border-style:dashed}
.lcall{display:grid;grid-template-columns:8.5rem auto minmax(0,1fr);gap:12px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:var(--r-2);font-size:13px}
.lcall.badrow{background:var(--bad-soft)}
@media(max-width:639px){.lcall{grid-template-columns:minmax(0,1fr) auto}.lcall .small{grid-column:1/-1}}
.input.locked .lockline{display:inline-flex;color:var(--ink-2)}
`;
