// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5b-2 — Settings › Integrations › Kept › Label format: style and direction per kind, Classic with its two selects, the preview for the active printer.

import { P5CSS, badge, btn, field, icon, input, note, select, seg, settingsFrame3, stepper, views } from "../p5alib.mjs";
import { CLASSIC_TYPES, MED, P5B2CSS, STYLES, classicFields, dirSeg, drawn, fallbackText, presetLabel, resolve, styleGrid, styleName, typeLabel } from "../p5b2lib.mjs";

const TXT = {
  en: {
    settings: "Settings", integrations: "Integrations", kept: "Kept", tabConn: "Connection", tabFmt: "Label format", tabHook: "Label webhook", connected: "Connected", openPage: "Open Kept page",
    h: "Label format", lead: "Choose how a Kept label looks, for each kind. The label follows the roll, tape or sheet cell it is printed on: you choose the style and the direction, and Labelyard picks the size.",
    kinds: ["Thing", "Container", "Place"], kindsNow: "Saved", style: "Style", direction: "Direction",
    directionHint: "Across puts the QR code above the content, along puts it to the left. Automatic lets the medium decide.",
    classicH: "Classic settings", classicHint: "Classic keeps the choices of version 1.9.0-rc.2. It is not available on QL 29 rolls and on P-touch tape of 9 mm and narrower; there it is drawn as Kept style.",
    previewH: "Preview", previewFor: "Preview for", drawnAs: "Drawn as", scale: "Shown 5 px to the millimetre. The QR codes are drawn, not scannable.", scaleReal: "Classic is the hub's own render (the real label as it prints), shown 5 px to the millimetre. The other styles are drawings.",
    copies: "Copies", copiesHint: "How many labels a print from Labelyard makes. A label sent from Kept brings its own number.", save: "Save", cancel: "Cancel",
    migrated: "Your label setting was carried over as Classic.", migratedText: "Nothing prints differently until you choose another style. The content type and the layout preset below are the ones you had.",
    shortQr: "The QR code holds the short code, not the web address.", shortQrText: "On 9 mm and 6 mm tape the full address does not fit. A phone camera shows the code as text; open the item by typing the code in Kept or Labelyard.",
    dirNoteH: "Direction changed", fallbackH: "Style changed",
  },
  de: {
    settings: "Einstellungen", integrations: "Integrationen", kept: "Kept", tabConn: "Verbindung", tabFmt: "Label-Format", tabHook: "Label-Webhook", connected: "Verbunden", openPage: "Kept-Seite öffnen",
    h: "Label-Format", lead: "Lege fest, wie ein Kept-Label je Art aussieht. Das Label richtet sich nach der Rolle, dem Band oder der Bogenzelle, auf die gedruckt wird: Du wählst Stil und Richtung, die Größe wählt Labelyard.",
    kinds: ["Ding", "Behälter", "Ort"], kindsNow: "Gespeichert", style: "Stil", direction: "Richtung",
    directionHint: "Quer setzt den QR-Code über den Inhalt, längs links daneben. Automatisch überlässt es dem Medium.",
    classicH: "Einstellungen für Klassisch", classicHint: "Klassisch behält die Auswahl der Version 1.9.0-rc.2. Es ist auf QL-29-Rollen und auf P-touch-Band ab 9 mm abwärts nicht verfügbar; dort wird es als Kept-Stil gezeichnet.",
    previewH: "Vorschau", previewFor: "Vorschau für", drawnAs: "Gezeichnet als", scale: "5 px je Millimeter. Die QR-Codes sind gezeichnet und nicht lesbar.", scaleReal: "Klassisch ist die echte Ausgabe des Hubs (das Label, wie es druckt), 5 px je Millimeter. Die anderen Stile sind Zeichnungen.",
    copies: "Kopien", copiesHint: "Wie viele Labels ein Druck aus Labelyard macht. Ein Label aus Kept bringt seine eigene Zahl mit.", save: "Speichern", cancel: "Abbrechen",
    migrated: "Deine Label-Einstellung wurde als Klassisch übernommen.", migratedText: "Es druckt nichts anders, bis du einen anderen Stil wählst. Inhaltstyp und Layout-Voreinstellung unten sind die, die du hattest.",
    shortQr: "Der QR-Code enthält den Kurzcode, nicht die Webadresse.", shortQrText: "Auf 9-mm- und 6-mm-Band passt die volle Adresse nicht. Eine Handykamera zeigt den Code als Text; öffne den Eintrag, indem du den Code in Kept oder Labelyard eingibst.",
    dirNoteH: "Richtung geändert", fallbackH: "Stil geändert",
  },
};
const KIND_IDS = ["thing", "container", "place"];

