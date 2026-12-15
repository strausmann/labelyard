// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

// Pieces shared by the P4 mockups (integration layer). "Now" in every P4 page is Sun 13 Dec 2026, 14:10.
// All items, people and addresses are invented. Pictures are drawn demo pictures, never real photos or avatars.
import { badge, btn, icon, note } from "./lib.mjs";
import { P3CSS, app, ic, qr, views } from "./p3lib.mjs";

export { app, ic, icon, badge, btn, note, qr, views };

// ---------- demo pictures: what the hub image proxy would return. Fixed colours, as a photo has its own. ----------
const PIC = {
  laptop: '<rect x="11" y="15" width="34" height="22" rx="2" fill="#5A564E"/><rect x="13.5" y="17.5" width="29" height="17" rx="1" fill="#C9D3E6"/><path d="M6 40h44l-3 4H9z" fill="#8C877B"/>',
  monitor: '<rect x="9" y="11" width="38" height="25" rx="2" fill="#5A564E"/><rect x="11.5" y="13.5" width="33" height="20" rx="1" fill="#B9C9DE"/><path d="M24 36h8v6h5v3H19v-3h5z" fill="#8C877B"/>',
  dock: '<rect x="8" y="26" width="40" height="14" rx="3" fill="#5A564E"/><rect x="12" y="31" width="6" height="3" fill="#C9C4B8"/><rect x="21" y="31" width="6" height="3" fill="#C9C4B8"/><circle cx="41" cy="33" r="2" fill="#C9C4B8"/>',
  router: '<rect x="9" y="30" width="38" height="11" rx="2" fill="#5A564E"/><path d="M16 30 12 17M40 30l4-13" stroke="#5A564E" stroke-width="2.5" stroke-linecap="round"/><circle cx="17" cy="35.5" r="1.4" fill="#7FD39F"/><circle cx="22" cy="35.5" r="1.4" fill="#7FD39F"/>',
  cable: '<path d="M10 40c12 0 6-22 18-22s6 22 18 22" fill="none" stroke="#2D9C9A" stroke-width="3.5" stroke-linecap="round"/><rect x="6" y="37" width="8" height="6" rx="1" fill="#5A564E"/><rect x="42" y="37" width="8" height="6" rx="1" fill="#5A564E"/>',
  box: '<path d="M10 20h36v22H10z" fill="#2D9C9A"/><path d="M8 16h40v6H8z" fill="#217877"/><rect x="22" y="26" width="12" height="4" rx="2" fill="#0F4D4C"/>',
  milk: '<path d="M20 12h16v6l4 6v22H16V24l4-6z" fill="#F2EFE6"/><rect x="16" y="28" width="24" height="10" fill="#7FA6D6"/><rect x="21" y="9" width="14" height="4" fill="#B8771A"/>',
  towel: '<rect x="12" y="14" width="32" height="28" rx="2" fill="#2D9C9A"/><path d="M12 22h32M12 30h32" stroke="#E6F2F1" stroke-width="2"/>',
  doc: '<path d="M16 9h17l8 8v30H16z" fill="#FDFCF9" stroke="#8C877B" stroke-width="1.5"/><path d="M33 9v8h8M21 25h15M21 31h15M21 37h9" stroke="#8C877B" stroke-width="1.8" fill="none"/>',
  jar: '<rect x="17" y="12" width="22" height="5" rx="1.5" fill="#8C877B"/><rect x="15" y="17" width="26" height="28" rx="4" fill="#D9C79C"/><rect x="20" y="26" width="16" height="9" fill="#FDFCF9"/>',
  drawer: '<rect x="9" y="14" width="38" height="28" rx="2" fill="#B58A5B"/><rect x="13" y="19" width="30" height="8" fill="#9C7449"/><rect x="13" y="30" width="30" height="8" fill="#9C7449"/><rect x="24" y="22" width="8" height="2" fill="#E5D3B5"/><rect x="24" y="33" width="8" height="2" fill="#E5D3B5"/>',
};
export function pic(kind, s = 56, { color = "" } = {}) {
  const body = kind === "spool" ? `<circle cx="28" cy="28" r="17" fill="${color}"/><circle cx="28" cy="28" r="6" fill="#E9E5DB"/><circle cx="28" cy="28" r="17" fill="none" stroke="#00000022" stroke-width="2"/>` : PIC[kind];
  return `<span class="pic" style="width:${s}px;height:${s}px"><svg viewBox="0 0 56 56" width="${s}" height="${s}" role="img" aria-label="Image from the integration">${body}</svg></span>`;
}
/** No image from the integration: a calm placeholder with the integration's own icon. */
export const noPic = (s = 56, ico = "image", label = "No image") => `<span class="pic none" style="width:${s}px;height:${s}px" role="img" aria-label="${label}">${ic("image", Math.round(s / 2.4))}</span>`;

