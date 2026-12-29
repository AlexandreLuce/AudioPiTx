/* ---------- Égaliseur : modèle (mêmes bornes et formules que audiopitx-engine) ---------- */
const KILL_DB = -40;
const BANDS = [
  {i: 1, name: "Graves", color: "#fbbf24", fmin: 20, fmax: 2000, side: "ls", f: 100, q: 0.71, shelf: 1},
  {i: 2, name: "Bas-médium", color: "#a3e635", fmin: 40, fmax: 8000, f: 400, q: 1},
  {i: 3, name: "Haut-médium", color: "#2dd4bf", fmin: 200, fmax: 16000, f: 2500, q: 1},
  {i: 4, name: "Aigus", color: "#38bdf8", fmin: 1000, fmax: 20000, side: "hs", f: 8000, q: 0.71, shelf: 1},
];
const EQDEF = {eq_on: 0, bypass: 0, gain: 0, in_gain: 0};   // eq_on : plugin « Égaliseur paramétrique » activé
for (const b of BANDS) {
  const p = b.p = `b${b.i}_`;
  Object.assign(EQDEF, {[p + "gain"]: 0, [p + "freq"]: b.f, [p + "q"]: b.q, [p + "kill"]: 0, [p + "byp"]: 0});
  if (b.side) EQDEF[p + "shelf"] = b.shelf;
}
const GEQ = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
const GEQ_COL = ["#fbbf24", "#f59e0b", "#a3e635", "#4ade80", "#2dd4bf", "#22d3ee", "#38bdf8", "#60a5fa", "#818cf8", "#a78bfa"];
EQDEF.geq_on = 0;                           // plugin « Égaliseur 10 bandes » activé (jamais envoyé par la page)
EQDEF.geq_bypass = 0;
GEQ.forEach((f, i) => EQDEF[`geq_${i + 1}`] = 0);
Object.assign(EQDEF, {flt_on: 0, flt_bypass: 1, flt_type: 0, flt_slope: 0, flt_freq: 1000, flt_res: 25, flt_gain: 0, flt_kill: 0,
  flt2_bypass: 1, flt2_type: 1, flt2_slope: 0, flt2_freq: 150, flt2_res: 25, flt2_gain: 0, flt2_kill: 0});   // filtre résonant double (plugin)
Object.assign(EQDEF, {fx_on: 0, fx_bypass: 1, echo_level: 20, echo_time: 350, echo_fb: 30, echo_tone: 6000, echo_ping: 0,
  rev_level: 25, rev_size: 60, rev_time: 2, rev_damp: 40, rev_pre: 20});       // écho et réverbération (plugin)
Object.assign(EQDEF, {dly_on: 0, dly_bypass: 1, dly_mode: 0, dly_time: 350, dly_fb: 35, dly_mix: 30, dly_tone: 4500,
  dly_low: 80, dly_drive: 20, dly_mod: 20});                                   // délai analogique (plugin)
Object.assign(EQDEF, {sir_on: 0, sir_wave: 2, sir_pitch: 600, sir_lfo: 1, sir_rate: 4, sir_depth: 5, sir_sweep: -12,
  sir_attack: 5, sir_release: 600, sir_tone: 6000, sir_level: -18});           // sirène dub (plugin)
Object.assign(EQDEF, {chp_wave: 2, chp_pitch: 880, chp_slide: 0, chp_seq: 1, chp_rate: 14, chp_len: 450, chp_hold: 15,
  chp_level: -18, chp_sel: 1});                                                // son 8 bits en cours (même plugin)
EQDEF.lim_on = 0;                           // limiteur de sortie (moteur 2.11)
// mixage (plugin) : voies (faders en dB, départs en %), retours, routage (réglages du plugin) ; moteur 2.12
Object.assign(EQDEF, {mix_on: 0, mix_bypass: 1, mix_flt_pos: 0});
for (const c of ["in", "sir"]) for (const k of ["level", "mute", "pre", "flt", "dly", "echo", "rev"]) EQDEF[`mix_${c}_${k}`] = 0;
Object.assign(EQDEF, {mix_sir_echo: 50, mix_sir_rev: 30});
["flt", "dly", "echo", "rev"].forEach((a, i, l) => { for (const k of ["ret", "mute", ...l.slice(i + 1)]) EQDEF[`mix_${a}_${k}`] = 0; });
const isFlag = k => ["eq_on", "bypass", "geq_bypass", "geq_on", "flt_on", "flt_bypass", "flt_slope", "flt2_bypass", "flt2_slope", "fx_on", "fx_bypass",
  "echo_ping", "dly_on", "dly_bypass", "sir_on", "lim_on"].includes(k)
  || /_(kill|byp|shelf)$/.test(k) || /^mix_(on|bypass|\w+_mute|(in|sir)_pre|(flt|dly|echo)_(dly|echo|rev))$/.test(k);
