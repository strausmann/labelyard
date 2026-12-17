// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Shared pieces of the P5b UI mockups (P5b-2 settings, P5b-3 print dialog, P5b-4 inbox select, P5b-5 rule editor):
// the six styles, the variant each style resolves to on a medium (a model of spec 5.2, 5.3 and 5.5, not product code),
// the direction control with its states, the Classic selects, and small drawn labels. Invented data only.

import { DESIGN, LABEL_CSS, prepare, labelHtml, stackedHtml } from "./p5blib.mjs";
import { qrSvg } from "./p5blib.mjs";

// ---------- the six styles, in the order every list shows them (Classic last) ----------
export const STYLES = [
  { id: "kept", name: "Kept style", de: "Kept-Stil", ds: "QR code left, the code in bold, the name and the place path, as Kept draws its own label.", dsDe: "QR-Code links, der Code fett, Name und Ortspfad, wie Kept sein eigenes Label zeichnet." },
  { id: "name_first", name: "Name first", de: "Name zuerst", ds: "The name leads, large. QR code, code and path sit below it or beside it.", dsDe: "Der Name steht groß vorn. QR-Code, Code und Pfad darunter oder daneben." },
  { id: "headline", name: "Headline", de: "Überschrift", ds: "The name across the whole width, the QR code and the small lines under it.", dsDe: "Der Name über die ganze Breite, darunter QR-Code und kleine Zeilen." },
  { id: "kind_bar", name: "Kind bar", de: "Art-Balken", ds: "A black bar with a symbol for the kind and the code, then QR code and name.", dsDe: "Ein schwarzer Balken mit Symbol für die Art und dem Code, darunter QR-Code und Name." },
  { id: "tower", name: "Tower", de: "Turm", ds: "Portrait: QR code on top, name, path and code centred below. Always across.", dsDe: "Hochformat: QR-Code oben, Name, Pfad und Code zentriert darunter. Immer quer." },
  { id: "classic", name: "Classic", de: "Klassisch", ds: "The label of Labelyard 1.8: QR code, name, a place or brand line, “Kept” and the code.", dsDe: "Das Label von Labelyard 1.8: QR-Code, Name, Ort- oder Markenzeile, „Kept“ und der Code." },
];
export const styleName = (id) => STYLES.find((s) => s.id === id).name;

// Classic's two selects: the rc.2 choices, shown with human labels
export const CLASSIC_TYPES = [
  ["qr_three_lines", "QR code with three lines", "QR-Code mit drei Zeilen"],
  ["qr_two_lines", "QR code with two lines", "QR-Code mit zwei Zeilen"],
  ["qr_one_line", "QR code with one line", "QR-Code mit einer Zeile"],
  ["qr_only", "QR code only", "Nur QR-Code"],
];
export const CLASSIC_PRESETS = [
  ["compact", "Compact", "Kompakt"],
  ["small_qr", "Small QR code", "Kleiner QR-Code"],
  ["standard", "Standard", "Standard"],
];
export const typeLabel = (id, de = false) => CLASSIC_TYPES.find((t) => t[0] === id)[de ? 2 : 1];
export const presetLabel = (id, de = false) => CLASSIC_PRESETS.find((t) => t[0] === id)[de ? 2 : 1];

// ---------- the media of the printers the mockups use ----------
export const MED = {
  ql62: { printer: "Label printer QL (62 mm roll)", short: "the 62 mm roll", name: "62 mm roll", kind: "roll" },
  ql29: { printer: "Label printer QL (29 mm roll)", short: "the 29 mm roll", name: "29 mm roll", kind: "roll" },
  pt24: { printer: "Tape printer 1 (P-touch, 24 mm tape)", short: "24 mm tape", name: "24 mm tape", kind: "tape" },
  pt12: { printer: "Tape printer 1 (P-touch, 12 mm tape)", short: "12 mm tape", name: "12 mm tape", kind: "tape" },
  pt9: { printer: "Tape printer 1 (P-touch, 9 mm tape)", short: "9 mm tape", name: "9 mm tape", kind: "tape" },
  cell: { printer: "Office page printer · sheet L4736 (24 cells)", short: "this sheet cell", name: "70 × 36 mm sheet cell", kind: "sheet" },
};

