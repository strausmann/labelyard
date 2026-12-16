// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pieces of the P5b mockup (Kept label layouts). Labels are drawn HTML/CSS boxes whose size is `calc(var(--u) * mm)`, so every
// length on the page is a real millimetre value at the stated scale. The QR codes are drawn patterns of the right module
// count (not scannable); all names, codes and addresses are invented.

// ---------- small helpers ----------
const S = (n) => `calc(var(--u) * ${+n.toFixed(3)})`;
const r2 = (n) => Math.round(n * 100) / 100;
const PT = (mm) => r2(mm / 0.3528); // 1 pt = 0.3528 mm
export const mmToPt = PT;

function hash(s) { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0; return h; }

// QR version 3 = 29 modules, version 1 = 21. `q` quiet-zone modules on every side are part of the box.
export function qrSvg(seed, n = 29, q = 2) {
  let h = hash(seed);
  const bit = () => { h = Math.imul(h ^ (h >>> 15), 2246822519) >>> 0; h ^= h >>> 13; h = Math.imul(h, 3266489917) >>> 0; return (h >>> 7) & 1; };
  const g = Array.from({ length: n }, () => Array(n).fill(null));
  const finder = (fx, fy) => { for (let y = -1; y <= 7; y++) for (let x = -1; x <= 7; x++) { const X = fx + x, Y = fy + y; if (X < 0 || Y < 0 || X >= n || Y >= n) continue; const edge = x === 0 || x === 6 || y === 0 || y === 6; const core = x >= 2 && x <= 4 && y >= 2 && y <= 4; g[Y][X] = x >= 0 && x <= 6 && y >= 0 && y <= 6 && (edge || core) ? 1 : 0; } };
  finder(0, 0); finder(n - 7, 0); finder(0, n - 7);
  for (let i = 8; i < n - 8; i++) { g[6][i] = i % 2 === 0 ? 1 : 0; g[i][6] = i % 2 === 0 ? 1 : 0; }
  if (n >= 25) for (let y = -2; y <= 2; y++) for (let x = -2; x <= 2; x++) g[n - 7 + y][n - 7 + x] = Math.max(Math.abs(x), Math.abs(y)) === 1 ? 0 : 1;
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (g[y][x] === null) g[y][x] = bit();
  let d = "";
  for (let y = 0; y < n; y++) { let x = 0; while (x < n) { if (!g[y][x]) { x++; continue; } let e = x; while (e < n && g[y][e]) e++; d += `M${x + q} ${y + q}h${e - x}v1h-${e - x}z`; x = e; } }
  const N = n + 2 * q;
  return `<svg viewBox="0 0 ${N} ${N}" shape-rendering="crispEdges" aria-hidden="true"><path d="${d}" fill="#1B1B1B"/></svg>`;
}

// How a QR box of about `target` mm comes out on a printer of `dpi`: whole dots per module, never fractions.
export function qrFit(target, dpi, n = 29, q = 2) {
  const N = n + 2 * q, dots = Math.floor((target * dpi) / 25.4), m = Math.floor(dots / N);
  const mm = (m * N * 25.4) / dpi;
  return { n, q, N, m, mm: r2(mm), modMm: r2((m * 25.4) / dpi), ok: m >= 1 };
}

// ---------- invented items ----------
export const DATA = {
  thing: { word: "Thing", name: "Akkuschrauber 18\u00a0V", meta: "Keller › Regal 2", code: "K7D2QX" },
  container: { word: "Container", name: "Kiste Weihnachtsdeko", meta: "IKEA SAMLA 22 l", code: "B4N9TW" },
  place: { word: "Place", name: "Regal 2", meta: "Keller", code: "R2H6VC" },
};
export const WORST = {
  thing: { word: "Thing", name: "Akkuschrauber-Set mit zwei Akkus, Ladegerät und Koffer (18 V)", meta: "Keller › Regal 2 › Fach 3 › Kiste Werkzeug › Innenfach", code: "K7D2QX" },
  container: { word: "Container", name: "Kiste Weihnachtsdeko, Lichterketten und Christbaumschmuck", meta: "IKEA SAMLA 22 l, durchsichtig mit Deckel", code: "B4N9TW" },
  place: { word: "Place", name: "Regal 2, oberes Fach links neben der Heizungsanlage", meta: "Keller › Heizungsraum › Nordwand", code: "R2H6VC" },
};
export const KINDS = ["thing", "container", "place"];
const grouped = (c, sep) => `${c.slice(0, 3)}${sep}${c.slice(3)}`;

