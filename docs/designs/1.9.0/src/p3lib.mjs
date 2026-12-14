// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pieces shared by the P3 mockups (print inbox and rule set). "Now" in every P3 page is Sun 13 Dec 2026, 11:30.
import { badge, btn, field, icon, input, note, select, seg, shell, stepper } from "./lib.mjs";
import { settingsFrame as p2Frame } from "./parts.mjs";

// ---------- extra icons (same 24 px grid and stroke as lib.mjs) ----------
const X = {
  grip: '<circle cx="9" cy="6" r="1.2"/><circle cx="15" cy="6" r="1.2"/><circle cx="9" cy="12" r="1.2"/><circle cx="15" cy="12" r="1.2"/><circle cx="9" cy="18" r="1.2"/><circle cx="15" cy="18" r="1.2"/>',
  up: '<path d="m6 14 6-6 6 6"/>',
  down: '<path d="m6 10 6 6 6-6"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.5-4M4 5v3.5h3.5M4 13a8 8 0 0 0 14.5 4M20 19v-3.5h-3.5"/>',
  image: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m4 17 5-4.5 3.5 3 3-2.5 4.5 4"/>',
  minus: '<path d="M6 12h12"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  copy: '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6A1.5 1.5 0 0 0 14 4.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/>',
  play: '<path d="M8 5.5v13l10.5-6.5L8 5.5Z"/>',
  ban: '<circle cx="12" cy="12" r="8.5"/><path d="m6 6 12 12"/>',
  inbox: '<path d="M3.5 13.5 6 5h12l2.5 8.5V18a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18v-4.5Z"/><path d="M3.5 13.5h5l1 2.5h5l1-2.5h5"/>',
  printer: '<path d="M7 9V4h10v5"/><rect x="3.5" y="9" width="17" height="8" rx="2"/><rect x="7" y="14" width="10" height="6" rx="1"/>',
};
export const ic = (n, s = 18, cls = "") =>
  `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false" class="${cls}">${X[n]}</svg>`;

// ---------- a rendered label: a small QR drawn from a seed, plus up to three lines of text. Always on white, as printed. ----------
const hash = (s) => { let h = 2166136261; for (const c of s) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; };
export function qr(seed, px = 52) {
  const n = 11, cell = px / n; let h = hash(seed); let out = "";
  const bit = () => { h = Math.imul(h ^ (h >>> 15), 2246822519) >>> 0; h ^= h >>> 13; return h & 1; };
  const inFinder = (x, y) => (x < 3 && y < 3) || (x > 7 && y < 3) || (x < 3 && y > 7);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (!inFinder(x, y) && bit()) out += `<rect x="${(x * cell).toFixed(2)}" y="${(y * cell).toFixed(2)}" width="${cell.toFixed(2)}" height="${cell.toFixed(2)}"/>`;
  for (const [fx, fy] of [[0, 0], [8, 0], [0, 8]]) out += `<rect x="${fx * cell}" y="${fy * cell}" width="${3 * cell}" height="${3 * cell}"/><rect x="${(fx + 0.55) * cell}" y="${(fy + 0.55) * cell}" width="${1.9 * cell}" height="${1.9 * cell}" fill="#fff"/><rect x="${(fx + 1) * cell}" y="${(fy + 1) * cell}" width="${cell}" height="${cell}"/>`;
  return `<svg viewBox="0 0 ${px} ${px}" width="${px}" height="${px}" fill="#1B1B1B" aria-hidden="true" class="q">${out}</svg>`;
}
export const labelThumb = ({ title, l2 = "", l3 = "", seed = title, w = 190, h = 70, hl = "" }) =>
  `<div class="lab ${hl}" style="width:${w}px;height:${h}px" role="img" aria-label="Label: ${title}">${qr(seed, h - 16)}<div class="tx"><b>${title}</b>${l2 ? `<span>${l2}</span>` : ""}${l3 ? `<span>${l3}</span>` : ""}</div></div>`;
export const imageThumb = (w = 190, h = 70, small = false) => `<div class="lab img" style="width:${w}px;height:${h}px" role="img" aria-label="Image 696 by 306 pixels">${ic("image", small ? 22 : 28)}${small ? "" : "<span>696 × 306 px</span>"}</div>`;