// ---------- drawing helpers (the same units as p5blib: every length is calc(var(--u) * mm)) ----------
const S = (n) => `calc(var(--u) * ${+n.toFixed(3)})`;
const grouped = (c) => `${c.slice(0, 3)}-${c.slice(3)}`;
const txt = (s, { em, b = false, mono = false, lines = 1, al = "" } = {}) => `<div class="t${mono ? " mono" : ""}" style="font-size:${S(em)};font-weight:${b ? 700 : 400};-webkit-line-clamp:${lines};${al ? `text-align:${al};` : ""}">${s}</div>`;
const at = (x, y, w, h, html, extra = "", cls = "") => `<div class="a ${cls}" style="left:${S(x)};top:${S(y)};${w != null ? `width:${S(w)};` : ""}${h != null ? `height:${S(h)};` : ""}${extra}">${html}</div>`;
const col = (x, y, w, h, items, { just = "center", al = "left", gap = 0.5 } = {}) => at(x, y, w, h, items.join(""), `justify-content:${just};text-align:${al};gap:${S(gap)}`, "col");

// What the 1.8 label (rc.2) draws: line 1 the name, line 2 the place ("In <place>") or brand and model, line 3 "Kept <code>".
export const CDATA = {
  thing: { word: "Thing", name: "Akkuschrauber 18 V", meta: "In Regal 2", code: "K7D2QX" },
  container: { word: "Container", name: "Kiste Weihnachtsdeko", meta: "IKEA SAMLA 22 l", code: "B4N9TW" },
  place: { word: "Place", name: "Regal 2", meta: "Keller", code: "R2H6VC" },
};
DESIGN.classic = (k, o) => {
  const d = o.d[k], L = o.lines ?? 3, x = o.m + o.qr.mm + o.gap, y = (o.h - o.qr.mm) / 2;
  const items = [];
  if (L >= 1) items.push(txt(d.name, { em: o.f2, b: true }));
  if (L >= 2) items.push(txt(d.meta, { em: o.f3 }));
  if (L >= 3) items.push(txt(`Kept ${grouped(d.code)}`, { em: o.f1 }));
  const q = `<div class="a" style="left:${S(o.m)};top:${S(y)};width:${S(o.qr.mm)};height:${S(o.qr.mm)}">${qrSvg("kept:" + d.code, o.qr.n, o.qr.q)}</div>`;
  return q + (items.length ? col(x, o.m2 ?? o.m, o.w - x - o.m, o.h - 2 * (o.m2 ?? o.m), items, { gap: 0.4 }) : "");
};

const QLP = 58.93, QLX = 1.53;
const mk = (medium, dpi, c) => { const o = { sep: "-", ...c.o }; return prepare({ medium, dpi, ...c, o }); };
const ql = (c) => mk("ql", 300, c);
const pt = (tape, p, len, c) => mk("pt", 180, { full: { w: len, h: tape }, print: { x: 0, y: (tape - p) / 2, w: len, h: p }, ...c });
const sheet = (w, h, c) => mk("sheet", 300, { full: { w, h }, print: { x: 0, y: 0, w, h }, ...c });
const withData = (c, d) => { c.d = d; c.o.d = d; return c; };

// ---------- stacked arrangement (QR above the rest, the length follows the content), copied from the P5b-1 addendum ----------
const MEDIA = {
  ql62: { medium: "ql", dpi: 300, full: { w: 62, h: 0 }, print: { x: QLX, y: 0, w: QLP, h: 0 }, qrQ: 2 },
  pt24: { medium: "pt", dpi: 180, full: { w: 24, h: 0 }, print: { x: 2.97, y: 0, w: 18.06, h: 0 }, qrQ: 1, qrTarget: 17.9 },
};
const SP = {
  kept: { stk: "kept", ql62: { qrTarget: 34, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 6.4, f2: 5, f3: 3.4, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.6, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } } },
  name: { stk: "name", ql62: { qrTarget: 28, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 4.6, f2: 6.2, f3: 3.2, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.4, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } } },
  band: { stk: "band", ql62: { qrTarget: 28, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 5.2, f2: 5, f3: 3.2, nl: 2, ml: 1, bh: 8.5 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 2.8, f2: 2.6, f3: 2.5, nl: 3, ml: 2, bh: 5.2 } } },
  tower: { stk: "tower", ql62: { qrTarget: 34, o: { m: 2, mt: 2, gap: 2, tg: 0.8, f1: 5.2, f2: 5.6, f3: 3.4, nl: 2, ml: 1 } }, pt24: { o: { m: 0.5, mt: 1.2, gap: 1.2, tg: 0.5, f1: 3.4, f2: 2.6, f3: 2.5, nl: 3, ml: 2 } } },
};
const stk = (sp, med) => { const s = SP[sp], m = MEDIA[med], q = s[med]; return prepare({ ...m, stk: s.stk, qrTarget: q.qrTarget ?? m.qrTarget, em: [q.o.f1, q.o.f2, q.o.f3], o: q.o }); };