// ---------- the five integrations ----------
export const INTEG = {
  snipeit: { name: "Snipe-IT", icon: "asset" },
  grocy: { name: "Grocy", icon: "cart" },
  spoolman: { name: "Spoolman", icon: "tray" },
  kept: { name: "Kept", icon: "archive" },
  paperless: { name: "Paperless", icon: "document" },
};
export const kindBadge = (t) => `<span class="badge plain">${t}</span>`;
export const statusBadge = (t) => badge(t, t === "Deployed" ? "info" : t === "Ready to deploy" ? "ok" : "warn", t === "Out for repair" ? "warn" : "");

/** The search input. `kb` marks it as the focused field for the on-screen-keyboard shot. */
export function searchInput(value, { ph = "Search or enter an ID", focus = true, kb = false, busy = false, clear = true } = {}) {
  return `<div class="sfield${focus ? " is-focus" : ""}"${kb ? " data-kbfocus" : ""} role="search"><span class="sic">${icon("search", 20)}</span><span class="${value ? "" : "faint"} sval">${value || ph}${focus ? '<i class="caret"></i>' : ""}</span>${busy ? `<span class="spin" aria-label="Searching">${ic("refresh", 18)}</span>` : ""}${value && clear ? `<span class="sclear" aria-label="Clear">${icon("close", 18)}</span>` : ""}</div>`;
}

/** One search hit. `facts` is the decision line, `extra` a second line (badges, location). `active` = the option the arrow keys are on. */
export function hit({ thumb, title, kind, facts = "", extra = "", active = false, de = false, compact = false, exact = false }) {
  const add = `<a class="btn sm only-wide" href="#">${icon("cart", 16)}${de ? "In den Warenkorb" : "Add to cart"}</a><a class="ext only-narrow" href="#" aria-label="${de ? "In den Warenkorb" : "Add to cart"}">${icon("cart", 22)}</a>`;
  return `<li class="hit${active ? " active" : ""}${compact ? " compact" : ""}"><span class="hthumb">${thumb}</span><span class="hmain"><span class="htitle"><b class="wrap">${title}</b>${exact ? badge(de ? "Genauer Treffer" : "Exact match", "ok", "check") : ""}${kind ? kindBadge(kind) : ""}</span>${facts ? `<span class="hfacts">${facts}</span>` : ""}${extra ? `<span class="hextra">${extra}</span>` : ""}</span><span class="hact">${add}</span></li>`;
}

/** The demo hits for "dell" in Snipe-IT. */
export const DELL = (de = false) => [
  { thumb: pic("laptop"), title: "Laptop, 14 in", kind: de ? "Gerät" : "Asset", facts: `<code>AT-0107</code> · Dell Latitude 5440 · SN 7XK2Q93`, extra: `${statusBadge("Deployed")}<span class="muted">${de ? "Büro · Platz 4" : "Office · Desk 4"}</span>`, active: true },
  { thumb: pic("monitor"), title: "Monitor, 27 in", kind: de ? "Gerät" : "Asset", facts: `<code>AT-0113</code> · Dell U2723QE · SN 4C8N1L5`, extra: `${statusBadge("Ready to deploy")}<span class="muted">${de ? "Lager" : "Storage room"}</span>` },
  { thumb: pic("dock"), title: "Docking station", kind: de ? "Gerät" : "Asset", facts: `<code>AT-0121</code> · Dell WD22TB4 · SN 9PM3T02`, extra: `${statusBadge("Deployed")}<span class="muted">${de ? "Büro · Platz 4" : "Office · Desk 4"}</span>` },
  { thumb: noPic(56), title: "Laptop, 14 in (spare)", kind: de ? "Gerät" : "Asset", facts: `<code>AT-0126</code> · Dell Latitude 7440 · SN 2D6V8H7`, extra: `${statusBadge("Out for repair")}<span class="muted">${de ? "Werkstatt" : "Repair shelf"}</span>` },
  { thumb: pic("drawer"), title: "SH-B02 — Dell spare parts", kind: de ? "Standort" : "Location", facts: `${de ? "Büro › Regal B · 14 Geräte" : "Office › Shelf B · 14 assets"}`, extra: "" },
];