// ---------- the inbox: 12 lines, all copies 1, so "Print 7 of 12 labels" reads literally ----------
export const LINES = [
  { id: 1, name: "Oat milk, barista edition", app: "Grocy", ref: "grcy:p:12", origin: "Grocy", age: ["Just now", "Gerade eben"], exp: 30, l2: "Product" },
  { id: 2, name: "Wheat flour 1 kg", app: "Grocy", ref: "grcy:s:5f1c", origin: "Grocy", age: ["12 min ago", "vor 12 Min."], exp: 30, l2: "Stock entry", l3: "Best before 14.02.2027" },
  { id: 3, name: "PETG Teal 1.75 mm", app: "Spoolman", ref: "#41", age: ["2 h ago", "vor 2 Std."], exp: 30, l2: "Spool #41" },
  { id: 4, name: "Spool #38 · PLA Grey", app: "Spoolman", ref: "#38", age: ["Yesterday 16:40", "Gestern 16:40"], exp: 29, incomplete: true, l2: "Spool #38" },
  { id: 5, name: "Router, rack 2", app: "Snipe-IT", ref: "AT-0042", age: ["15 Nov, 10:20", "15.11. 10:20"], exp: 2, l2: "Asset AT-0042" },
  { id: 6, name: "Dish tabs, 60 pcs", app: "Grocy", ref: "grcy:s:77a0", origin: "Grocy", age: ["16 Nov, 08:14", "16.11. 08:14"], exp: 3, l2: "Stock entry", l3: "Best before 01.09.2027" },
  { id: 7, name: "Rolled oats, organic, large flakes, 500 g resealable pouch (store cool and dry)", app: "Grocy", ref: "grcy:p:48", origin: "Grocy", age: ["11 Dec, 09:12", "11.12. 09:12"], exp: 28, l2: "Product" },
  { id: 8, name: "Laptop, 14 in", app: "Snipe-IT", ref: "AT-0107", age: ["Yesterday 09:03", "Gestern 09:03"], exp: 29, l2: "Asset AT-0107" },
  { id: 9, name: "PETG Orange 1.75 mm", app: "Spoolman", ref: "#44", age: ["9 Dec, 14:20", "9.12. 14:20"], exp: 26, l2: "Spool #44" },
  { id: 10, name: "AA batteries", app: "Grocy", ref: "grcy:b:3", origin: "Grocy", age: ["10 Dec, 07:48", "10.12. 07:48"], exp: 27, l2: "Battery" },
  { id: 11, name: "Clean the coffee machine", app: "Grocy", ref: "grcy:c:9", origin: "Grocy", age: ["Yesterday 19:12", "Gestern 19:12"], exp: 29, l2: "Chore" },
  { id: 12, name: "Shelf plan banner", app: "Image", ref: "696 × 306 px", origin: "label-bot", image: true, age: ["Yesterday 08:30", "Gestern 08:30"], exp: 29 },
];
export const SEL7 = [1, 2, 3, 5, 6, 8, 9];

const TX = {
  en: {
    cart: "Cart", lead: "The print inbox. Every device sees the same list, and other apps can add to it.", all: "Select all", sel: (n) => `${n} selected`, none: "No selection", clear: "Clear selection",
    refresh: "Refresh data", sum: (l, n) => `${l} lines · ${n} labels`, print: (n, t) => `Print ${n} of ${t} labels`, printAll: (t) => `Print ${t} labels`, empty: "Empty the cart", printer: "Printer",
    from: (a) => `from ${a}`, incomplete: "Incomplete", copies: "Copies", remove: "Remove", expires: (d) => (d === 1 ? "Expires in 1 day" : `Expires in ${d} days`), expiresShort: (d) => `expires in ${d} days`,
    imageNote: "Printing images arrives with the compatible endpoint.", ro: "You can add items and choose what to print. Printing needs a print key.", added: "Added",
    freshness: "Data: current from the source, stored data if the source does not answer.", ready: "Ready", tape: "Tape 24 mm", lines: "Lines in the cart", preview: "Preview", more: (n) => `${n} more selected`,
    imgBadge: "Image 696 × 306 px", imgFlag: "Cannot be selected yet", fromWho: "Added by", snapshot: "snapshot", hint: "Select what to print. The selection stays on this device.",
  },
  de: {
    cart: "Warenkorb", lead: "Der Druck-Eingang. Jedes Gerät sieht dieselbe Liste, und andere Apps können Einträge hinzufügen.", all: "Alle auswählen", sel: (n) => `${n} ausgewählt`, none: "Keine Auswahl", clear: "Auswahl aufheben",
    refresh: "Daten aktualisieren", sum: (l, n) => `${l} Zeilen · ${n} Etiketten`, print: (n, t) => `${n} von ${t} Etiketten drucken`, printAll: (t) => `${t} Etiketten drucken`, empty: "Warenkorb leeren", printer: "Drucker",
    from: (a) => `von ${a}`, incomplete: "Unvollständig", copies: "Kopien", remove: "Entfernen", expires: (d) => (d === 1 ? "Läuft in 1 Tag ab" : `Läuft in ${d} Tagen ab`), expiresShort: (d) => `läuft in ${d} Tagen ab`,
    imageNote: "Bilder drucken kommt mit dem kompatiblen Endpunkt.", ro: "Du kannst Einträge hinzufügen und auswählen. Zum Drucken wird ein Druck-Schlüssel benötigt.", added: "Hinzugefügt",
    freshness: "Daten: aktuell aus der Quelle, gespeicherte Daten, wenn die Quelle nicht antwortet.", ready: "Bereit", tape: "Band 24 mm", lines: "Zeilen im Warenkorb", preview: "Vorschau", more: (n) => `${n} weitere ausgewählt`,
    imgBadge: "Bild 696 × 306 px", imgFlag: "Noch nicht auswählbar", fromWho: "Hinzugefügt von", snapshot: "Stand", hint: "Wähle aus, was gedruckt wird. Die Auswahl bleibt auf diesem Gerät.",
  },
};
export const tx = (lang = "en") => TX[lang];