// ---------- the variants (spec 5.2): id -> {title, size, box (mm, for thumbnails), make(kind) -> html} ----------
const P = {
  kept_compact: () => ql({ design: "kept", full: { w: 62, h: 20 }, print: { x: QLX, y: 0, w: QLP, h: 20 }, qrTarget: 17, qrQ: 2, em: [4.4, 3.6, 2.7], o: { m: 1.5, gap: 2, f1: 4.4, f2: 3.6, f3: 2.7, nl: 2, tg: 0.4 } }),
  kept_large: () => ql({ design: "kept", full: { w: 90, h: 62 }, print: { x: 0, y: QLX, w: 90, h: QLP }, qrTarget: 40, qrQ: 2, em: [7, 5.2, 3.6], o: { m: 3, gap: 3.5, f1: 7, f2: 5.2, f3: 3.6, nl: 3, tg: 0.8 } }),
  headline: () => ql({ design: "headline", var: true, full: { w: 62, h: 38 }, print: { x: QLX, y: 0, w: QLP, h: 38 }, qrTarget: 17, qrQ: 2, em: [7, 4.2, 2.8], o: { m: 2, gap: 2, f1: 4.2, f2: 7, f3: 2.8, nl: 2 } }),
  kind_bar: () => ql({ design: "band", full: { w: 62, h: 28 }, print: { x: QLX, y: 0, w: QLP, h: 28 }, qrTarget: 17, qrQ: 2, em: [4.2, 4.4, 2.7], o: { m: 1.8, m2: 1.8, gap: 2, f1: 4.2, f2: 4.4, f3: 2.7, nl: 2, bh: 7.5 } }),
  tower: () => ql({ design: "tower", full: { w: 62, h: 64 }, print: { x: QLX, y: 0, w: QLP, h: 64 }, qrTarget: 34, qrQ: 2, em: [4.6, 6, 3], o: { m: 2.5, gap: 2, f1: 4.6, f2: 6, f3: 3, nl: 2 } }),
  kept_ql29: () => ql({ design: "kept", full: { w: 62, h: 29 }, print: { x: 0, y: QLX, w: 62, h: 25.93 }, qrTarget: 23, qrQ: 2, em: [4.2, 3.6, 2.6], o: { m: 2, gap: 2, f1: 4.2, f2: 3.6, f3: 2.6, nl: 2, tg: 0.4 } }),
  name_first_ql29: () => ql({ design: "side", full: { w: 90, h: 29 }, print: { x: 0, y: QLX, w: 90, h: 25.93 }, qrTarget: 23, qrQ: 2, em: [3.4, 6.2, 3], o: { m: 2, m2: 1, gap: 2.5, f1: 3.4, f2: 6.2, f3: 3, nl: 2 } }),
  tower_ql29: () => ql({ design: "tower", full: { w: 29, h: 44 }, print: { x: QLX, y: 0, w: 25.93, h: 44 }, qrTarget: 23, qrQ: 2, em: [3.4, 3, 2.5], o: { m: 1.2, gap: 1.5, f1: 3.4, f2: 3, f3: 2.5, nl: 2 } }),
  kept_tape24: () => pt(24, 18.06, 72, { design: "kept", qrTarget: 17.9, qrQ: 1, em: [4, 3.4, 2.5], o: { m: 1.5, m2: 0.6, gap: 2, f1: 4, f2: 3.4, f3: 2.5, nl: 2, tg: 0.35 } }),
  name_first_tape24: () => pt(24, 18.06, 82, { design: "side", qrTarget: 17.9, qrQ: 1, em: [3.2, 5.4, 2.8], o: { m: 1.5, m2: 0.6, gap: 2.5, f1: 3.2, f2: 5.4, f3: 2.8, nl: 2 } }),
  kept_tape12: () => pt(12, 9.88, 58, { design: "kept", qrTarget: 9.8, qrQ: 1, em: [2.6, 2.5, 2.5], o: { m: 0.6, m2: 0.25, gap: 1.6, f1: 2.6, f2: 2.5, f3: 2.5, nl: 1, tg: 0.1 } }),
  name_first_tape12: () => pt(12, 9.88, 62, { design: "side", qrTarget: 9.8, qrQ: 1, em: [2.5, 4, 2.5], o: { m: 0.6, m2: 0.3, gap: 2, f1: 2.5, f2: 4, f3: 2.5, nl: 1 } }),
  kept_tape9_short: () => pt(9, 7.06, 56, { design: "kept", qrTarget: 7, qrQ: 1, qrN: 21, em: [2.6, 2.5], o: { m: 0.6, m2: 0.3, gap: 1.5, f1: 2.6, f2: 2.5, nl: 1, tg: 0.2 } }),
  text_only_9: () => pt(9, 7.06, 50, { design: "text", em: [2.5, 3.2, 2.5], o: { m: 1, m2: 0.2, f1: 2.5, f2: 3.2, f3: 2.5, nl: 1 } }),
  kept_cell: () => sheet(70, 36, { design: "kept", qrTarget: 24, qrQ: 3, em: [6, 4.6, 3], o: { m: 3, gap: 3, f1: 6, f2: 4.6, f3: 3, nl: 2, tg: 0.7 } }),
  headline_cell: () => sheet(70, 36, { design: "headline", qrTarget: 14, qrQ: 3, em: [6, 3.8, 2.8], o: { m: 3, gap: 2, f1: 3.8, f2: 6, f3: 2.8, nl: 2 } }),
  kind_bar_cell: () => sheet(70, 36, { design: "band", qrTarget: 22, qrQ: 3, em: [4.6, 5, 3], o: { m: 3, m2: 2.5, gap: 3, f1: 4.6, f2: 5, f3: 3, nl: 2, bh: 7 } }),
  // Classic, the rc.2 label. Presets and content types change the proportions; the numbers are indicative (see the page notes).
  classic: (type = "qr_three_lines", preset = "compact") => {
    const lines = { qr_three_lines: 3, qr_two_lines: 2, qr_one_line: 1, qr_only: 0 }[type];
    const g = { compact: { h: 17, q: 13, f2: 4.2, f3: 2.9, f1: 2.1 }, small_qr: { h: 17, q: 10, f2: 4.6, f3: 3.2, f1: 2.4 }, standard: { h: 24, q: 20, f2: 5.6, f3: 3.8, f1: 2.8 } }[preset];
    return withData(ql({ design: "classic", full: { w: 62, h: g.h }, print: { x: QLX, y: 0, w: QLP, h: g.h }, qrTarget: g.q, qrQ: 2, em: [g.f1, g.f2, g.f3], o: { m: 1.8, gap: 2, f1: g.f1, f2: g.f2, f3: g.f3, lines } }), CDATA);
  },
  classic_large: () => withData(ql({ design: "classic", full: { w: 90, h: 62 }, print: { x: 0, y: QLX, w: 90, h: QLP }, qrTarget: 40, qrQ: 2, em: [3.8, 6.4, 4.6], o: { m: 3, gap: 3.5, f1: 3.8, f2: 6.4, f3: 4.6, lines: 3 } }), CDATA),
  classic_tape24: () => withData(pt(24, 18.06, 72, { design: "classic", qrTarget: 17.9, qrQ: 1, em: [3, 4, 3], o: { m: 1.5, m2: 0.6, gap: 2, f1: 3, f2: 4, f3: 3, lines: 3 } }), CDATA),
  classic_tape12: () => withData(pt(12, 9.88, 58, { design: "classic", qrTarget: 9.8, qrQ: 1, em: [2.5, 3.1, 2.5], o: { m: 0.6, m2: 0.3, gap: 1.6, f1: 2.5, f2: 3.1, f3: 2.5, lines: 2 } }), CDATA),
  classic_cell: () => withData(sheet(70, 36, { design: "classic", qrTarget: 24, qrQ: 3, em: [3.4, 5.4, 3.8], o: { m: 3, gap: 3, f1: 3.4, f2: 5.4, f3: 3.8, lines: 3 } }), CDATA),
};
const draw1 = (id, ...args) => (k) => { const c = P[id](...args); return labelHtml(c, k); };
const drawS = (sp, med) => (k) => stackedHtml(stk(sp, med), k);
const V = {
  kept_compact: { title: "Kept style, compact", size: "62 × 20 mm", box: [62, 20], make: draw1("kept_compact") },
  kept_large: { title: "Kept style, large", size: "90 × 62 mm, the length follows the content", box: [90, 62], make: draw1("kept_large") },
  kept_stacked: { title: "Kept style, stacked", size: "62 mm wide, the length follows the content", box: [62, 57], make: drawS("kept", "ql62") },
  headline: { title: "Headline", size: "62 × 38 mm, the length follows the content", box: [62, 38], make: draw1("headline") },
  headline_stacked: { title: "Headline, stacked", size: "62 mm wide, the length follows the content", box: [62, 56], make: drawS("name", "ql62") },
  kind_bar: { title: "Kind bar", size: "62 × 28 mm", box: [62, 28], make: draw1("kind_bar") },
  kind_bar_stacked: { title: "Kind bar, stacked", size: "62 mm wide, the length follows the content", box: [62, 52], make: drawS("band", "ql62") },
  tower: { title: "Tower", size: "62 × 64 mm", box: [62, 64], make: draw1("tower") },
  kept_ql29: { title: "Kept style", size: "62 × 29 mm", box: [62, 29], make: draw1("kept_ql29") },
  name_first_ql29: { title: "Name first", size: "90 × 29 mm", box: [90, 29], make: draw1("name_first_ql29") },
  tower_ql29: { title: "Tower", size: "29 × 44 mm", box: [29, 44], make: draw1("tower_ql29") },
  kept_tape24: { title: "Kept style, three lines", size: "72 × 24 mm tape", box: [72, 24], make: draw1("kept_tape24") },
  name_first_tape24: { title: "Name first", size: "82 × 24 mm tape", box: [82, 24], make: draw1("name_first_tape24") },
  tower_tape24: { title: "Tower", size: "24 mm tape, the length follows the content", box: [24, 60], make: drawS("tower", "pt24") },
  kept_stacked_tape24: { title: "Kept style, stacked", size: "24 mm tape, the length follows the content", box: [24, 60], make: drawS("kept", "pt24") },
  kept_tape12: { title: "Kept style, three lines", size: "58 × 12 mm tape", box: [58, 12], make: draw1("kept_tape12") },
  name_first_tape12: { title: "Name first", size: "62 × 12 mm tape", box: [62, 12], make: draw1("name_first_tape12") },
  kept_tape9_short: { title: "Kept style, short-code QR", size: "56 × 9 mm tape", box: [56, 9], make: draw1("kept_tape9_short") },
  text_only_9: { title: "Text only, no QR code", size: "50 × 9 mm tape", box: [50, 9], make: draw1("text_only_9") },
  kept_cell: { title: "Kept style", size: "70 × 36 mm cell", box: [70, 36], make: draw1("kept_cell") },
  headline_cell: { title: "Headline", size: "70 × 36 mm cell", box: [70, 36], make: draw1("headline_cell") },
  kind_bar_cell: { title: "Kind bar", size: "70 × 36 mm cell", box: [70, 36], make: draw1("kind_bar_cell") },
  classic_cell: { title: "Classic", size: "70 × 36 mm cell", box: [70, 36], make: draw1("classic_cell") },
  classic_large: { title: "Classic, along", size: "90 × 62 mm, the length follows the content", box: [90, 62], make: draw1("classic_large") },
  classic_tape24: { title: "Classic", size: "72 × 24 mm tape", box: [72, 24], make: draw1("classic_tape24") },
  classic_tape12: { title: "Classic, two lines", size: "58 × 12 mm tape", box: [58, 12], make: draw1("classic_tape12") },
};
const classicV = (type, preset) => { const h = { compact: 17, small_qr: 17, standard: 24 }[preset]; return { title: `Classic, ${presetLabel(preset).toLowerCase()}`, size: `62 × ${h} mm`, box: [62, h], make: (k) => labelHtml(P.classic(type, preset), k) }; };

