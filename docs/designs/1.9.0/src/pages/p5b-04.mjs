// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
// P5b-4 — Print inbox: the layout select of a Kept line (six styles + direction in every state of spec 5.5, "Previous layout" for old lines).

import { P3CSS, app, cartContent, lineRow, printPanel, views } from "../p3lib.mjs";
import { badge, field, icon, note, select } from "../lib.mjs";
import { MED, cellImg, P5B2CSS, STYLES, STYLE_LISTBOX, dirSeg, drawn, fallbackText, resolve, styleName } from "../p5b2lib.mjs";

const KL = [
  { id: 1, name: "Akkuschrauber 18 V", app: "Kept", ref: "K7D-2QX", origin: "Kept", age: ["Just now", "Gerade eben"], exp: 30, l2: "Thing", kind: "thing" },
  { id: 2, name: "Kiste Weihnachtsdeko", app: "Kept", ref: "B4N-9TW", origin: "Kept", age: ["8 min ago", "vor 8 Min."], exp: 30, l2: "Container", kind: "container" },
  { id: 3, name: "Regal 2", app: "Kept", ref: "R2H-6VC", origin: "Kept", age: ["8 min ago", "vor 8 Min."], exp: 30, l2: "Place", kind: "place" },
  { id: 4, name: "Gartenschlauch 20 m", app: "Kept", ref: "M5P-3JD", origin: "Kept", age: ["Yesterday 16:40", "Gestern 16:40"], exp: 29, l2: "Thing", kind: "thing", old: true },
  { id: 5, name: "Oat milk, barista edition", app: "Grocy", ref: "grcy:p:12", origin: "Grocy", age: ["Yesterday 09:03", "Gestern 09:03"], exp: 29, l2: "Product" },
];
const PREV = "QR code, code and title";
const DIRTXT = { auto: "Automatic", across: "Across", along: "Along" };
const chip = (txt, open = false) => `<a class="layline${open ? " open" : ""}" href="#" aria-expanded="${open}">${icon("settings", 16)}<span>Label: ${txt}</span><span class="chev" aria-hidden="true">${open ? "▴" : "▾"}</span></a>`;

function editor(o) {
  const { l, style, dir = "auto", med, list = false, prev = false, die = false, turned = false } = o;
  const r = resolve(style, dir, med);
  const fb = fallbackText(r, style);
  const notes = [];
  if (fb) notes.push(note("warn", "Style changed", fb, "warn"));
  if (r.dirNote) notes.push(note("warn", "Direction changed", r.dirNote, "warn"));
  if (turned) notes.push(note("info", "Across turns the label in the cell.", "The Kept style is drawn for the cell turned by 90 degrees (an 88.9 × 63.5 mm canvas, QR code left of the text) and turned clockwise into the cell, so the text reads along the cell's short side. The picture is the hub's real render of this cell.", "info"));
  if (die) notes.push(note("bad", "Die-cut rolls are not supported.", "Labelyard prints Kept labels on continuous rolls. Load a continuous roll or choose another printer.", "x"));
  const cur = prev ? `Previous layout: ${PREV}` : styleName(style);
  const prevEntry = `<div class="o${prev ? " sel" : ""}" role="option" aria-selected="${prev}"><span class="col" style="gap:0;min-width:0"><b>Previous layout: ${PREV}</b><span class="small muted wrap">Keeps printing as stored. Read-only: it cannot be chosen again.</span></span>${prev ? "&#10003;" : ""}</div>`;
  const lb = (on) => STYLE_LISTBOX(on).replace('<div class="listbox slist" role="listbox" aria-label="Style">', `<div class="listbox slist" role="listbox" aria-label="Style">${prev || o.showPrev ? prevEntry : ""}`);
  const ctl = list ? `<div class="select is-focus up" data-kbfocus><span>${cur}</span></div>${lb(prev ? "" : style)}` : select(cur);
  const dirBlock = die ? `<p class="small muted">Direction does not apply to a die-cut roll: the die fixes width and length.</p>` : `<div class="field"><label>Direction</label>${dirSeg({ med, style, dir })}</div>`;
  const rt = turned ? { ...cellImg("cell-portrait-across-thing"), title: "Kept style, turned by 90 degrees", size: "63.5 × 88.9 mm cell" } : null;
  const draw = die ? "" : turned ? `<div class="row g12 wrap-row" style="align-items:center"><div class="paper2 mini tall">${drawn(rt, l.kind, {})}</div><p class="resolved col g4" style="gap:2px"><span class="muted">Drawn as</span><b>${rt.title}</b><span class="muted">${rt.size}</span></p></div>` : `<div class="row g12 wrap-row" style="align-items:center"><div class="paper2 mini">${drawn(r, l.kind, {})}</div><p class="resolved col g4" style="gap:2px"><span class="muted">Drawn as</span><b>${r.title}</b><span class="muted">${r.size}</span></p></div>`;
  return `<li class="lexp col g12" aria-label="Label layout for ${l.name}"><div class="row between g8"><h3 class="bold" style="font-size:15px">Label layout for ${l.name}</h3></div>
    ${prev ? note("info", "This line keeps its old layout.", "It was parked before Kept styles existed and prints as stored. Choose a style to change it; a refresh from Kept does not change the layout.", "info") : ""}
    ${field("Style", ctl, list ? "" : "Applies to this line only. The default per kind is in Settings › Integrations › Kept › Label format.")}${dirBlock}${draw}${notes.join("")}</li>`;
}