// ---------- selection pieces ----------
const miniBox = (state) => `<span class="box${state !== "off" ? " on" : ""}">${state === "on" ? icon("check", 14) : state === "mixed" ? `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M6 12h12"/></svg>` : ""}</span>`;
export const triBox = (state, label) => `<span class="cb" role="checkbox" aria-checked="${state === "on" ? "true" : state === "mixed" ? "mixed" : "false"}" aria-label="${label}">${miniBox(state)}</span>`;
export const rowBox = (on, disabled = false) => `<span class="cb${disabled ? " dis" : ""}" role="checkbox" aria-checked="${on}"${disabled ? ' aria-disabled="true"' : ""}>${miniBox(on ? "on" : "off")}</span>`;

/** One line of the cart. `flag`: "changed" | "unreachable" | "deleted" | "fallback" | "nosource" (badges after a refresh or a failed lookup). */
export function lineRow(l, { sel = false, ro = false, lang = "en", copies = 1, flag = "", warnExp = true, extra = "", editCopies = false } = {}) {
  const T = TX[lang], i = lang === "de" ? 1 : 0;
  const badges = [];
  if (l.origin) badges.push(badge(T.from(l.origin), "info"));
  if (l.incomplete) badges.push(badge(T.incomplete, "warn", "warn"));
  if (l.image) badges.push(badge(T.imgBadge, "plain", "image"));
  if (flag === "changed") badges.push(badge(lang === "de" ? "Geändert" : "Changed", "info", "pencil"));
  if (flag === "unreachable") badges.push(badge(lang === "de" ? "Quelle nicht erreichbar" : "Source unreachable", "warn", "warn"));
  if (flag === "deleted") badges.push(badge(lang === "de" ? "An der Quelle gelöscht" : "Deleted at source", "bad", "x"));
  if (flag === "claim") badges.push(badge(lang === "de" ? "Druckt auf einem anderen Gerät" : "Printing on another device", "warn", "printers"));
  if (flag === "fallback") badges.push(badge(lang === "de" ? "Gespeicherter Stand" : "From stored data", "plain", "history"));
  if (l.exp <= 3 && warnExp) badges.push(badge(T.expires(l.exp), "warn", "clock"));
  const meta = `<span class="small muted wrap">${l.image ? "" : `<span class="mono">${l.ref}</span> · `}${l.app} · ${l.age[i]}${l.exp > 3 ? ` · ${T.expiresShort(l.exp)}` : ""}</span>`;
  const disabled = !!l.image;
  const cop = ro ? `<span class="small muted copies-ro">${T.copies}: <b class="tnum" style="color:var(--ink)">${copies}</b></span>` : stepper(copies, "", { focus: false }).replace('<span class="val">', `<span class="val" aria-label="${T.copies}">`);
  const copEdit = `<span class="row g8"><span class="input is-focus" data-kbfocus style="width:84px;min-height:44px"><span class="tnum">${copies}<i class="caret"></i></span></span></span>`;
  const rm = ro ? "" : `<a class="btn sm" href="#" aria-label="${T.remove} ${l.name}">${icon("trash", 16)}<span class="rm-t">${T.remove}</span></a>`;
  const thumb = l.image ? `<span class="thumb">${imageThumb(72, 48, true)}</span>` : "";
  return `<li class="lrow${sel ? " sel" : ""}${disabled ? " disabled" : ""}${flag ? ` f-${flag}` : ""}">
    <span class="c-cb">${rowBox(sel, disabled)}</span>
    <span class="c-info">${thumb}<span class="col" style="gap:2px;min-width:0"><a href="#" class="nm">${l.name}</a>${meta}${badges.length ? `<span class="row g8 wrap-row" style="gap:6px;margin-top:2px">${badges.join("")}</span>` : ""}${disabled ? `<span class="small muted">${T.imageNote}</span>` : ""}${extra}</span></span>
    <span class="c-cop">${disabled ? "" : editCopies ? copEdit : cop}</span><span class="c-rm">${disabled ? "" : rm}</span></li>`;
}

// ---------- the cart page ----------
function withBadges(html, { cart = "", bell = "" } = {}) {
  let out = html;
  if (cart) out = out.replace(/(aria-label="Cart">[\s\S]*?<\/svg>)/, `$1<span class="cbadge">${cart}</span>`);
  if (bell) out = out.replace(/(aria-label="Notifications">[\s\S]*?<\/svg>)/, `$1<span class="cbadge">${bell}</span>`);
  return out;
}
/** The app around a page. The Cart is the top-bar icon, so no sidebar item is lit. */
export function app({ content, notes = [], cart = "12", bell = "", active = "", tab = "" }) {
  return withBadges(shell({ active, tab, content, notes }), { cart, bell });
}

export function selectionBar({ lang = "en", sel, total, ro = false, refresh = true, busy = false, extra = "" }) {
  const T = TX[lang];
  const state = sel === 0 ? "off" : sel === total ? "on" : "mixed";
  return `<div class="selbar"><span class="row g8">${triBox(state, T.all)}<span class="bold">${sel === 0 ? T.all : T.sel(sel)}</span></span>
    ${sel > 0 ? `<a class="btn sm link-btn" href="#">${T.clear}</a>` : ""}
    <span class="grow"></span>${ro || !refresh ? "" : `<a class="btn sm${busy ? " disabled" : ""}" href="#">${ic("refresh", 16)}${busy ? (lang === "de" ? "Aktualisiere …" : "Refreshing …") : T.refresh}</a>`}${extra}</div>`;
}