// width of a text in mm, a greedy line count for the headline layout (estimate: bold 0.57 em, regular 0.52 em per character)
const cw = (em, b) => em * (b ? 0.57 : 0.52);
const lineCount = (text, em, w, b, max) => { let lines = 1, cur = 0; for (const wd of text.split(" ")) { const len = wd.length * cw(em, b); const add = (cur ? cw(em, b) : 0) + len; if (cur && cur + add > w) { lines++; cur = len; } else cur += add; } return Math.min(lines, max); };

// ---------- drawing parts ----------
const txt = (s, { em, b = false, mono = false, lines = 1, al = "", col = "" } = {}) =>
  `<div class="t${mono ? " mono" : ""}" style="font-size:${S(em)};font-weight:${b ? 700 : 400};-webkit-line-clamp:${lines};${al ? `text-align:${al};` : ""}${col ? `color:${col};` : ""}">${s}</div>`;
const at = (x, y, w, h, html, extra = "", cls = "") => `<div class="a ${cls}" style="left:${S(x)};top:${S(y)};${w != null ? `width:${S(w)};` : ""}${h != null ? `height:${S(h)};` : ""}${extra}">${html}</div>`;
const col = (x, y, w, h, items, { just = "center", al = "left", gap = 0.5 } = {}) => at(x, y, w, h, items.join(""), `justify-content:${just};text-align:${al};gap:${S(gap)}`, "col");
const qrAt = (o, x, y, k) => at(x, y, o.qr.mm, o.qr.mm, qrSvg("kept:" + o.d[k].code, o.qr.n, o.qr.q));
const ICON = {
  container: '<rect x="3" y="8" width="18" height="12" fill="currentColor"/><rect x="1.5" y="3.5" width="21" height="5" fill="currentColor"/><rect x="9" y="11" width="6" height="2.4" fill="#fff"/>',
  place: '<path d="M12 1.5C7.4 1.5 4 5 4 9.4c0 5.8 8 13.1 8 13.1s8-7.3 8-13.1C20 5 16.6 1.5 12 1.5z" fill="currentColor"/><circle cx="12" cy="9.4" r="3" fill="#fff"/>',
  thing: '<path d="M12 1.5 21.5 7v10L12 22.5 2.5 17V7z" fill="currentColor"/><path d="M12 12 2.8 7M12 12l9.2-5M12 12v10.2" stroke="#fff" stroke-width="1.6" fill="none"/>',
};
const glyph = (k, mm, color = "#fff") => `<svg viewBox="0 0 24 24" style="width:${S(mm)};height:${S(mm)};color:${color}" aria-hidden="true">${ICON[k]}</svg>`;