export const P4CSS = P3CSS + `
.pic{display:inline-flex;align-items:center;justify-content:center;flex:none;border-radius:var(--r-2);background:#E9E5DB;border:1px solid var(--line);overflow:hidden}
.pic.none{background:var(--sunken);color:var(--ink-3);border-style:dashed;border-color:var(--line-strong)}
.sfield{display:flex;align-items:center;gap:10px;min-height:52px;padding:0 8px 0 14px;border:1px solid var(--line-strong);border-radius:var(--r-2);background:var(--surface);font-size:16px}
.sfield .sic{color:var(--ink-2);display:flex}.sfield .sval{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sfield .sclear{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;color:var(--ink-2)}
.sfield .spin{display:flex;color:var(--ink-3)}
.hits{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:var(--r-3);background:var(--surface);overflow:hidden}
.hit{display:grid;grid-template-columns:56px minmax(0,1fr) auto;gap:12px;align-items:center;padding:10px 12px;border-bottom:1px solid var(--line);min-height:76px}
.hit:last-child{border-bottom:0}
.hit.active{background:color-mix(in srgb,var(--info-soft) 55%,var(--surface));box-shadow:inset 3px 0 0 var(--link)}
.hit.compact{grid-template-columns:44px minmax(0,1fr) auto;min-height:64px;padding:8px 12px}
.hit .pic{width:44px!important;height:44px!important}.hit:not(.compact) .pic{width:56px!important;height:56px!important}
.hit .pic svg{width:100%;height:100%}
.hmain{display:flex;flex-direction:column;gap:2px;min-width:0}
.htitle{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
.hfacts{font-size:13px;color:var(--ink-2);overflow-wrap:anywhere}
.hfacts code{color:var(--ink)}
.hextra{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;font-size:13px}
@media(max-width:639px){.hit{grid-template-columns:56px minmax(0,1fr) 44px;gap:10px;padding:10px 4px 10px 10px}.hit.compact{grid-template-columns:44px minmax(0,1fr) 44px}}
.ghead{display:flex;align-items:center;gap:10px;padding:10px 12px;background:var(--sunken);border-bottom:1px solid var(--line);font-weight:700}
.ghead .gic{display:flex;color:var(--ink-2)}.ghead .cnt{margin-left:auto;font-weight:400;color:var(--ink-2);font-size:13px}
.group{border:1px solid var(--line);border-radius:var(--r-3);background:var(--surface);overflow:hidden}
.group .hits{border:0;border-radius:0}
.calm{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:12px;font-size:13px;color:var(--ink-2)}
.calm svg{flex:none;color:var(--ink-3)}
.skel{display:block;height:12px;border-radius:6px;background:var(--sunken)}
.hit.skeleton .pic{background:var(--sunken);border-color:transparent}
.hintline{font-size:13px;color:var(--ink-2);display:flex;flex-wrap:wrap;gap:4px 14px}
kbd{padding:1px 6px;border:1px solid var(--line-strong);border-radius:5px;background:var(--surface);font-size:12px}
.sdlg{width:min(720px,100%)}
.sdlg>.body{padding-top:0}
.sdlg header{display:flex;flex-direction:column;gap:12px}
.sdlg footer{justify-content:space-between;align-items:center}
.sdlg .sfield{border-color:var(--link);box-shadow:0 0 0 1px var(--link)}
@media(max-width:639px){.sdlg.fullsheet{min-height:calc(100dvh - 16px)}}
.kvx{display:grid;grid-template-columns:10rem minmax(0,1fr);gap:0;font-size:15px}
.kvx dt,.kvx dd{margin:0;padding:9px 0;border-bottom:1px solid var(--line);min-width:0;overflow-wrap:anywhere}
.kvx dt{color:var(--ink-2);font-size:13px;padding-top:11px}
.kvx dt:last-of-type,.kvx dd:last-of-type{border-bottom:0}
@media(max-width:639px){.kvx{grid-template-columns:7.5rem minmax(0,1fr)}}
.hidden-val{display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap}
.hidden-val .dots{letter-spacing:.15em;color:var(--ink-3)}
.sw3{display:flex;align-items:flex-start;gap:12px}.sw3 .sw2{margin-top:-6px}
.itemhead{display:flex;align-items:center;gap:16px}
.itemhead .pic{width:72px!important;height:72px!important}
.idgrid{display:grid;gap:16px;grid-template-columns:minmax(0,1fr) 22rem;grid-template-areas:"prev print" "det print";align-items:start}
.idgrid .a-prev{grid-area:prev}.idgrid .a-det{grid-area:det}.idgrid .a-print{grid-area:print}
@media(max-width:1023px){.idgrid{grid-template-columns:minmax(0,1fr);grid-template-areas:"prev" "print" "det"}}
.arow{display:grid;grid-template-columns:44px 44px minmax(0,1fr) auto;gap:4px 12px;align-items:center;padding:8px 12px 8px 4px;border-bottom:1px solid var(--line);min-height:64px}
.arow:last-child{border-bottom:0}.arow.sel{background:color-mix(in srgb,var(--info-soft) 55%,var(--surface))}
.arow .pic{width:44px!important;height:44px!important}.arow .pic svg{width:100%;height:100%}
.arow .info{display:flex;flex-direction:column;min-width:0}.arow .info b{overflow-wrap:anywhere}.arow .info span{font-size:13px;color:var(--ink-2)}
@media(max-width:639px){.arow{grid-template-columns:44px 44px minmax(0,1fr)}.arow .st{grid-column:3;justify-self:start}}
.loc-name{font-family:"Atkinson Hyperlegible Mono",monospace;font-weight:600}
.truelabel{position:relative;display:inline-flex;align-items:center;gap:calc(var(--u) * 1.5);background:#fff;color:#1B1B1B;border:1px solid var(--line-strong);padding:0 calc(var(--u) * 1.2)}
.dim{position:relative;font-size:12px;color:var(--ink-2);display:flex;align-items:center;gap:6px}
.dim i{flex:1;height:0;border-top:1px solid var(--ink-3);position:relative}
.dim i::before,.dim i::after{content:"";position:absolute;top:-4px;height:8px;border-left:1px solid var(--ink-3)}.dim i::before{left:0}.dim i::after{right:0}
.dimv{display:flex;flex-direction:column;align-items:center;gap:6px;font-size:12px;color:var(--ink-2);white-space:nowrap}.dimv span{writing-mode:vertical-rl;transform:rotate(180deg)}
.dimv i{flex:1;width:0;border-left:1px solid var(--ink-3)}
.tiles3{display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr))}
@media(max-width:639px){.tiles3{grid-template-columns:minmax(0,1fr)}}
.tile.big .n{font-size:32px}
.numline{display:flex;height:28px;border-radius:var(--r-1);overflow:hidden;border:1px solid var(--line-strong);background:var(--surface)}
.numline span{display:block;height:100%}
.nl-as{background:var(--link)}.nl-pr{background:repeating-linear-gradient(135deg,var(--info-soft) 0 5px,var(--surface) 5px 10px);box-shadow:inset 0 0 0 1px var(--link)}
.nl-fr{background:var(--surface);border-left:2px solid var(--ok);border-right:2px solid var(--ok);width:3px!important}.nl-lo{background:var(--ink)}
.lg2{display:inline-flex;align-items:center;gap:6px;font-size:13px}.lg2 i{width:14px;height:14px;border-radius:3px;border:1px solid var(--line-strong);display:inline-block}
.seqtext{font-size:22px;font-weight:700;line-height:1.35;font-family:"Atkinson Hyperlegible Mono",monospace;overflow-wrap:anywhere}
.seqtext .gap{color:var(--ok)}.seqtext .then{font-family:"Atkinson Hyperlegible",sans-serif;font-weight:400;color:var(--ink-2);font-size:15px}
@media(max-width:639px){.seqtext{font-size:18px}}
.asnsheet{margin:0;display:flex;flex-direction:column;gap:8px;max-width:20rem}
.asnsheet .grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:1px;aspect-ratio:210/297;padding:4.5% 4.1% 4.5% 4.1%;background:var(--paper-sheet);border:1px solid var(--line-strong);border-radius:4px;box-shadow:0 1px 3px rgba(0,0,0,.18);grid-template-rows:repeat(27,minmax(0,1fr))}
.asnsheet .c{border-radius:1px;border:1px solid #E1DCCF;min-width:0}
.asnsheet .c.u{background:#D5CFC1;border-color:#C5BEAE}.asnsheet .c.n{background:#3F73EC;border-color:#2F57B3}.asnsheet .c.h{outline:2px solid #D4912A;outline-offset:0;background:#3F73EC;z-index:2}
.asnsheet figcaption{display:flex;flex-wrap:wrap;gap:4px 10px;font-size:13px;color:var(--ink-2);align-items:center}
.asnsheet .lgi{display:inline-block;width:12px;height:12px;border-radius:2px;border:1px solid #C5BEAE;background:#fff;vertical-align:-1px;margin-right:4px}
.asnsheet .lgi.u{background:#D5CFC1}.asnsheet .lgi.n{background:#3F73EC;border-color:#2F57B3}
.rad{display:flex;gap:12px;align-items:flex-start;padding:12px;border:1px solid var(--line-strong);border-radius:var(--r-2);background:var(--surface);min-height:44px}
.rad.on{border-color:var(--link);box-shadow:inset 0 0 0 1px var(--link);background:color-mix(in srgb,var(--info-soft) 40%,var(--surface))}
.rad .dot{width:22px;height:22px;border-radius:50%;border:2px solid var(--line-strong);flex:none;display:flex;align-items:center;justify-content:center;margin-top:1px}
.rad.on .dot{border-color:var(--link)}.rad.on .dot::after{content:"";width:10px;height:10px;border-radius:50%;background:var(--link)}
.rad .t{display:flex;flex-direction:column;gap:2px;min-width:0}
.jobsplit{display:grid;gap:24px;grid-template-columns:minmax(0,1fr) 24rem;align-items:start}
@media(max-width:1023px){.jobsplit{grid-template-columns:minmax(0,1fr)}}
.stalecard{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 12px;align-items:center}
html.kbd .ph-open,html.kbd .hint,html.kbd .mock-notes{display:none}
.sdlg .row .sfield{flex:1;min-width:0}
html.shot:not(.kbd) .sdlg{max-height:none!important}
html.kbd .scrim{position:fixed!important;inset:0!important;padding:8px!important;align-items:flex-start!important}
html.kbd .sdlg{max-height:calc(var(--vvh,500px) - 16px)!important;min-height:0!important}
html.kbd body{overflow:hidden;height:var(--vvh,500px)}
.actrow{display:flex;gap:8px;flex-wrap:wrap}
`;