/** The sticky bar on a phone / tablet. On a wide screen the same count and button sit in the Print panel. */
export function printBar({ lang = "en", sel, labels, total, ro = false, label = "", disabled = false }) {
  const T = TX[lang];
  const text = label || (sel === 0 ? T.none : labels === total ? T.printAll(total) : T.print(labels, total));
  return `<div class="printbar bar-only" role="region" aria-label="Print"><span class="small bold bar-count">${sel === 0 ? T.none : T.sel(sel)}</span>${sel > 0 ? `<a class="btn sm link-btn" href="#">${T.clear}</a>` : ""}<span class="grow"></span>${ro ? `<span class="small muted">${lang === "de" ? "Druck-Schlüssel nötig" : "Needs a print key"}</span>` : `<a class="btn primary${disabled || sel === 0 ? " disabled" : ""}" href="#">${text}</a>`}</div>`;
}

/** Print panel (right column on a wide screen). */
export function printPanel({ lang = "en", labels, total, ro = false, printer = "Tape printer 1 (P-touch)", previews = "", disabled = false, note = "", status = "ready" }) {
  const T = TX[lang];
  const btnText = labels === 0 ? T.print(0, total) : labels === total ? T.printAll(total) : T.print(labels, total);
  return `<section class="panel col g16 pp" aria-labelledby="pp-h"><h2 class="section" id="pp-h">${lang === "de" ? "Drucken" : "Print"}</h2>
    ${field(T.printer, select(printer), status === "ready" ? `${T.ready} · ${T.tape}` : "")}
    ${previews ? `<div class="col g8 prev"><h3 class="bold" style="font-size:15px">${T.preview}</h3>${previews}</div>` : ""}
    <p class="small muted fresh">${T.freshness}</p>${note}
    <div class="row g8 wrap-row panel-only">${ro ? "" : `<a class="btn primary${disabled || labels === 0 ? " disabled" : ""}" href="#">${btnText}</a>`}${ro ? "" : `<a class="btn" href="#">${T.empty}</a>`}</div>
    ${ro ? `<p class="small muted">${T.ro}</p>` : ""}</section>`;
}

export function previewStrip(lines, lang = "en") {
  const shown = lines.slice(0, 2);
  return `<div class="col g8">${shown.map((l) => labelThumb({ title: l.name.length > 34 ? l.name.slice(0, 32) + "…" : l.name, l2: l.l2, l3: l.l3, seed: l.ref, w: 220, h: 64 })).join("")}${lines.length > 2 ? `<p class="small muted">${TX[lang].more(lines.length - 2)}</p>` : ""}</div>`;
}

/** The whole cart page for the tape printer. */
export function cartContent({ lang = "en", sel = SEL7, ro = false, flags = {}, lines = LINES, copies = {}, before = "", after = "", busy = false, printerNote = "", printerStatus = "ready", panelDisabled = false, selbarExtra = "", rows = null, editId = 0, panel = null, barLabel = "", barLabels = null, sumLines = null, sumLabels = null, bare = false } = {}) {
  const T = TX[lang];
  const selectable = lines.filter((l) => !l.image);
  const labelsSel = sel.reduce((a, id) => a + (copies[id] ?? 1), 0);
  const totalLabels = sumLabels ?? lines.reduce((a, l) => a + (copies[l.id] ?? 1), 0);
  const list = rows ?? lines.map((l) => lineRow(l, { sel: sel.includes(l.id), ro, lang, copies: copies[l.id] ?? 1, flag: flags[l.id] ?? "", editCopies: l.id === editId })).join("");
  const selLines = lines.filter((l) => sel.includes(l.id));
  return `<div class="col g24"><header class="col g4"><h1 class="title">${T.cart}</h1><p class="muted">${T.lead}</p></header>${before}
    <div class="cartgrid"><section class="col g12 cartlist" aria-label="${T.lines}">
      ${selectionBar({ lang, sel: sel.length, total: selectable.length, ro, busy, extra: selbarExtra })}
      <p class="small muted">${T.sum(sumLines ?? lines.length, totalLabels)} · ${T.hint}</p>
      <ul class="lines" aria-label="${T.lines}">${list}</ul></section>
      ${panel ?? printPanel({ lang, labels: labelsSel, total: totalLabels, ro, previews: previewStrip(selLines, lang), note: printerNote, status: printerStatus, disabled: panelDisabled })}</div>${after}
    ${printBar({ lang, sel: sel.length, labels: barLabels ?? labelsSel, total: totalLabels, ro, disabled: panelDisabled, label: barLabel })}</div>`;
}