// ---------- the designs: (kind, o) -> inner html, drawn in the printable box o.w × o.h ----------
// o: w h m gap qr d, f1 (code) f2 (name) f3 (meta), nl (name lines), sep (code separator), meta (kind -> text), tag.
const metaOf = (k, o) => o.d[k].meta;
export const DESIGN = {
  // (a) Kept's own: QR left, code bold, name, small path
  kept(k, o) {
    const d = o.d[k], y = (o.h - o.qr.mm) / 2, x = o.m + o.qr.mm + o.gap;
    const items = [txt(grouped(d.code, o.sep ?? "_"), { em: o.f1, b: true, mono: true }), txt(d.name, { em: o.f2, b: !!o.nameBold, lines: o.nl ?? 2 }), o.f3 ? txt(metaOf(k, o), { em: o.f3, lines: o.ml ?? 1 }) : ""].filter(Boolean);
    return qrAt(o, o.m, y, k) + col(x, o.m2 ?? o.m, o.w - x - o.m, o.h - 2 * (o.m2 ?? o.m), items, { gap: o.tg ?? 0.45 });
  },
  // (b) name first, QR on the right, path and code on the bottom line
  side(k, o) {
    const d = o.d[k], qx = o.w - o.m - o.qr.mm, tw = qx - o.gap - o.m;
    const bottom = `<div class="row2">${txt(metaOf(k, o), { em: o.f3, lines: 1 })}${txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true })}</div>`;
    return col(o.m, o.m2 ?? o.m, tw, o.h - 2 * (o.m2 ?? o.m), [txt(d.name, { em: o.f2, b: true, lines: o.nl ?? 2 }), bottom], { just: "space-between", gap: 0.4 }) + qrAt(o, qx, (o.h - o.qr.mm) / 2, k);
  },
  // (b) headline: the name across the full width, below it the QR with the code and the path (the label gets as long as it needs)
  headline(k, o) {
    const d = o.d[k], w = o.w - 2 * o.m, n = lineCount(d.name, o.f2, w, true, o.nl ?? 2), nh = n * o.f2 * 1.08, y = o.fixed ? o.h - o.m - o.qr.mm : o.m + nh + o.gap;
    const items = [txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true }), txt(metaOf(k, o), { em: o.f3, lines: 2 })];
    return at(o.m, o.m, w, nh, txt(d.name, { em: o.f2, b: true, lines: n })) + qrAt(o, o.m, y, k) + col(o.m + o.qr.mm + o.gap, y, o.w - 2 * o.m - o.qr.mm - o.gap, o.qr.mm, items, { gap: 0.5 });
  },
  headlineH(k, o) { // the height a headline label needs for this kind
    const d = o.d[k], n = lineCount(d.name, o.f2, o.w - 2 * o.m, true, o.nl ?? 2);
    return r2(o.m + n * o.f2 * 1.08 + o.gap + o.qr.mm + o.m);
  },
  // (b) portrait tower: QR on top, centred text below
  tower(k, o) {
    const d = o.d[k], x = o.m, w = o.w - 2 * o.m, qx = (o.w - o.qr.mm) / 2, ty = o.m + o.qr.mm + o.gap;
    return qrAt(o, qx, o.m, k) + col(x, ty, w, o.h - ty - o.m, [txt(d.name, { em: o.f2, b: true, lines: o.nl ?? 2, al: "center" }), txt(metaOf(k, o), { em: o.f3, lines: 1, al: "center" }), txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true, al: "center" })], { just: "flex-start", al: "center", gap: 0.7 });
  },
  // (b) kind bar: a black band with a kind symbol and the code, QR and name below it
  band(k, o) {
    const d = o.d[k], bh = o.bh, y = bh + (o.h - bh - o.qr.mm) / 2, x = o.m + o.qr.mm + o.gap;
    const bar = at(0, 0, o.w, bh, `${glyph(k, bh * 0.66)}${txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true, col: "#fff" })}`, `background:#1B1B1B;padding:0 ${S(o.m)};justify-content:space-between;align-items:center`, "bar");
    return bar + qrAt(o, o.m, y, k) + col(x, bh + o.m2, o.w - x - o.m, o.h - bh - 2 * o.m2, [txt(d.name, { em: o.f2, b: true, lines: o.nl ?? 2 }), txt(metaOf(k, o), { em: o.f3, lines: 1 })], { gap: 0.45 });
  },
  // QR and code only
  qrcode(k, o) {
    const d = o.d[k];
    return qrAt(o, o.m, (o.h - o.qr.mm) / 2, k) + col(o.m + o.qr.mm + o.gap, o.m2 ?? 0, o.w - o.m * 2 - o.qr.mm - o.gap, o.h - 2 * (o.m2 ?? 0), [txt(grouped(d.code, o.sep ?? "_"), { em: o.f1, b: true, mono: true }), o.f2 ? txt(d.name, { em: o.f2, lines: 1 }) : ""].filter(Boolean), { gap: 0.3 });
  },
  // no QR: name, path and code as text
  text(k, o) {
    const d = o.d[k];
    return col(o.m, o.m2 ?? 0, o.w - 2 * o.m, o.h - 2 * (o.m2 ?? 0), [txt(d.name, { em: o.f2, b: true, lines: o.nl ?? 1 }), o.f3 ? `<div class="row2">${txt(metaOf(k, o), { em: o.f3, lines: 1 })}${txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true })}</div>` : txt(grouped(d.code, o.sep ?? "-"), { em: o.f1, b: true, mono: true })], { just: "center", gap: 0.35 });
  },
  // one line on the narrowest tape: optional small QR, then "name  code"
  line(k, o) {
    const d = o.d[k], x = o.qr ? o.m + o.qr.mm + o.gap : o.m;
    return (o.qr ? qrAt(o, o.m, (o.h - o.qr.mm) / 2, k) : "") + col(x, 0, o.w - x - o.m, o.h, [`<div class="t line" style="font-size:${S(o.f2)};-webkit-line-clamp:1"><b>${d.name}</b> <span class="mono" style="font-size:${S(o.f1)}">${grouped(d.code, o.sep ?? "-")}</span></div>`], { just: "center" });
  },
  // what the app prints today (the approved container label of P4-6): name large, brand and model, "Kept <code>"
  today(k, o) {
    const d = o.d[k], y = (o.h - o.qr.mm) / 2, x = o.m + o.qr.mm + o.gap;
    return qrAt(o, o.m, y, k) + col(x, o.m, o.w - x - o.m, o.h - 2 * o.m, [txt(d.name, { em: o.f2, b: true, lines: 1 }), txt(d.meta, { em: o.f3, lines: 1 }), txt(`Kept ${grouped(d.code, "-")}`, { em: o.f1, lines: 1 })], { gap: 0.4 });
  },
};