// ---------- what a style resolves to on a medium (spec 5.2, 5.3, 5.5) ----------
// dir: auto | across | along. Returns the variant, the style it was drawn for (fallbackFrom), and why the direction changed.
export function dirAvail(med, style) {
  const a = { across: { ok: true, reason: "" }, along: { ok: true, reason: "" }, fixed: "" };
  const roll = med === "ql62" || med === "ql29" || med === "pt24";
  if (style === "tower" && roll) { a.along = { ok: false, reason: "The Tower always stands across." }; a.fixed = "across"; }
  if (med === "ql29" && style !== "tower") a.across = { ok: false, reason: "QL 29 prints across for the Tower only." };
  if (med === "pt12" || med === "pt9") a.across = { ok: false, reason: "This tape is too narrow for an across label." };
  return a;
}
export function resolve(style, dir, med, { type = "qr_three_lines", preset = "compact" } = {}) {
  const av = dirAvail(med, style);
  let direction = dir, dirNote = "";
  if (dir === "across" && !av.across.ok) { direction = "along"; dirNote = `${av.across.reason} Printed along.`; }
  if (dir === "along" && !av.along.ok) { direction = "across"; dirNote = `${av.along.reason} Printed across.`; }
  let id, from = "";
  const S_ = style === "headline" ? "name_first" : style; // the two stand in for each other (spec 5.3)
  const d = direction;
  const fb = (to) => { id = to; from = styleName(style); };
  switch (med) {
    case "ql62":
      if (style === "classic") id = d === "along" ? "classic_large" : "classic";
      else if (style === "kept") id = d === "along" ? "kept_large" : d === "across" ? "kept_stacked" : "kept_compact";
      else if (S_ === "name_first") { if (d === "along") fb("kept_large"); else id = d === "across" ? "headline_stacked" : "headline"; }
      else if (style === "kind_bar") { if (d === "along") fb("kept_large"); else id = d === "across" ? "kind_bar_stacked" : "kind_bar"; }
      else id = "tower";
      break;
    case "ql29":
      if (style === "tower") id = "tower_ql29";
      else if (S_ === "name_first") id = "name_first_ql29";
      else if (style === "kept") id = "kept_ql29";
      else fb("kept_ql29");
      break;
    case "pt24":
      if (style === "classic") id = "classic_tape24";
      else if (style === "kept") id = d === "across" ? "kept_stacked_tape24" : "kept_tape24";
      else if (S_ === "name_first") id = "name_first_tape24";
      else if (style === "tower") id = "tower_tape24";
      else fb("kept_tape24");
      break;
    case "pt12":
      if (style === "kept") id = "kept_tape12";
      else if (style === "classic") id = "classic_tape12";
      else if (S_ === "name_first") id = "name_first_tape12";
      else fb("kept_tape12");
      break;
    case "pt9":
      if (style === "kept") id = "kept_tape9_short";
      else if (S_ === "name_first") id = "text_only_9";
      else fb("kept_tape9_short");
      break;
    default: // sheet cell, landscape 70 × 36
      if (style === "kept") id = "kept_cell";
      else if (S_ === "name_first") id = "headline_cell";
      else if (style === "kind_bar") id = "kind_bar_cell";
      else if (style === "classic") id = "classic_cell";
      else fb("kept_cell");
  }
  const v = id === "classic" ? classicV(type, preset) : V[id];
  return { id, ...v, fallbackFrom: from, dirNote, direction: direction === "auto" ? (style === "tower" ? "across" : "auto") : direction, avail: av, med };
}
export const fallbackText = (r, style) => (r.fallbackFrom ? `${styleName(style)} is not available on ${MED[r.med].name}. Drawn as ${r.title}.` : "");