// ---------- the sheet scenario (preview from the selection) ----------
export const SHEET = "L4736-0012";
const COLS = 4, ROWS = 8;
const USED = [...Array(19).keys()].map((i) => i + 1).concat([22]);
const RESERVED = [20, 21, 24];
export const CELLS = [
  { n: 23, id: 1, t: "Oat milk, barista edition", app: "Grocy" },
  { n: 25, id: 2, t: "Wheat flour 1 kg", app: "Grocy" },
  { n: 26, id: 3, t: "PETG Teal 1.75 mm", app: "Spoolman" },
  { n: 27, id: 5, t: "Router, rack 2", app: "Snipe-IT", snap: true },
  { n: 28, id: 6, t: "Dish tabs, 60 pcs", app: "Grocy" },
  { n: 29, id: 8, t: "Laptop, 14 in", app: "Snipe-IT", snap: true },
  { n: 30, id: 9, t: "PETG Orange 1.75 mm", app: "Spoolman", copy: "1/4" },
  { n: 31, id: 9, t: "PETG Orange 1.75 mm", app: "Spoolman", copy: "2/4" },
  { n: 32, id: 9, t: "PETG Orange 1.75 mm", app: "Spoolman", copy: "3/4" },
];
export function sheetPicture({ hl = 0, plain = false, w = "" } = {}) {
  const cells = [];
  for (let n = 1; n <= COLS * ROWS; n++) {
    const c = CELLS.find((x) => x.n === n);
    let cls = "free", body = "";
    if (USED.includes(n)) cls = "used"; else if (RESERVED.includes(n)) cls = "res"; else if (c && !plain) { cls = "new"; body = `<span class="ct">${c.t}${c.copy ? ` (${c.copy})` : ""}</span>`; }
    cells.push(`<div class="cell ${cls}${hl === n ? " hl" : ""}" data-cell="${n}"><i class="cn">${n}</i>${body}</div>`);
  }
  return `<figure class="sheetpic" style="${w}" role="img" aria-label="Sheet ${SHEET}: 20 cells used, 3 reserved, 9 new labels"><div class="sheetid"><b>${SHEET}</b><span>feed ▼</span></div><div class="grid">${cells.join("")}</div>
    <figcaption class="small muted"><span class="lg used"></span>Used <span class="lg res"></span>Reserved <span class="lg new"></span>New labels <span class="faint">· <b class="cnx">1</b> = cell number (not printed)</span></figcaption></figure>`;
}
export function cellList({ hl = 0 } = {}) {
  const rows = CELLS.map((c) => `<li class="cellrow${hl === c.n ? " hl" : ""}"><span class="cnum">Cell ${c.n}</span><span class="ar">${ic("arrow", 14)}</span><span class="grow wrap"><b>${c.app} · ${c.t}${c.copy ? ` <span class="muted">(${c.copy})</span>` : ""}</b>${c.snap ? ` ${badge("snapshot", "plain", "history")}` : ""}</span></li>`).join("");
  return `<ul class="celllist" aria-label="Cell to item">${rows}</ul><a class="btn sm only-narrow showall" href="#">Show all 9 cells ${icon("chevron", 16)}</a>`;
}
export const SHEET_SEL = [1, 2, 3, 5, 6, 8, 9, 10, 11];
export const SHEET_COPIES = { 9: 4 };

/** Preview block: picture, cell list, next sheet, not printable. */
export function sheetPreview({ hl = 0, label = "" } = {}) {
  return `<section class="col g16" aria-labelledby="sp-h"><div class="row between wrap-row g8"><h3 class="bold" id="sp-h">Preview</h3>${seg(["Fit", "Large"], "Fit")}</div>
    ${note("warn", "12 labels are selected. 9 fit on this sheet.", "2 wait for the next sheet and stay selected. 1 cannot print on this sheet type.", "warn")}
    ${note("info", "Snipe-IT did not answer.", "2 labels (Router, rack 2 and Laptop, 14 in) print from their stored data, marked “snapshot”. Settings › Print inbox decides this.", "info")}
    <div class="sheetsplit"><div>${sheetPicture({ hl })}</div><div class="col g16"><div class="col g8"><h4 class="bold">Cell → item</h4>${cellList({ hl })}</div>
      <div class="col g8" aria-labelledby="ns-h"><h4 class="bold" id="ns-h">Next sheet</h4><p class="small muted">These stay in the cart and stay selected. The next sheet you scan prints them.</p>
        <ul class="plainlist"><li class="nrow"><span class="grow"><b>Spoolman · PETG Orange 1.75 mm</b></span>${badge("1 of 4 copies", "info")}</li><li class="nrow"><span class="grow"><b>Grocy · Clean the coffee machine</b></span>${badge("1 label", "plain")}</li></ul></div>
      <div class="col g8" aria-labelledby="np-h"><h4 class="bold" id="np-h">Not printable here</h4>
        <ul class="plainlist"><li class="nrow"><span class="grow"><b>Grocy · AA batteries</b><br><span class="small muted">The layout “QR with one line” is not available on sheet type L4736.</span></span>${badge("1 label", "warn", "warn")}</li></ul></div></div></div></section>`;
}
export function sheetSection({ hl = 0, scanned = false, preview = true } = {}) {
  return `<section aria-labelledby="ss-h" class="panel col g24"><h2 class="section" id="ss-h">Print onto a sheet</h2>
    ${scanned ? note("ok", `Sheet ${SHEET} was scanned.`, "The printer that printed on this sheet last is selected, and the selection is already placed. One more tap prints.", "check") : ""}
    <div class="grid2">${field("Sheet", input(SHEET, { mono: true }), "Scan a sheet's QR code or type its ID. 20 of 32 cells used.")}${field("Tray", select("Tray 1"))}</div>
    <div class="col g8"><span class="lbl">Cells</span>${seg(["Next free cells", "Choose cells"], "Next free cells")}</div>${preview ? sheetPreview({ hl }) : ""}
    <div class="row g8 wrap-row panel-only"><a class="btn primary" href="#">Print 9 of 12 labels onto ${SHEET}</a></div></section>`;
}
export function sheetCart({ hl = 0, scanned = false, lang = "en", before = "" } = {}) {
  const panel = printPanel({ labels: 12, total: 12, printer: "Office page printer", status: "ready", previews: "", lang }).replace("Tape 24 mm", "A4 sheets").replace(/<div class="row g8 wrap-row panel-only">[\s\S]*?<\/div>/, "");
  return cartContent({ sel: SHEET_SEL, copies: SHEET_COPIES, lang, panel, before, after: sheetSection({ hl, scanned }), barLabel: `Print 9 of 12 labels onto ${SHEET}`, barLabels: 9 });
}