const FU = [{n: 1, p: "flt_"}, {n: 2, p: "flt2_"}];           // les deux filtres résonants
const fltOn = () => !!EQ.flt_on && (!EQ.flt_bypass || !EQ.flt2_bypass);   // un filtre agit sur le son
const fxOn = () => !!EQ.fx_on && !EQ.fx_bypass && (EQ.echo_level > 0 || EQ.rev_level > 0);   // un effet reçoit du son
const fxTrail = () => !!EQ.fx_on && !!LV && Array.isArray(LV.fx) && !!(LV.fx[0] || LV.fx[1]);   // moteur 2.3 : effet en calcul
const dlyOn = () => !!EQ.dly_on && !EQ.dly_bypass && EQ.dly_mix > 0;     // le délai agit sur le son
const dlyTrail = () => !!EQ.dly_on && !!LV && !!LV.dly;                       // moteur 2.6 : délai en calcul
const mixOn = () => !!EQ.mix_on && !EQ.mix_bypass;                       // le mixage remplace les effets en série
const geqOn = () => !!EQ.geq_on && !EQ.geq_bypass && GEQ.some((f, i) => EQ[`geq_${i + 1}`]);   // agit réellement sur le son
let EQ = {...EQDEF}, FS = 96000, eqTouched = -1e9, dragging = false;

const isShelf = b => !!(b.side && EQ[b.p + "shelf"]);
const bType = b => isShelf(b) ? b.side : "pk";
const bGain = b => EQ[b.p + "byp"] ? 0 : EQ[b.p + "kill"] ? KILL_DB : EQ[b.p + "gain"];   // gain réellement appliqué
const qMax = b => isShelf(b) ? 2 : 5;

// Gain d'une bande à la fréquence f, dB : courbe du filtre analogique (cloche ou plateau), que les filtres du moteur (design_eq)
// suivent à 0,03 dB près dès 88,2 kHz, à 0,5 dB près au pire en 44,1 kHz
function bandDb(type, f0, db, q, f) {
  if (!db) return 0;
  const A = Math.pow(10, db / 40), x2 = (f / f0) * (f / f0);
  if (type === "pk") {
    const e = (1 - x2) * (1 - x2);
    return 10 * Math.log10((e + x2 * A * A / (q * q)) / (e + x2 / (A * A * q * q)));
  }
  const e = A * x2 / (q * q), n = (A - x2) * (A - x2) + e, m = (1 - A * x2) * (1 - A * x2) + e;
  return db / 2 + 10 * Math.log10(type === "ls" ? n / m : m / n);
}
function magDb([b0, b1, b2, a1, a2], w) {
  const c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  const nr = b0 + b1 * c1 + b2 * c2, ni = -(b1 * s1 + b2 * s2), dr = 1 + a1 * c1 + a2 * c2, di = -(a1 * s1 + a2 * s2);
  return 10 * Math.log10((nr * nr + ni * ni) / (dr * dr + di * di));
}

/* ---------- Courbe de réponse ---------- */
// Repère à l'échelle 1:1 de la largeur affichée : textes et pastilles gardent leur taille sur téléphone
let W = 760, H = 250;
const PL = 34, PR = 10, PT = 12, PB = 22, FMIN = 20, FMAX = 20000, DBR = 15;
const fx = f => PL + Math.log(f / FMIN) / Math.log(FMAX / FMIN) * (W - PL - PR);
const xf = x => FMIN * Math.pow(FMAX / FMIN, (x - PL) / (W - PL - PR));
const dy = db => PT + (DBR - db) / (2 * DBR) * (H - PT - PB);
const yd = y => DBR - (y - PT) / (H - PT - PB) * 2 * DBR;
$("#gbands").innerHTML = BANDS.map(b => `<path class="bc" id="bc${b.i}" stroke="${b.color}"/>`).join("");
$("#ghdl").innerHTML = BANDS.map(b => `<g class="hdl" data-b="${b.i}" tabindex="0" role="button" aria-label="Bande ${b.i} (${b.name}) : glisser pour régler fréquence et gain">
  <circle r="10" fill="${b.color}"/><text>${b.i}</text></g>`).join("");