// ---------- UI pieces ----------
export const drawn = (r, k, { big = false } = {}) => `<span class="thl${big ? " bigl" : ""}" style="--w:${r.box[0]};--h:${r.box[1]}"><span class="lbwrap">${r.make(k)}</span></span>`;

export function styleCard({ s, on, med, kind = "thing", type, preset, badge = "", prefix = "sc", lang = "en" }) {
  const r = resolve(s.id, "auto", med, { type, preset });
  const sub = r.fallbackFrom ? `<span class="small muted">${lang === "de" ? "Hier gezeichnet als" : "Drawn as"} ${r.title}</span>` : s.id === "headline" && (med === "ql62") ? `<span class="small muted">${lang === "de" ? "Auf der Rolle wie Name zuerst" : "Drawn like Name first on this roll"}</span>` : "";
  return `<div class="scard${on ? " on" : ""}" role="radio" aria-checked="${on}" tabindex="0" aria-label="${lang === "de" ? s.de : s.name}"><span class="th" aria-hidden="true">${drawn(r, kind)}</span><span class="tx"><span class="nm"><b>${lang === "de" ? s.de : s.name}</b>${badge}<i class="rd" aria-hidden="true"></i></span><span class="ds">${lang === "de" ? s.dsDe : s.ds}</span>${sub}</span></div>`;
}
export const styleGrid = (o) => `<div class="sgrid" role="radiogroup" aria-label="${o.lang === "de" ? "Stil" : "Style"}">${STYLES.map((s) => styleCard({ ...o, s, on: s.id === o.on, badge: s.id === "classic" && o.classicBadge ? o.classicBadge : "" })).join("")}</div>`;