// ---------- cards ----------
// c: id, medium (ql|pt|sheet), dpi, title, dir (a|b), orient (landscape|portrait), design, full {w,h}, print {x,y,w,h} (printable box inside the label,
// default all), qrTarget, qrN, qrQ, o {...design params}, em [all text sizes in mm], needs (what has to be built), note [..], infeasible, stack
const QLMIN = 6, PTMIN = 2;
export function prepare(c) {
  c.d = c.worst ? WORST : DATA;
  c.print = c.print ?? { x: 0, y: 0, w: c.full.w, h: c.full.h };
  c.qr = c.qrTarget ? qrFit(c.qrTarget, c.dpi, c.qrN ?? 29, c.qrQ ?? 2) : null;
  c.o = { ...c.o, w: c.print.w, h: c.print.h, qr: c.qr, d: c.d };
  return c;
}
export function qrVerdict(c) {
  if (!c.qr) return ["plain", "no QR code"];
  const m = c.qr.m;
  if (c.medium === "ql") return m >= QLMIN ? ["ok", `${m} dots per module, as the printed QL 62 presets`] : m >= 4 ? ["warn", `${m} dots per module, below the printed 6: needs a print test`] : ["bad", `${m} dots per module: not recommended`];
  if (c.medium === "pt") return m >= PTMIN ? ["ok", `${m} dots per module, as the printed 12 mm tape`] : ["warn", `${m} dot per module: marginal, never printed`];
  return m >= 5 ? ["ok", `${m} dots per module (calculated, 300 dpi)`] : m >= 4 ? ["warn", `${m} dots per module (calculated): print test advised`] : ["warn", `${m} dots per module (calculated): marginal, 600 dpi advised`];
}
export function textVerdict(c) {
  const mn = Math.min(...c.em);
  const pt = PT(mn);
  if (c.medium === "sheet") return [mn >= 2.4 ? "ok" : "warn", `smallest text ${mn} mm em (${pt} pt)`];
  return mn >= 2.5 ? ["ok", `smallest text ${mn} mm em (${pt} pt), at or above the printed minimum of 2.5 mm`] : ["warn", `smallest text ${mn} mm em (${pt} pt), below the printed 18 px (2.54 mm)`];
}