new ResizeObserver(() => {
  const w = Math.round($("#eqsvg").clientWidth);
  if (!w || w === W) return;
  W = w;
  H = clamp(Math.round(W * 0.32), 200, 260);
  $("#eqsvg").setAttribute("viewBox", `0 0 ${W} ${H}`);
  buildGrid();
  drawCurve();
}).observe($("#eqsvg"));
function buildGrid() {
  let g = "";
  for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
    const x = fx(f).toFixed(1);
    g += `<line class="gl" x1="${x}" x2="${x}" y1="${PT}" y2="${H - PB}"/><text x="${x}" y="${H - 7}" text-anchor="${f === 20 ? "start" : f === 20000 ? "end" : "middle"}">${f >= 1000 ? f / 1000 + "k" : f}</text>`;
  }
  for (const d of [-12, -6, 0, 6, 12]) {
    const y = dy(d).toFixed(1);
    g += `<line class="gl${d ? "" : " z"}" x1="${PL}" x2="${W - PR}" y1="${y}" y2="${y}"/><text x="${PL - 6}" y="${y}" text-anchor="end" dominant-baseline="central">${d > 0 ? "+" + d : d}</text>`;
  }
  $("#ggrid").innerHTML = g;
  // dégradés en coordonnées absolues : une courbe parfaitement plate (hauteur nulle) reste visible
  $("#cgrad").setAttribute("x1", PL); $("#cgrad").setAttribute("x2", W - PR);
  $("#agrad").setAttribute("y1", PT); $("#agrad").setAttribute("y2", H - PB);
}
buildGrid();

function drawCurve() {
  const cs = BANDS.map(b => [bType(b), Math.min(EQ[b.p + "freq"], FS * 0.45), bGain(b), EQ[b.p + "q"]]);
  const N = 200, pts = [], per = BANDS.map(() => []);
  const yc = db => dy(clamp(db, -DBR, DBR + 1)).toFixed(1);   // un kill (−40 dB) reste au bas de la grille
  for (let i = 0; i <= N; i++) {
    const f = FMIN * Math.pow(FMAX / FMIN, i / N), x = fx(f).toFixed(1);
    let sum = 0;
    cs.forEach((c, j) => { const d = bandDb(...c, f); sum += d; per[j].push(x + " " + yc(d)); });
    pts.push(x + " " + yc(sum));
  }
  $("#curve").setAttribute("d", "M" + pts.join("L"));
  $("#area").setAttribute("d", `M${PL} ${dy(0)}L${pts.join("L")}L${W - PR} ${dy(0)}Z`);
  BANDS.forEach((b, j) => $(`#bc${b.i}`).setAttribute("d", bGain(b) ? "M" + per[j].join("L") : ""));   // courbe propre à chaque bande
  for (const b of BANDS) {
    const h = $(`.hdl[data-b="${b.i}"]`);
    h.setAttribute("transform", `translate(${fx(EQ[b.p + "freq"]).toFixed(1)} ${dy(EQ[b.p + "gain"]).toFixed(1)})`);
    h.classList.toggle("off", !!EQ[b.p + "byp"]);
    h.classList.toggle("kill", !!EQ[b.p + "kill"] && !EQ[b.p + "byp"]);
  }
}