/** The direction control. States per spec 5.5: on, off (selectable) and dis (disabled with its reason below the control). */
export function dirSeg({ med, style, dir = "auto", lang = "en", reasonOverride = "" }) {
  const av = dirAvail(med, style), de = lang === "de";
  const fixed = av.fixed;
  const eff = fixed || dir;
  const opt = (id, label, sub, state) => `<div class="o ${state}" role="radio" aria-checked="${state === "on"}"${state === "dis" ? ' aria-disabled="true"' : ""} tabindex="${state === "dis" ? -1 : 0}"><b>${label}</b><small>${sub}</small></div>`;
  const st = (id) => (fixed ? (id === fixed ? "on" : "dis") : id === "auto" ? (eff === "auto" ? "on" : "off") : !av[id].ok ? "dis" : eff === id ? "on" : "off");
  const reasons = fixed ? [av.along.reason] : [av.across, av.along].filter((x) => !x.ok).map((x) => x.reason);
  const why = reasonOverride || reasons.join(" ");
  return `<div class="dc"><div class="dseg" role="radiogroup" aria-label="${de ? "Richtung" : "Direction"}">${opt("auto", de ? "Automatisch" : "Automatic", de ? "das Medium entscheidet" : "the medium decides", st("auto"))}${opt("across", de ? "Quer" : "Across", de ? "QR-Code oben" : "QR code on top", st("across"))}${opt("along", de ? "Längs" : "Along", de ? "QR-Code links" : "QR code on the left", st("along"))}</div>${why ? `<p class="why"><span aria-hidden="true">&#9888;</span><span>${why}</span></p>` : ""}</div>`;
}