// ---------- the Settings frame with the P3 sections ----------
const SECTIONS3 = ["General", "Printers", "Integrations", "Print rules", "Access and keys", "Jobs", "Webhook log", "System"];
export function settingsFrame3(content, { active = "Print rules", notes = [], bell = "" } = {}) {
  const nav = SECTIONS3.map((s) => `<li><a href="#"${s === active ? ' class="on" aria-current="page"' : ""}>${s}</a></li>`).join("");
  return app({ active: "Settings", cart: "12", bell, content: `<div class="col g24"><h1 class="title">Settings</h1><div class="slayout"><nav class="snav" aria-label="Settings sections"><ul>${nav}</ul></nav><div class="sbody">${content}</div></div></div>`, notes });
}
export { p2Frame };

export const crumbs3 = (...parts) =>
  `<nav class="crumbs" aria-label="Breadcrumb">${parts.map((p, i) => (i === parts.length - 1 ? `<span aria-current="page">${p}</span>` : `<a href="#">${p}</a><span class="sep" aria-hidden="true">›</span>`)).join("")}</nav>`;

export const sw = (on, label) => `<span class="sw2${on ? " on" : ""}" role="switch" aria-checked="${on}" aria-label="${label}"><i></i></span>`;

// ---------- the rule set (shared by the list, the editor, the tester and the Grocy tab) ----------
export const PRINTERS = { tape: "Tape printer 1 (P-touch)", page: "Office page printer" };
export const RULES = {
  grocy: [
    { id: 1, name: "", s: ["label type is", "stock entry"], out: "Print now on <b>Office page printer</b>, sheet type <b>L4736</b>, layout <b>3 lines</b>", badge: "Migrated from Grocy label settings", on: true },
    { id: 2, name: "", s: ["label type is one of", "chore, battery"], out: "Print in the <b>inbox</b>, layout <b>2 lines</b>", badge: "Migrated from Grocy label settings", on: true },
    { id: 3, name: "Skip test labels", s: ["name contains", "test", "and label type is", "product"], out: "<b>Do not print</b>", on: true, skip: true },
    { id: 4, name: "Everything else waits in the inbox", s: [], out: "Print in the <b>inbox</b>, layout <b>2 lines</b>", on: true },
    { id: 5, name: "", s: ["label type is", "recipe"], out: "Print now on <b>Tape printer 1 (P-touch)</b>, layout <b>QR only</b>", on: true, never: true },
  ],
};
export const sentence = (r, integration = "Grocy") => {
  const parts = r.s.length ? r.s.map((p, i) => (i % 2 === 0 ? p : `<em>${p}</em>`)).join(" ") : "any label";
  return `${integration} · ${parts} → ${r.out}`;
};

/** Content per view inside one shell: { viewId: html }, notes per view: { viewId: [..] }. */
export function views(map, notes = {}) {
  return Object.entries(map).map(([id, html]) => `<div data-only="${id}">${html}${notes[id] ? mockNotesBlock(notes[id]) : ""}</div>`).join("");
}
const mockNotesBlock = (items) => `<aside class="mock-notes" style="margin:24px 0 0"><h2>Mockup notes (not part of the app)</h2><ul>${items.map((n) => `<li>${n}</li>`).join("")}</ul></aside>`;