/* ---------- Boutons rotatifs ---------- */
const A0 = -135, A1 = 135;
function polar(r, a) { const t = a * Math.PI / 180; return [50 + r * Math.sin(t), 50 - r * Math.cos(t)]; }
function arc(r, a0, a1) {
  if (a1 - a0 < 0.5) return "";
  const [x0, y0] = polar(r, a0), [x1, y1] = polar(r, a1);
  return `M${x0.toFixed(2)} ${y0.toFixed(2)}A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}
function ticks(zeroAt) {
  let s = "";
  for (let i = 0; i <= 10; i++) {
    const a = A0 + i * 27, [x0, y0] = polar(47, a), [x1, y1] = polar(50, a);
    s += `<line class="tk" x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}"/>`;
  }
  if (zeroAt !== null) {
    const [x0, y0] = polar(45, zeroAt), [x1, y1] = polar(51, zeroAt);
    s += `<line class="tk z" x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}"/>`;
  }
  return s;
}
const fmtDb = v => [(v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(1), "dB"];
const fmtHz = v => v >= 1000 ? [(v / 1000).toLocaleString(LOC, {maximumFractionDigits: v >= 10000 ? 1 : 2}), "kHz"] : [String(Math.round(v)), "Hz"];
const snapHz = v => { const s = v < 100 ? 1 : v < 1000 ? 5 : v < 10000 ? 50 : 100; return Math.round(v / s) * s; };
const snapQ = v => v < 1 ? Math.round(v * 100) / 100 : Math.round(v * 20) / 20;

function Knob(host, o) {
  let lg = Math.log(o.max / o.min);
  const toP = v => o.log ? Math.log(v / o.min) / lg : (v - o.min) / (o.max - o.min);
  const ang = v => A0 + toP(v) * (A1 - A0);
  host.innerHTML = `<div class="kw${o.small ? " s" : ""}"><div class="knob${o.small ? " sm" : ""}" tabindex="0" role="slider" aria-label="${esc(o.aria || o.label)}"
      aria-valuemin="${o.min}" aria-valuemax="${o.max}"><svg viewBox="0 0 100 100" aria-hidden="true">${ticks(o.bip ? ang(0) : null)}
      <path class="trk" d="${arc(40, A0, A1)}"/><path class="val"/></svg><div class="cap"><i></i></div></div>
    <div class="kval"><span></span><em></em></div><small class="klab">${esc(o.label)}</small></div>`;
  const k = $(".knob", host), val = $(".val", k), cap = $(".cap", k), num = $(".kval span", host), unit = $(".kval em", host);
  const snap = v => clamp(o.log ? (o.snap ? o.snap(v) : v) : Math.round(v / o.step) * o.step, o.min, o.max);
  const fromP = p => snap(o.log ? o.min * Math.exp(clamp(p, 0, 1) * lg) : o.min + clamp(p, 0, 1) * (o.max - o.min));
  let v = o.def, drag = null;
  function draw() {
    const a = ang(v), z = o.bip ? ang(0) : A0;
    val.setAttribute("d", arc(40, Math.min(z, a), Math.max(z, a)));
    cap.style.transform = `rotate(${a}deg)`;
    const [n, u] = o.fmt(v);
    num.textContent = n; unit.textContent = u;
    k.setAttribute("aria-valuenow", v); k.setAttribute("aria-valuetext", n + " " + u);
  }
  function user(nv) { nv = snap(nv); if (nv !== v) { v = nv; draw(); o.change(v); } }
  k.addEventListener("pointerdown", e => { k.setPointerCapture(e.pointerId); drag = {y: e.clientY, p: toP(v)}; dragging = true; e.preventDefault(); k.focus(); });
  k.addEventListener("pointermove", e => {
    if (!drag || !k.hasPointerCapture(e.pointerId)) return;
    user(fromP(drag.p + (drag.y - e.clientY) / (e.shiftKey ? 900 : 180)));
  });
  const end = () => { drag = null; dragging = false; };
  k.addEventListener("pointerup", end);
  k.addEventListener("pointercancel", end);
  k.addEventListener("wheel", e => {
    e.preventDefault();
    const d = e.deltaY < 0 ? 1 : -1;
    user(o.log ? fromP(toP(v) + d * (e.shiftKey ? .005 : .025)) : v + d * o.step * (e.shiftKey ? 1 : 2));
  }, {passive: false});
  k.addEventListener("keydown", e => {
    if (e.key === "Home" || e.key === "End") { e.preventDefault(); user(e.key === "Home" ? o.min : o.max); return; }
    const d = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5}[e.key];
    if (!d) return;
    e.preventDefault();
    user(o.log ? fromP(toP(v) + d * (e.shiftKey ? .005 : .02)) : v + d * o.step);
  });
  k.addEventListener("dblclick", () => user(o.def));
  draw();
  return {
    set(nv) { nv = snap(nv); if (!drag && nv !== v) { v = nv; draw(); } },
    range(a, b) {                                   // Q : 0,3 à 5 en cloche, 0,3 à 2 en plateau
      if (a === o.min && b === o.max) return;
      o.min = a; o.max = b; lg = Math.log(b / a);
      k.setAttribute("aria-valuemax", b);
      v = snap(v); draw();
    },
  };
}

// Curseur de niveau (icône et réglette) : même usage qu'un bouton rotatif, double-clic : valeur par défaut
function Slide(host, o) {
  host.innerHTML = `<label class="vol"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9.5v5h3.5L13 19V5L7.5 9.5z"/><path d="M16.2 9a4.2 4.2 0 0 1 0 6"/></svg>
    <input type="range" min="${o.min}" max="${o.max}" step="${o.step}" aria-label="${esc(o.aria)}"></label>`;
  const el = $("input", host);
  let v = null, held = false;
  const show = nv => { v = nv; el.value = nv; el.title = o.fmt(nv).join(" "); el.setAttribute("aria-valuetext", el.title); };
  const user = nv => { show(nv); o.change(nv); };
  el.oninput = () => user(+el.value);
  el.ondblclick = () => user(o.def);
  el.addEventListener("pointerdown", () => { held = dragging = true; });
  for (const ev of ["pointerup", "pointercancel", "change"]) el.addEventListener(ev, () => { if (held) held = dragging = false; });
  show(o.def);
  return {set(nv) { if (!held && nv !== v) show(nv); }};
}