/** The two Classic selects. open: "type" | "preset" | "" opens that list. */
export function classicFields({ type, preset, open = "", lang = "en", fieldFn, selectFn, hintType = "", hintPreset = "" }) {
  const de = lang === "de";
  const list = (items, cur, label) => `<div class="listbox clist" role="listbox" aria-label="${label}">${items.map((t) => `<div class="o${t[0] === cur ? " sel" : ""}" role="option" aria-selected="${t[0] === cur}"><span>${t[de ? 2 : 1]}</span>${t[0] === cur ? "&#10003;" : ""}</div>`).join("")}</div>`;
  const sel = (items, cur, o) => (o ? `<div class="select is-focus up" data-kbfocus><span>${items.find((t) => t[0] === cur)[de ? 2 : 1]}</span></div>${list(items, cur, "")}` : selectFn(items.find((t) => t[0] === cur)[de ? 2 : 1]));
  return `<div class="grid2 cfields">${fieldFn(de ? "Inhaltstyp" : "Content type", sel(CLASSIC_TYPES, type, open === "type"), hintType || (de ? "Wie viele Zeilen neben dem QR-Code stehen." : "How many lines sit beside the QR code."))}${fieldFn(de ? "Layout-Voreinstellung" : "Layout preset", sel(CLASSIC_PRESETS, preset, open === "preset"), hintPreset || (de ? "Größe von Label und QR-Code auf der Rolle." : "The size of the label and its QR code on the roll."))}</div>`;
}