function page({ open = 1, style = "kept", dir = "auto", med = "ql62", list = false, prev = false, die = false, turned = false, ed = {} }) {
  const sel = [1, 2, 3];
  const rows = KL.map((l) => {
    const isOpen = l.id === open;
    const sty = l.id === 3 ? "name_first" : "kept";
    let c = "";
    if (l.id === 5) c = "";
    else if (l.old) c = chip(`Previous layout (${PREV})`, isOpen);
    else if (isOpen) c = chip(`${styleName(style)} · ${DIRTXT[dir]}`, true);
    else c = chip(`${styleName(sty)} · Automatic`);
    const row = lineRow(l, { sel: sel.includes(l.id), extra: c });
    return row + (isOpen ? editor({ l, style, dir, med, list, prev, die, turned, ...ed }) : "");
  }).join("");
  const panel = printPanel({ labels: 3, total: 5, printer: MED[med].printer, previews: "", status: die ? "" : "ready" }).replace("Tape 24 mm", med === "ql62" ? "62 mm continuous" : med === "ql29" ? "29 mm continuous" : (med === "cell" || med === "cellp") ? "A4 sheets" : med === "pt12" ? "Tape 12 mm" : "Tape 24 mm");
  return cartContent({ lines: KL, sel, rows, panel, sumLines: 5, sumLabels: 5, barLabels: 3, bare: true });
}

const NOTES = {
  line: ["The print inbox with Kept lines. Every Kept line shows its layout as one touch target under the facts (“Label: Kept style · Automatic”); touching it opens the editor under the line. Other sources (the Grocy line) keep their generic layout list unchanged (M6).", "The editor: Style (six entries: Kept style, Name first, Headline, Kind bar, Tower, Classic), Direction (Automatic, Across, Along) and, under them, what will be printed on the printer chosen in the Print panel: the resolved variant, drawn. Size and variant are never stored on the line: they follow the printer at print time. No choice means the kind's default from Settings."],
  list: ["The style select open on a phone with the on-screen keyboard height (390 × 500): select, list and print bar stay in view."],
  tower: ["The Tower on a 62 mm roll: stacked by nature, so Across is fixed and Automatic and Along are disabled with the reason below the control."],
  tape12: ["12 mm tape with Kind bar chosen: the style falls back to the Kept style (a bar does not fit), and Across is disabled with the reason “This tape is too narrow for an across label”. Nothing fails; the editor tells what will print."],
  ql29: ["A 29 mm roll: Across is available for the Tower only, so for the Kept style it is disabled with its reason. Headline and Kind bar fall back."],
  cell: ["A sheet cell with Across chosen: the label is turned by 90 degrees in the cell (spec 5.4). The editor says what that means and shows the hub's real render of a portrait 63.5 × 88.9 mm cell with the Kept style turned."],
  diecut: ["A die-cut roll in the printer: the direction control is hidden (the die fixes width and length) and the editor says Kept labels need a continuous roll (the existing refusal media_type_mismatch)."],
  old: ["A line parked before Kept styles existed (rc.2 inbox lines keep the layout they were created with). The select shows the stored value as “Previous layout: QR code, code and title”, read-only, with a note; choosing any style replaces it for good."],
  oldlist: ["The same line with its select open: the first entry is the read-only “Previous layout” entry, followed by the six styles."],
};
export default {
  file: "p5b-04-kept-inbox-select",
  title: "P5b-4 Kept inbox layout select",
  views: ["line", "list", "tower", "tape12", "ql29", "cell", "diecut", "old", "oldlist"],
  viewSpecs: [{ id: "line" }, { id: "list", kb: true }, { id: "tower" }, { id: "tape12" }, { id: "ql29" }, { id: "cell" }, { id: "diecut" }, { id: "old" }, { id: "oldlist" }],
  css: P3CSS + P5B2CSS + `.layline{display:inline-flex;align-items:center;gap:6px;min-height:44px;color:var(--link);font-size:13px;font-weight:700;text-decoration:none}.layline svg{width:16px;height:16px}.layline .chev{color:var(--ink-3)}
  .lexp{margin:-4px 0 0;padding:14px;border:1px solid var(--link);border-radius:var(--r-3);background:var(--sunken);list-style:none}.paper2.mini{padding:10px;min-width:12rem;--tw:240px;--th:110px}.paper2.mini .thl{--tw:240px;--th:100px}.paper2.mini.tall .thl{--tw:200px;--th:230px}`,
  body: () => app({ content: views({
    line: page({}),
    list: page({ list: true }),
    tower: page({ open: 2, style: "tower", dir: "across" }),
    tape12: page({ style: "kind_bar", dir: "across", med: "pt12" }),
    ql29: page({ style: "kept", dir: "across", med: "ql29" }),
    cell: page({ style: "kept", dir: "across", med: "cellp", turned: true }),
    diecut: page({ style: "kept", med: "ql62", die: true }),
    old: page({ open: 4, prev: true }),
    oldlist: page({ open: 4, prev: true, list: true }),
  }, NOTES) }),
};