// ---------- the recorded webhook calls (shared by the call log and the Grocy tab) ----------
// [id, when, fullTime, route, key, http, outcome, final, ms, kind]
export const CALLS = [
  ["c1", "6 min ago", "Sun 13 Dec 2026, 11:24:08", "grocy/label", "Grocy label key", 202, "parked", "Waiting in the inbox", 38, "ok"],
  ["c2", "29 min ago", "Sun 13 Dec 2026, 11:01:17", "grocy/label", "Grocy label key", 202, "printed", "Printed on sheet L4736-0012, cell 25", 412, "ok"],
  ["c3", "Yesterday 19:12", "Sat 12 Dec 2026, 19:12:40", "grocy/label", "Grocy label key", 202, "parked", "Waiting in the inbox", 41, "ok"],
  ["c4", "Yesterday 19:03", "Sat 12 Dec 2026, 19:03:55", "grocy/label", "none", 401, "rejected", "Key not valid", 4, "bad"],
  ["c5", "11 Dec, 09:12", "Fri 11 Dec 2026, 09:12:03", "grocy/label", "Grocy label key", 202, "parked", "Waiting in the inbox", 36, "ok"],
  ["c6", "10 Dec, 07:48", "Thu 10 Dec 2026, 07:48:31", "inbox/items", "label-bot", 200, "parked", "Removed from the inbox", 120, "ok"],
  ["c7", "9 Dec, 18:20", "Wed 9 Dec 2026, 18:20:09", "grocy/label", "Grocy label key", 503, "rejected", "Not printed: Office page printer is switched off", 9, "warn"],
];
export const outcomeBadge = (o) => (o === "printed" ? badge("Printed", "ok", "check") : o === "parked" ? badge("Parked", "info", "tray") : badge("Rejected", "bad", "x"));
// the inbox icon lives in this file's icon set; badge() only knows lib.mjs icons, so use the plain pill for parked
// ---------- CSS shared by every P3 page (added to the page's own css) ----------
export const P3CSS = `
.icon-btn{position:relative}
.cbadge{position:absolute;top:3px;right:1px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:var(--accent);color:var(--accent-ink);font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center;font-variant-numeric:tabular-nums}
.cb .box.on{background:var(--link);border-color:var(--link);color:#fff}
.cb .box svg{width:14px;height:14px}
.cb.dis .box{opacity:.45;background:var(--sunken)}
.sw2{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;flex:none}
.sw2 i{position:relative;width:40px;height:24px;border-radius:12px;background:var(--line-strong)}
.sw2 i::after{content:"";position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;background:var(--surface)}
.sw2.on i{background:var(--link)}.sw2.on i::after{left:19px}
.lab{display:flex;gap:8px;align-items:center;padding:8px;background:#fff;color:#1B1B1B;border:1px solid var(--line-strong);border-radius:4px;overflow:hidden;flex:none;max-width:100%}
.lab .q{flex:none}.lab .tx{display:flex;flex-direction:column;min-width:0;gap:1px}
.lab b{font-size:13px;line-height:1.15;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.lab span{font-size:11px;line-height:1.15;color:#4A463F;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.lab.img{flex-direction:column;justify-content:center;background:var(--sunken);color:var(--ink-2);font-size:12px;gap:2px}
.lab.hl{outline:3px solid var(--link);outline-offset:1px}
.cartgrid{display:grid;gap:24px;grid-template-columns:minmax(0,1fr) minmax(0,26rem);align-items:start}
@media(max-width:1279px){.cartgrid{grid-template-columns:minmax(0,1fr)}.cartgrid .pp{order:-1}}
.selbar{position:sticky;top:64px;z-index:4;display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:2px 8px 2px 2px;border:1px solid var(--line);border-radius:var(--r-3);background:var(--surface);min-height:52px}
@media(max-width:1023px){.selbar{top:56px}}
.lines{display:flex;flex-direction:column;gap:8px}
.lrow{display:grid;grid-template-columns:44px minmax(0,1fr) auto auto;gap:4px 12px;align-items:center;padding:8px 12px 8px 4px;border:1px solid var(--line);border-radius:var(--r-3);background:var(--surface)}
.lrow.sel{background:color-mix(in srgb,var(--info-soft) 55%,var(--surface));border-color:color-mix(in srgb,var(--link) 45%,var(--line))}
.lrow.disabled{background:var(--sunken)}
.lrow .nm{font-weight:700;color:var(--link);text-decoration:underline;text-underline-offset:2px;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.lrow .c-info{display:flex;gap:10px;align-items:flex-start;min-width:0}
.lrow .thumb{flex:none;margin-top:2px}
.lrow .stepper .sb{width:36px;min-height:36px}.lrow .stepper .val{min-width:44px}
.lrow .stepper{align-self:center}
.lrow.f-changed{border-color:var(--link)}.lrow.f-unreachable,.lrow.f-claim{border-color:var(--warn)}.lrow.f-deleted{border-color:var(--bad)}
@media(max-width:639px){
  .lrow{grid-template-columns:44px minmax(0,1fr) auto;grid-template-areas:"cb info info" ". cop rm";padding:8px 12px 8px 4px;row-gap:6px}
  .lrow .c-cb{grid-area:cb;align-self:start}.lrow .c-info{grid-area:info}.lrow .c-cop{grid-area:cop}.lrow .c-rm{grid-area:rm;justify-self:end}
  .lrow.disabled{grid-template-areas:"cb info info"}
}
.printbar{position:sticky;bottom:0;z-index:5;align-items:center;gap:8px;padding:8px 12px calc(8px + env(safe-area-inset-bottom,0px));border-top:1px solid var(--line-strong);background:var(--surface);margin:0 -16px}
.bar-only{display:none}.panel-only{display:flex}
@media(max-width:1023px){.bar-only{display:flex}.panel-only{display:none!important}}
html.kbd .printbar{position:sticky;bottom:0}
.pp .btn.primary{flex:1 1 auto}
.celllist{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:var(--r-2);overflow:hidden}
.cellrow{display:flex;gap:8px;align-items:center;padding:8px 12px;border-bottom:1px solid var(--line);font-size:13px;min-height:44px}
.cellrow:last-child{border-bottom:0}.cellrow.hl{background:var(--info-soft);box-shadow:inset 3px 0 0 var(--link)}
.cnum{flex:none;width:4.6rem;font-weight:700;color:var(--cell-number);font-variant-numeric:tabular-nums}
.cellrow .ar{color:var(--ink-3);flex:none}
.plainlist{display:flex;flex-direction:column;gap:6px}
.nrow{display:flex;gap:8px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:var(--r-2);font-size:13px;min-height:44px}
.sheetsplit{display:grid;gap:24px;grid-template-columns:minmax(0,22rem) minmax(0,1fr);align-items:start}
@media(max-width:1023px){.sheetsplit{grid-template-columns:minmax(0,1fr)}}
.sheetpic{margin:0;display:flex;flex-direction:column;gap:8px}
.sheetpic .sheetid{display:flex;justify-content:space-between;font-size:12px;color:var(--ink-2);padding:0 2px}
.sheetpic .grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));grid-template-rows:repeat(8,minmax(0,1fr));gap:3px;aspect-ratio:210/297;padding:12px;background:var(--paper-sheet);border:1px solid var(--line-strong);border-radius:4px;box-shadow:0 1px 3px rgba(0,0,0,.18)}
.sheetpic .cell{position:relative;border-radius:3px;border:1px dashed var(--line-strong);overflow:hidden;min-width:0;padding:2px 3px}
.sheetpic .cn{position:absolute;top:1px;left:3px;font-size:10px;font-style:normal;font-weight:700;color:var(--cell-number);font-variant-numeric:tabular-nums;line-height:1}
.sheetpic .cell.used{background:#E9E5DB;border-color:#D5CFC1}.sheetpic .cell.res{border:1px solid var(--reserved-line);background:repeating-linear-gradient(135deg,#F6E6C8 0 4px,#fff 4px 8px)}
.sheetpic .cell.new{background:#E3EAF8;border:1px solid var(--link);color:#1B1B1B}
.sheetpic .cell.hl{outline:3px solid var(--link);outline-offset:1px;z-index:2}
.sheetpic .ct{position:absolute;left:3px;right:3px;bottom:2px;top:13px;font-size:10px;line-height:1.15;overflow:hidden;color:#1B1B1B;font-weight:700}
.sheetpic figcaption{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.sheetpic .lg{display:inline-block;width:12px;height:12px;border-radius:3px;border:1px solid var(--line-strong)}
.sheetpic .lg.used{background:#E9E5DB}.sheetpic .lg.res{background:repeating-linear-gradient(135deg,#F6E6C8 0 3px,#fff 3px 6px);border-color:var(--reserved-line)}.sheetpic .lg.new{background:#E3EAF8;border-color:var(--link)}
.sheetpic .cnx{color:var(--cell-number);font-weight:700}
@media(max-width:639px){.celllist .cellrow:nth-child(n+4){display:none}.showall{align-self:flex-start}.sheetpic .ct{font-size:9px}}
@media(min-width:640px){.showall{display:none!important}}
.fullsheet{}
.bar-count{white-space:nowrap}.tbl td.num{white-space:nowrap}.sheetpic{max-width:30rem}
@media(max-width:1023px){.pp .prev,.pp .fresh{display:none}}
html.shot .printbar,html.shot .savebar,html.shot .selbar{position:static}
html.shot.kbd .printbar,html.shot.kbd .savebar{position:sticky;bottom:0}
@media(max-width:639px){.dialog.fullsheet{min-height:calc(100dvh - 16px);max-height:none;width:100%}html.shot .scrim:not(.inline){padding-top:8px!important}}
.kvbox{display:grid;grid-template-columns:9rem minmax(0,1fr);gap:6px 12px;font-size:13px}
.kvbox dt{color:var(--ink-2)}.kvbox dd{margin:0;min-width:0;overflow-wrap:anywhere}
@media(max-width:639px){.kvbox{grid-template-columns:7rem minmax(0,1fr)}}
.pre{margin:0;max-width:100%;overflow-x:auto;border-radius:var(--r-2);background:var(--sunken);padding:12px;font-size:13px;font-family:"Atkinson Hyperlegible Mono",monospace;font-weight:600;white-space:pre-wrap;overflow-wrap:anywhere}
.savebar{position:sticky;bottom:0;z-index:5;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 16px calc(10px + env(safe-area-inset-bottom,0px));margin:0 -16px;border-top:1px solid var(--line-strong);background:var(--surface)}
html.kbd .savebar{position:sticky;bottom:0}
.sentence{padding:12px 14px;border-radius:var(--r-2);background:var(--info-soft);font-size:15px}
.sentence em{font-style:normal;font-weight:700}
.rbadge{display:inline-flex}
.nowrap{white-space:nowrap}
`;