export const STYLE_LISTBOX = (on, { up = false } = {}) => `<div class="listbox slist" role="listbox" aria-label="Style">${STYLES.map((s) => `<div class="o${s.id === on ? " sel" : ""}" role="option" aria-selected="${s.id === on}"><span class="col" style="gap:0;min-width:0"><b>${s.name}</b><span class="small muted wrap">${s.ds}</span></span>${s.id === on ? "&#10003;" : ""}</div>`).join("")}</div>`;

export const P5B2CSS = `
${LABEL_CSS.split("\n").filter((l) => /^\.lb/.test(l)).join("\n")}
.lbwrap{display:inline-block;line-height:0}
.lb.flow{height:auto;overflow:hidden}.lb .pa{outline:1px dashed #A9BEE6;outline-offset:-1px}.lb .qr svg{width:100%;height:100%;display:block}.lb .qr{flex:none}.lb .bar{display:flex}
.thl{display:inline-block;line-height:0;--u:min(calc(var(--tw,180px) / var(--w)),calc(var(--th,84px) / var(--h)))}
.bigl{--tw:min(310px,calc(100vw - 96px));--th:420px;--u:min(5px,calc(var(--tw) / var(--w)),calc(var(--th) / var(--h)))}
.sgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(14rem,1fr));gap:12px}
.scard{position:relative;display:flex;flex-direction:column;gap:10px;padding:12px;border:1px solid var(--line-strong);border-radius:var(--r-3);background:var(--surface);min-width:0;min-height:44px}
.scard.on{border-color:var(--accent);box-shadow:inset 0 0 0 2px var(--accent);background:var(--accent-soft)}
.scard .th{--tw:184px;--th:82px;display:flex;align-items:center;justify-content:center;height:96px;background:var(--sunken);border-radius:var(--r-2);overflow:hidden}
.scard.on .th{background:var(--surface)}
.scard .tx{display:flex;flex-direction:column;gap:4px;min-width:0}
.scard .nm{display:flex;align-items:center;gap:8px}.scard .nm b{font-size:15px}.scard .nm .rd{margin-left:auto;width:20px;height:20px;flex:none;border:2px solid var(--line-strong);border-radius:50%;background:var(--surface)}
.scard.on .nm .rd{border-color:var(--accent);background:var(--accent);box-shadow:inset 0 0 0 4px var(--surface)}
.scard .ds{font-size:13px;color:var(--ink-2)}
@media(max-width:639px){.sgrid{grid-template-columns:minmax(0,1fr)}.scard{flex-direction:row;align-items:center}.scard .th{--tw:120px;--th:66px;width:132px;height:80px;flex:none}}
.dc{display:flex;flex-direction:column;gap:8px;max-width:34rem}
.dseg{display:flex;border:1px solid var(--line-strong);border-radius:var(--r-2);overflow:hidden;background:var(--surface)}
.dseg .o{flex:1;min-width:0;min-height:56px;padding:6px 10px;display:flex;flex-direction:column;justify-content:center;border-left:1px solid var(--line)}.dseg .o:first-child{border-left:0}
.dseg .o b{font-size:14px}.dseg .o small{font-size:12px;color:var(--ink-3)}
.dseg .o.on{background:var(--accent-soft);box-shadow:inset 0 0 0 2px var(--accent)}
.dseg .o.dis{background:var(--sunken);color:var(--ink-3)}.dseg .o.dis b{text-decoration:line-through;text-decoration-thickness:1px}
.dc .why{margin:0;font-size:13px;color:var(--ink-2);display:flex;gap:8px}
@media(max-width:639px){.dseg .o{padding:6px 8px}.dseg .o small{font-size:11px}}
.paper2{display:flex;justify-content:center;align-items:center;padding:16px;background:var(--sunken);border-radius:var(--r-2);overflow:auto}
.resolved{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:baseline;font-size:14px}.resolved b{font-weight:700}
.cfields .listbox{margin-top:4px}.clist .o,.slist .o{gap:12px;padding:8px 12px}
.slist{max-width:34rem}.slist .o.sel .small{font-weight:400}
.tight p{margin:0}
.classicbox{padding:14px 16px;border-radius:var(--r-2);background:var(--sunken);border:1px solid var(--line)}
`;
export { qrSvg };