export function labelHtml(c, k) {
  const o = c.o;
  const p = c.print;
  let full = c.full, h = p.h;
  if (c.design === "headline" && c.var) { h = DESIGN.headlineH(k, o); full = { w: c.full.w, h }; }
  const inner = DESIGN[c.design](k, { ...o, h, fixed: !c.var });
  return `<div class="lb" style="width:${S(full.w)};height:${S(full.h)}">${at(p.x, p.y, p.w, h, inner, "outline:1px dashed #A9BEE6;outline-offset:-1px")}</div>`;
}
export function lengthOf(c, k) {
  if (c.design === "headline" && c.var) return DESIGN.headlineH(k, c.o);
  return null;
}

const dirBadge = (d) => (d === "a" ? `<span class="badge info">(a) Kept style</span>` : `<span class="badge plain">(b) Own design</span>`);
const orBadge = (o) => `<span class="badge plain">${o}</span>`;
const needBadge = (n) => `<span class="badge ${n.startsWith("line map") ? "ok" : "warn"}">${n}</span>`;
const vb = ([k, t]) => `<span class="v ${k}"><i></i>${t}</span>`;

export function cardHtml(c) {
  if (c.infeasible) return `<section class="card nope" id="${c.id}"><header><h3>${c.title}</h3><div class="bd"><span class="badge bad">Not possible</span>${c.size ? `<span class="badge plain">${c.size}</span>` : ""}</div></header><p>${c.infeasible}</p></section>`;
  const labs = KINDS.map((k) => {
    const len = lengthOf(c, k);
    return `<figure class="fig"><div class="lbwrap">${labelHtml(c, k)}</div><figcaption>${c.d[k].word}${len ? ` · ${len} mm long` : ""}</figcaption></figure>`;
  }).join("");
  const qv = qrVerdict(c), tv = textVerdict(c);
  const qrLine = c.qr ? `QR version ${c.qr.n === 29 ? "3 (29 modules, address up to 42 characters)" : "1 (21 modules, short code only)"} · box ${c.qr.mm} mm incl. ${c.qr.q} quiet-zone modules · module ${c.qr.modMm} mm` : "no QR code";
  return `<section class="card" id="${c.id}"><header><h3>${c.title}</h3><div class="bd">${dirBadge(c.dir)}${orBadge(c.orient)}<span class="badge plain">${c.size}</span>${needBadge(c.needs)}</div></header>
  <div class="cbody${c.stack ? " stack" : ""}"><div class="figs">${labs}</div>
  <dl class="spec"><dt>QR code</dt><dd>${qrLine}<br>${vb(qv)}</dd><dt>Text</dt><dd>${vb(tv)}</dd>${c.note.map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join("")}</dl></div></section>`;
}

export const LABEL_CSS = `
.lb{position:relative;background:#fff;color:#1B1B1B;flex:none;box-shadow:0 0 0 1px var(--line-strong),0 1px 4px rgba(0,0,0,.14);overflow:hidden;font-family:"Atkinson Hyperlegible",sans-serif;line-height:1.08}
.lb .a{position:absolute;overflow:hidden}.lb .col{display:flex;flex-direction:column}
.lb .t{display:-webkit-box;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.lb .t.line{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.lb .mono,.mono{font-family:"Atkinson Hyperlegible Mono",monospace;letter-spacing:.01em}.lb .mono{font-weight:600}
.lb .a svg{width:100%;height:100%;display:block}.lb .bar{display:flex;flex-direction:row}.lb .bar .t{white-space:nowrap}
.lb .row2{display:flex;justify-content:space-between;align-items:baseline;gap:${S(1.5)}}.lb .row2 .t{display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;min-width:0}
.fig{margin:0;display:flex;flex-direction:column;gap:6px}.fig figcaption{font-size:12px;color:var(--ink-3)}
.figs{display:flex;flex-wrap:wrap;gap:20px 28px;align-items:flex-end}.cbody.stack .figs{flex-direction:column;align-items:flex-start;gap:14px}
.lbwrap{display:inline-block;line-height:0}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--r-2);padding:16px 18px;display:flex;flex-direction:column;gap:14px}
.card header{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 16px;align-items:center}.card h3{font-size:16px;margin:0}
.bd{display:flex;flex-wrap:wrap;gap:6px}
.cbody{display:flex;flex-wrap:wrap;gap:16px 36px;align-items:flex-start}.cbody.stack{flex-wrap:nowrap}.cbody.stack .spec{flex:1;min-width:320px}
.spec{display:grid;grid-template-columns:7.5rem minmax(0,1fr);gap:6px 14px;font-size:13px;margin:0;color:var(--ink-2);min-width:280px;flex:1}
.spec dt{color:var(--ink-3);font-weight:700}.spec dd{margin:0}
.v{display:inline-flex;align-items:baseline;gap:6px}.v i{width:8px;height:8px;border-radius:50%;background:var(--ink-3);flex:none;transform:translateY(0)}
.v.ok i{background:var(--ok)}.v.warn i{background:var(--warn)}.v.bad i{background:var(--bad)}
.card.nope{background:repeating-linear-gradient(135deg,var(--surface) 0 10px,var(--sunken) 10px 20px);border-style:dashed}.card.nope p{margin:0;font-size:13px;color:var(--ink-2);max-width:70ch}
.sec{display:flex;flex-direction:column;gap:16px}.sec>h2{margin:8px 0 0}
.scalebar{display:flex;align-items:center;gap:12px;font-size:13px;color:var(--ink-2)}.scalebar i{display:block;height:6px;border:1px solid var(--ink-2);border-top:0}
.pg{padding:24px 24px 48px;max-width:1280px;margin:0 auto;display:flex;flex-direction:column;gap:20px}
table.mx{border-collapse:collapse;width:100%;font-size:13px}.mx th,.mx td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}.mx th{color:var(--ink-3);font-size:12px}
.mx tr.grp td{background:var(--sunken);font-weight:700}
`;