const KN = {};
(function buildBands() {
  const box = $("#bands");
  box.innerHTML = BANDS.map(b => `<div class="band" id="band-${b.i}" style="--c:${b.color}">
      <div class="bhead"><h3 title="${b.name}"><b>${b.i}</b>${b.name}</h3>
        <button class="led" type="button" role="switch" data-byp="${b.i}" title="Bande en service (ON) ou hors service (BYP, réglages conservés)"></button></div>
      ${b.side ? `<div class="seg" role="group" aria-label="Forme de la bande ${b.i}"><button type="button" data-shape="${b.i}" data-v="1">Plateau</button><button type="button" data-shape="${b.i}" data-v="0">Cloche</button></div>`
               : `<div class="seg"><span>Cloche</span></div>`}
      <div class="kn"><div class="pkrow"><div data-k="${b.p}gain"></div><div class="glv" title="Niveau du son en sortie autour de cette bande"><i class="gm"></i><i class="gh"></i></div></div><div class="sub-k"><div data-k="${b.p}freq"></div><div data-k="${b.p}q"></div></div></div>
      <button class="kill" type="button" data-kill="${b.i}" aria-pressed="false" title="Coupe la bande (−40 dB) ; ses réglages sont conservés">Kill</button>
    </div>`).join("");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  for (const b of BANDS) {
    mk(b.p + "gain", {label: "Gain", aria: `Gain bande ${b.i}`, min: -12, max: 12, step: 0.5, bip: true, fmt: fmtDb});
    mk(b.p + "freq", {label: "Fréquence", aria: `Fréquence bande ${b.i}`, min: b.fmin, max: b.fmax, log: true, snap: snapHz, small: true, fmt: fmtHz});
    mk(b.p + "q", {label: "Q", aria: `Largeur Q bande ${b.i}`, min: 0.3, max: 5, log: true, snap: snapQ, small: true,
      fmt: v => [v.toLocaleString(LOC, {minimumFractionDigits: 2, maximumFractionDigits: 2}), ""]});
  }
  KN.in_gain = Knob($('[data-k="in_gain"]'), {label: "Gain d'entrée", min: -24, max: 12, step: 0.5, bip: true, fmt: fmtDb,
    def: 0, small: true, change: v => eqChange({in_gain: v})});
  // gain de sortie, en fin de chaîne (moteur 2.8) : avec ou sans égaliseur, en face du gain d'entrée
  KN.gain = Knob($('[data-k="gain"]'), {label: "Gain général", min: -24, max: 12, step: 0.5, bip: true, fmt: fmtDb,
    def: 0, small: true, change: v => eqChange({gain: v})});
  for (const el of $$("[data-byp]", box)) el.onclick = () => { const k = `b${el.dataset.byp}_byp`; eqChange({[k]: EQ[k] ? 0 : 1}); };
  for (const el of $$("[data-kill]", box)) el.onclick = () => { const k = `b${el.dataset.kill}_kill`; eqChange({[k]: EQ[k] ? 0 : 1}); };
  for (const el of $$("[data-shape]", box)) el.onclick = () => eqChange({[`b${el.dataset.shape}_shelf`]: +el.dataset.v});
})();

const GLV = [], PLV = [];
const mkLv = el => ({lv: GLO, hold: GLO, holdT: 0, m: $(".gm", el), h: $(".gh", el)});
BANDS.forEach(b => PLV.push(mkLv($(`#band-${b.i} .glv`))));
(function buildGeq() {
  const box = $("#geqBands");
  box.innerHTML = GEQ.map((f, i) => `<div class="gb" style="--c:${GEQ_COL[i]}"><h3>${f < 1000 ? Math.round(f) : f / 1000 + "k"}</h3>
      <div class="glv" title="Niveau de la bande ${fmtHz(f).join(" ")} en sortie"><i class="gm"></i><i class="gh"></i></div>
      <div data-k="geq_${i + 1}"></div></div>`).join("");
  GEQ.forEach((f, i) => {
    const key = `geq_${i + 1}`, el = $$(".glv", box)[i];
    KN[key] = Knob($(`[data-k="${key}"]`, box), {label: fmtHz(f).join(" "), aria: `Égaliseur 10 bandes, ${fmtHz(f).join(" ")}`,
      min: -12, max: 12, step: 0.5, bip: true, small: true, fmt: fmtDb, def: 0, change: v => eqChange({[key]: v})});
    GLV.push(mkLv(el));
  });
  $("#geqBypass").onclick = () => eqChange({geq_bypass: EQ.geq_bypass ? 0 : 1});
})();