function page({ kind = "thing", style = "classic", dir = "auto", med = "ql62", type = "qr_three_lines", preset = "compact", lang = "en", banner = false, open = "", copiesFocus = false, summary = [] }) {
  const t = TXT[lang], de = lang === "de", k = KIND_IDS[kind === "thing" ? 0 : kind === "container" ? 1 : 2];
  const r = resolve(style, dir, med, { type, preset });
  const fb = fallbackText(r, style);
  const tabs = `<nav class="tabs" aria-label="Kept sections"><a class="t" href="#">${t.tabConn}</a><a class="t on" href="#" aria-current="page">${t.tabFmt}</a><a class="t" href="#">${t.tabHook}</a></nav>`;
  const crumbs = `<nav class="crumbs" aria-label="Breadcrumb"><a href="#">${t.settings}</a><span class="sep" aria-hidden="true">›</span><a href="#">${t.integrations}</a><span class="sep" aria-hidden="true">›</span><a href="#">${t.kept}</a><span class="sep" aria-hidden="true">›</span><span aria-current="page">${t.tabFmt}</span></nav>`;
  const head = `<header class="row between wrap-row g16"><div class="row g12 wrap-row"><h2 class="title">${t.kept}</h2>${badge(t.connected, "ok", "check")}</div>${btn(t.openPage, "", "link")}</header>`;
  const kinds = seg(t.kinds, t.kinds[KIND_IDS.indexOf(k)]);
  const now = summary.length ? `<p class="small muted">${t.kindsNow}: ${summary.join(" · ")}</p>` : "";
  const classic = style === "classic" ? `<section class="classicbox col g12" aria-labelledby="cl-h"><h3 class="section" id="cl-h">${t.classicH}</h3>${classicFields({ type, preset, open, lang, fieldFn: field, selectFn: select })}<p class="small muted">${t.classicHint}</p></section>` : "";
  const notes = [];
  if (fb) notes.push(note("warn", t.fallbackH, fb, "warn"));
  if (r.dirNote) notes.push(note("warn", t.dirNoteH, r.dirNote, "warn"));
  if (med === "pt9" && r.id === "kept_tape9_short") notes.push(note("info", t.shortQr, t.shortQrText, "info"));
  const preview = `<section class="col g12" aria-labelledby="pv-h"><h3 class="section" id="pv-h">${t.previewH}</h3>${field(t.previewFor, select(MED[med].printer))}<div class="paper2">${drawn(r, k, { big: true })}</div><p class="resolved"><span class="muted">${t.drawnAs}</span> <b>${r.title}</b> <span class="muted">· ${r.size}</span></p>${notes.join("")}<p class="small muted">${style === "classic" ? t.scaleReal : t.scale}</p></section>`;
  const copies = field(t.copies, copiesFocus ? input("1", { unit: "×", focus: true, caret: true, kb: true }) : stepper("1", "×"), t.copiesHint);
  return `<div class="col g16 p5tab">${crumbs}${head}${tabs}
  <div class="panel col g24 fmt"><header class="col g4"><h3 class="section" style="font-size:20px">${t.h}</h3><p class="muted">${t.lead}</p></header>
   ${banner ? note("info", t.migrated, t.migratedText, "info") : ""}
   <div class="col g8"><div class="lbl">${de ? "Art des Eintrags" : "Kind of item"}</div>${kinds}${now}</div>
   <section class="col g12" aria-labelledby="st-h"><h3 class="section" id="st-h">${t.style}</h3>${styleGrid({ on: style, med, kind: k, type, preset, lang, classicBadge: banner ? badge(de ? "Bisherig" : "Current", "info") : "" })}</section>
   ${classic}
   <section class="col g12" aria-labelledby="dr-h"><div class="col g4"><h3 class="section" id="dr-h">${t.direction}</h3><p class="small muted">${t.directionHint}</p></div>${dirSeg({ med, style, dir, lang })}</section>
   ${preview}
   ${copies}</div>
  <div class="savebar"><a class="btn primary" href="#">${t.save}</a><a class="btn" href="#">${t.cancel}</a></div></div>`;
}