// ---------- stacked arrangement (the addendum of Task 1): QR above or below the rest, length follows the content ----------
// The label is laid out as a normal column (not absolute boxes) so its length is whatever the content needs; the page measures it.
// c.stk: kept | name | band | tower. c.o: m (side margin) mt (top and bottom margin) gap tg (gap between text blocks) f1 f2 f3 nl ml bh.
const qrBox = (c, k, extra = "") => `<div class="qr" style="width:${S(c.qr.mm)};height:${S(c.qr.mm)};${extra}">${qrSvg("kept:" + c.d[k].code, c.qr.n, c.qr.q)}</div>`;
const blk = (html, mt) => `<div style="margin-top:${S(mt)}">${html}</div>`;
export function stackedHtml(c, k) {
  const o = c.o, d = c.d[k], p = c.print, ctr = c.stk === "tower", al = ctr ? "center" : "";
  const code = grouped(d.code, "-"); // ASCII hyphen: the QL fonts have no glyph for U+2011 (spec 6)
  const T = (s, em, b, lines) => txt(s, { em, b, lines, al });
  const codeT = txt(code, { em: o.f1, b: true, mono: true, al });
  const pathT = T(d.meta, o.f3, false, o.ml ?? 1);
  const q = qrBox(c, k, ctr ? "margin-left:auto;margin-right:auto" : "");
  let head = "", body = "";
  if (c.stk === "kept") body = q + blk(codeT, o.gap) + blk(T(d.name, o.f2, false, o.nl), o.tg) + blk(pathT, o.tg);
  else if (c.stk === "name") body = T(d.name, o.f2, true, o.nl) + blk(q, o.gap) + blk(codeT, o.gap) + blk(pathT, o.tg);
  else if (c.stk === "band") {
    head = `<div class="bar" style="height:${S(o.bh)};padding:0 ${S(o.m)};background:#1B1B1B;align-items:center;justify-content:space-between">${glyph(k, o.bh * 0.66)}${txt(code, { em: o.f1, b: true, mono: true, col: "#fff" })}</div>`;
    body = q + blk(T(d.name, o.f2, true, o.nl), o.gap) + blk(pathT, o.tg);
  } else body = q + blk(T(d.name, o.f2, true, o.nl), o.gap) + blk(pathT, o.tg) + blk(codeT, o.gap);
  return `<div class="lb flow" style="width:${S(c.full.w)}"><div class="pa" style="margin-left:${S(p.x)};width:${S(p.w)}">${head}<div style="padding:${S(o.mt)} ${S(o.m)}">${body}</div></div></div>`;
}
export function stkGroup(c, extra = []) {
  const figs = KINDS.map((k) => `<figure class="fig"><div class="lbwrap">${stackedHtml(c, k)}</div><figcaption>${c.d[k].word} · <span data-len>…</span> mm long</figcaption></figure>`).join("");
  const qv = qrVerdict(c), tv = textVerdict(c);
  return `<div class="grp2"><h4>${c.gtitle} <span class="muted small">${c.gsub}</span></h4><div class="figs">${figs}</div><p class="gv">${vb(["info", `QR ${c.qr.m} dots per module, box ${c.qr.mm} mm`])}${vb(tv)}${extra.map(vb).join("")}</p></div>`;
}
export function stkCard(c) {
  return `<section class="card" id="${c.id}"><header><h3>${c.title}</h3><div class="bd"><span class="badge info">Calculated</span><span class="badge warn">Proposal, spec 16</span></div></header>${c.groups}<dl class="spec" style="grid-template-columns:9rem minmax(0,1fr)">${c.note.map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join("")}</dl></section>`;
}