/** The Settings-style crumbs for a work page of an integration. */
export const crumbsP4 = (...parts) => `<nav class="crumbs" aria-label="Breadcrumb">${parts.map((p, i) => (i === parts.length - 1 ? `<span aria-current="page">${p}</span>` : `<a href="#">${p}</a><span class="sep" aria-hidden="true">›</span>`)).join("")}</nav>`;

/** Integration page head: name, state, link to the app itself. */
export const pageHeadP4 = (name, state = ["Connected", "ok", "check"]) =>
  `<header class="row between wrap-row g16"><div class="row g12 wrap-row"><h1 class="title">${name}</h1>${badge(state[0], state[1], state[2])}</div><span class="ph-open">${btn(`Open ${name}`, "", "link")}</span></header>`;

// ---------- the 7 × 27 sheet map of L4731REV (189 labels). u = used, n = new in this job, h = highlighted ----------
export function asnSheet({ used = [], fresh = [], hl = 0, sheet = "New sheet", cap = "" } = {}) {
  const cells = [];
  for (let n = 1; n <= 189; n++) {
    const cls = hl === n ? "h" : fresh.includes(n) ? "n" : used.includes(n) ? "u" : "";
    cells.push(`<i class="c ${cls}"></i>`);
  }
  const used0 = used.length, nw = fresh.length;
  return `<figure class="asnsheet" role="img" aria-label="${sheet}: ${used0} cells used, ${nw} new labels, ${189 - used0 - nw} free"><div class="row between small" style="padding:0 2px"><b>${sheet}</b><span class="muted">7 × 27 cells</span></div><div class="grid">${cells.join("")}</div>
  <figcaption><span><i class="lgi u"></i>Used ${used0}</span><span><i class="lgi n"></i>This job ${nw}</span><span><i class="lgi"></i>Free ${189 - used0 - nw}</span>${cap}</figcaption></figure>`;
}
export const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