const SUM = ["Thing: Classic", "Container: Classic", "Place: Classic"];
const NOTES = {
  migrated: [
    "The page every install shows first after the update: the stored rc.2 setting (content type “QR code with three lines”, preset “compact”) is migrated to the new Classic style, so nothing prints differently until the maintainer chooses another style. Direction Automatic is the rc.2 default across.",
    "Six styles, always in this order: Kept style, Name first, Headline, Kind bar, Tower, Classic. Each card shows the label as it comes out on the active printer's medium (here the 62 mm roll). On a 62 mm roll Name first and Headline draw the same label (spec 5.3: they stand in for each other); the Headline card says so.",
    "Choosing Classic reveals its two selects with the rc.2 choices: content type (four) and layout preset (three), with human labels. The tab sits between Connection and Label webhook; the kind selector switches the whole page between Thing, Container and Place.",
  ],
  kept: ["A container with the Kept style and Automatic direction: the preview is the compact Kept label (QR left, code bold, name, path), the label the 62 mm roll draws when no direction is chosen. Classic's selects are gone."],
  tower: ["The Tower is stacked by nature: the direction control shows Across fixed, Automatic and Along disabled with the reason underneath (spec 5.5). The preview is the 62 × 64 mm portrait label."],
  tape: ["The active printer holds 9 mm tape. Classic cannot be drawn there, so the preview is the Kept style with a short-code QR (spec 8) and the page says so, with the reason for the QR change. Across is disabled because the tape is too narrow. Choosing Classic is allowed; the note only tells what will print."],
  types: ["The Content type list open on a phone with the on-screen keyboard height (390 × 500): the select, its four options and the Save bar stay in view."],
  copies: ["The copies field focused on a phone: with the on-screen keyboard open the field and the Save bar stay visible."],
  classic2: ["Classic with another content type and preset (“QR code with two lines”, “Small QR code”) for a container: the preview is the hub's real render of that combination, not a drawing."],
  german: ["German strings to check text length: “Label-Format”, “Klassisch”, “Layout-Voreinstellung”. Item names in the preview are data and stay as they are."],
};

export default {
  file: "p5b-02-kept-settings-style",
  title: "P5b-2 Kept label format in Settings",
  views: ["migrated", "kept", "tower", "tape", "types", "copies", "german", "classic2"],
  viewSpecs: [{ id: "migrated" }, { id: "kept" }, { id: "tower" }, { id: "tape" }, { id: "types", kb: true }, { id: "copies", kb: true }, { id: "german" }, { id: "classic2" }],
  css: P5CSS + P5B2CSS + `.fmt{max-width:60rem}.p5tab{max-width:60rem}.savebar{max-width:60rem;margin:0}@media(max-width:1023px){.savebar{margin:0 -16px}}.fmt .seg .opt{min-width:5.5rem}`,
  body: () =>
    settingsFrame3(
      views({
        migrated: page({ kind: "thing", style: "classic", banner: true, summary: SUM }),
        kept: page({ kind: "container", style: "kept", summary: ["Thing: Classic", "Container: Kept style", "Place: Classic"] }),
        tower: page({ kind: "container", style: "tower", summary: ["Thing: Classic", "Container: Tower", "Place: Classic"] }),
        tape: page({ kind: "thing", style: "classic", med: "pt9", summary: SUM }),
        types: page({ kind: "thing", style: "classic", banner: false, open: "type", summary: SUM }),
        copies: page({ kind: "thing", style: "kept", copiesFocus: true, summary: ["Thing: Kept style", "Container: Classic", "Place: Classic"] }),
        classic2: page({ kind: "container", style: "classic", type: "qr_two_lines", preset: "small_qr", summary: ["Thing: Classic", "Container: Classic", "Place: Classic"] }),
        german: page({ kind: "thing", style: "classic", banner: true, lang: "de", summary: ["Ding: Klassisch", "Behälter: Klassisch", "Ort: Klassisch"] }),
      }, NOTES),
      { active: "Integrations" },
    ),
};