// A sheet cell with the content turned by 90 degrees: the variant is drawn for the swapped canvas (h wide, w high) and rotated into the cell.
export function turnedHtml(c, k) {
  const { w, h } = c.cell, cwid = h, chei = w;
  const inner = DESIGN[c.design](k, { ...c.o, w: cwid, h: chei, fixed: true });
  return `<div class="lb" style="width:${S(w)};height:${S(h)}"><div class="a" style="left:${S((w - cwid) / 2)};top:${S((h - chei) / 2)};width:${S(cwid)};height:${S(chei)};transform:rotate(90deg);outline:1px dashed #A9BEE6;outline-offset:-1px">${inner}</div></div>`;
}
export function plainCell(c, k) { return labelHtml(c, k); }

// The direction control as the inbox select would draw it. opts: [{label, sub, state: on|off|dis}]
export function dirControl({ medium, opts, resolved, reason }) {
  return `<div class="dc"><div class="dch">${medium}</div><div class="seg" role="radiogroup" aria-label="Direction">${opts.map((o) => `<div class="o ${o.state}" role="radio" aria-checked="${o.state === "on"}"${o.state === "dis" ? ' aria-disabled="true"' : ""}><b>${o.label}</b><small>${o.sub}${o.state === "dis" ? " · not available" : ""}</small></div>`).join("")}</div>${reason ? `<p class="why"><span aria-hidden="true">&#9888;</span><span>${reason}</span></p>` : ""}<p class="res"><span class="faint">Drawn as</span> ${resolved}</p></div>`;
}
export const STK_CSS = `
.lb.flow{height:auto;overflow:hidden}.lb .pa{outline:1px dashed #A9BEE6;outline-offset:-1px}.lb .qr svg{width:100%;height:100%;display:block}.lb .qr{flex:none}
.lb .bar{display:flex}.grp2{display:flex;flex-direction:column;gap:10px}.grp2 h4{font-size:14px;margin:0}.gv{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:13px;margin:0;color:var(--ink-2)}
.grows{display:flex;flex-wrap:wrap;gap:24px 48px;align-items:flex-start}
.dc{display:flex;flex-direction:column;gap:8px;width:min(100%,430px)}.dch{font-weight:700;font-size:13px}
.seg{display:flex;border:1px solid var(--line-strong);border-radius:var(--r-2);overflow:hidden;background:var(--surface)}
.seg .o{flex:1;min-height:48px;padding:6px 10px;display:flex;flex-direction:column;justify-content:center;border-left:1px solid var(--line)}.seg .o:first-child{border-left:0}
.seg .o b{font-size:14px}.seg .o small{font-size:12px;color:var(--ink-3)}
.seg .o.on{background:var(--accent-soft);box-shadow:inset 0 0 0 2px var(--accent)}.seg .o.dis{background:var(--sunken);color:var(--ink-3);cursor:not-allowed}.seg .o.dis b{text-decoration:line-through;text-decoration-thickness:1px}
.dc .why{margin:0;font-size:13px;color:var(--ink-2);display:flex;gap:8px}.dc .res{margin:0;font-size:13px}
`;
