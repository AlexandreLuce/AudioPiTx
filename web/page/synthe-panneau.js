/* ---------- Synthé (plugin) : façade dessinée ici, la même dans la page du plugin et dans la carte de la console ----------
 * Source : plugins/synth/panneau.js et panneau.css d'AP-Plugins ; la console en a une copie (tests/test_synth.py les compare).
 * Moog(boîte, {send, pre, fail}) : send(commande) rend une promesse de l'état ; pre : groupe des préréglages ; .update(état) */
// réglage : [nom, description, minimum, maximum, courbe, pas, unité, valeur par défaut] ; mêmes bornes que main.py (PARAMS)
const MG_P = {
  tune: ["Accord", "Accord général, en centièmes de demi-ton", -100, 100, "lin", 1, "ct", 0],
  glide: ["Glissé", "Glissé d'une note à l'autre", 0, 5000, "cub", 1, "ms", 0],
  lr: ["Vitesse", "Oscillateur lent : vitesse", 0.05, 40, "log", 0, "Hz", 5.5],
  lw: ["Forme", "Oscillateur lent : forme", 0, 3, "lin", 1, "lfo", 0],
  lp: ["Vers hauteur", "Oscillateur lent vers la hauteur, molette au maximum", 0, 12, "lin", 0.05, "dt", 0.3],
  lc: ["Vers filtre", "Oscillateur lent vers le filtre, molette au maximum", 0, 4, "lin", 0.05, "oct", 0],
  o1: ["Octave 1", "Oscillateur 1 : octave", -2, 2, "lin", 1, "ft", -1],
  w1: ["Onde 1", "Oscillateur 1 : onde", 0, 5, "lin", 1, "wave", 2],
  o2: ["Octave 2", "Oscillateur 2 : octave", -2, 2, "lin", 1, "ft", -1],
  d2: ["Écart 2", "Oscillateur 2 : écart avec le premier", -12, 12, "lin", 0.01, "dt", 0.06],
  w2: ["Onde 2", "Oscillateur 2 : onde", 0, 5, "lin", 1, "wave", 2],
  o3: ["Octave 3", "Oscillateur 3 : octave", -2, 2, "lin", 1, "ft", -2],
  d3: ["Écart 3", "Oscillateur 3 : écart avec le premier", -12, 12, "lin", 0.01, "dt", 0],
  w3: ["Onde 3", "Oscillateur 3 : onde", 0, 5, "lin", 1, "wave", 3],
  l1: ["Oscill. 1", "Niveau de l'oscillateur 1", 0, 100, "lin", 1, "%", 100],
  l2: ["Oscill. 2", "Niveau de l'oscillateur 2", 0, 100, "lin", 1, "%", 80],
  l3: ["Oscill. 3", "Niveau de l'oscillateur 3", 0, 100, "lin", 1, "%", 60],
  noise: ["Bruit", "Niveau du bruit", 0, 100, "lin", 1, "%", 0],
  drive: ["Saturation", "Saturation à l'entrée du filtre", 0, 100, "lin", 1, "%", 25],
  cut: ["Coupure", "Filtre : fréquence de coupure", 20, 18000, "log", 0, "Hz", 500],
  res: ["Résonance", "Filtre : résonance ; il siffle seul tout en haut", 0, 100, "lin", 1, "%", 30],
  env: ["Enveloppe", "Filtre : ouverture par son enveloppe, en octaves", -7, 7, "lin", 0.1, "oct", 2.5],
  track: ["Suivi clavier", "Filtre : la coupure suit la note jouée", 0, 100, "lin", 1, "%", 33],
  fa: ["Attaque", "Enveloppe du filtre : attaque", 1, 10000, "log", 0, "ms", 2],
  fd: ["Déclin", "Enveloppe du filtre : déclin", 5, 10000, "log", 0, "ms", 400],
  fs: ["Maintien", "Enveloppe du filtre : maintien", 0, 100, "lin", 1, "%", 20],
  fr: ["Relâche", "Enveloppe du filtre : relâchement", 5, 10000, "log", 0, "ms", 200],
  aa: ["Attaque", "Enveloppe du volume : attaque", 1, 10000, "log", 0, "ms", 3],
  ad: ["Déclin", "Enveloppe du volume : déclin", 5, 10000, "log", 0, "ms", 500],
  as: ["Maintien", "Enveloppe du volume : maintien", 0, 100, "lin", 1, "%", 80],
  ar: ["Relâche", "Enveloppe du volume : relâchement", 5, 10000, "log", 0, "ms", 150],
  level: ["Niveau", "Niveau du synthé (crête, dBFS)", -60, -3, "lin", 0.5, "dB", -15],
  vel: ["Toucher", "Sensibilité à la force de frappe", 0, 100, "lin", 1, "%", 30],
  mod: ["Mod.", "Molette de modulation : dose l'oscillateur lent", 0, 100, "lin", 1, "%", 0],
  bend: ["Molette", "Course de la molette de hauteur, en demi-tons", 0, 12, "lin", 1, "±dt", 2],
  oct: ["Octave", "Octave du clavier", -3, 3, "lin", 1, "±", 0],
  trig: ["Enveloppes", "Départ des enveloppes en jeu lié", 0, 1, "lin", 1, "", 0],
  prio: ["Priorité", "Note entendue quand plusieurs touches sont tenues", 0, 2, "lin", 1, "", 0],
};
const MG_WAVES = [["Triangle", "M1 9 6.5 2l5.5 7 5.5-7 5.5 7"], ["Requin", "M1 10 7 2.5 12 6v4l6-7.5L23 6v4"], ["Scie", "M1 10 11.5 2v8L22 2v8"],
  ["Carré", "M1 10V2h5.5v8H12V2h5.5v8H23"], ["Large", "M1 10V2h4v8h7V2h4v8h7"], ["Étroite", "M1 10V2h2v8h9V2h2v8h9"]];
const MG_LFO = [["Triangle", MG_WAVES[0][1]], ["Carré", MG_WAVES[3][1]], ["Rampe", MG_WAVES[2][1]], ["Aléatoire", "M1 7h4V3h4v6h4V5h4V2h4v6h2"]];
const MG_FEET = ["32′", "16′", "8′", "4′", "2′"];         // comme sur un orgue : une octave de plus à chaque cran
const MG_SECTIONS = [["Contrôle", 2, ["tune", "glide", ["Oscillateur lent"], "lr", "lw", "lp", "lc"]],
  ["Oscillateurs", 3, ["o1", null, "w1", "o2", "d2", "w2", "o3", "d3", "w3"]],
  ["Mélange", 2, ["l1", "noise", "l2", "drive", "l3", "*"]],
  ["Filtre et enveloppes", 4, ["cut", "res", "env", "track", ["Enveloppe du filtre"], "fa", "fd", "fs", "fr", ["Enveloppe du volume"], "aa", "ad", "as", "ar"]],
  ["Sortie", 1, ["level", "vel", "@"]]];
const MG_KEYS = "KeyZ KeyS KeyX KeyD KeyC KeyV KeyG KeyB KeyH KeyN KeyJ KeyM KeyQ Digit2 KeyW Digit3 KeyE KeyR Digit5 KeyT Digit6 KeyY Digit7 KeyU KeyI".split(" ");
function Moog(root, opt) {
  const V = {}, K = {}, CCS = {}, id = "p" + Math.random().toString(36).slice(2, 10), q = (s, e = root) => e.querySelector(s), qa = (s, e = root) => [...e.querySelectorAll(s)];
  const loc = {en: "en-GB", de: "de-DE"}[window.APX_LANG && window.APX_LANG.lang] || "fr-FR";
  const num = (v, d) => v.toLocaleString(loc, {minimumFractionDigits: d, maximumFractionDigits: d}).replace("-", "−");
  const lim = (v, a, b) => Math.min(b, Math.max(a, v)), sign = (v, d) => (v > 0 ? "+" : "") + num(v, d);
  for (const k in MG_P) V[k] = MG_P[k][7];
  let st = null, last = -1e9, drag = 0, arm = false, armT = 0;

  /* valeur <-> position du bouton (0 à 1), et son texte */
  const pos = (k, v) => { const [, , a, b, c] = MG_P[k]; return lim(c === "log" ? Math.log(v / a) / Math.log(b / a) : c === "cub" ? Math.cbrt((v - a) / (b - a)) : (v - a) / (b - a), 0, 1); };
  const val = (k, x) => { const [, , a, b, c, s] = MG_P[k], v = c === "log" ? a * Math.pow(b / a, x) : a + (b - a) * (c === "cub" ? x * x * x : x);
    return s ? +(Math.round(v / s) * s).toFixed(3) : +v.toPrecision(v < 100 ? 2 : 3); };
  function txt(k) {
    const v = V[k];
    switch (MG_P[k][6]) {
      case "Hz": return v >= 1000 ? num(v / 1000, 1) + " kHz" : num(v, v < 1 ? 2 : v < 10 ? 1 : 0) + " Hz";
      case "ms": return v >= 1000 ? num(v / 1000, v < 9950 ? 1 : 0) + " s" : num(v, v < 10 && v % 1 ? 1 : 0) + " ms";
      case "%": return num(v, 0) + " %";
      case "dB": return num(v, 1) + " dB";
      case "dt": return (k[0] === "d" ? sign(v, 2) : num(v, 2)) + " dt";
      case "oct": return (k === "env" ? sign(v, 1) : num(v, 1)) + " oct";
      case "ct": return sign(v, 0) + " ct";
      case "ft": return MG_FEET[v + 2];
      case "wave": return MG_WAVES[v][0];
      case "lfo": return MG_LFO[v][0];
      case "±dt": return "±" + num(v, 0) + " dt";
      default: return sign(v, 0);
    }
  }

  /* commandes : une à la fois, dans l'ordre ; les réglages qui attendent se regroupent, les touches jamais */
  const queue = [];
  let busy = false;
  async function push(c) {
    const t = queue[queue.length - 1];
    if (c.set && t && t.set) Object.assign(t.set, c.set); else queue.push(c);
    if (busy) return;
    busy = true;
    let r = null;
    while (queue.length) {
      try { r = await opt.send(queue.shift()); } catch (e) { r = null; if (opt.fail) opt.fail(e); }
    }
    busy = false;
    if (r && r.v) update(r, true);
  }
  function set(k, v) {
    if (V[k] === v) return;
    V[k] = v;
    last = performance.now();
    show(k);
    push({set: {[k]: v}});
  }

  /* bouton : jupe crantée, capot d'aluminium, repère blanc ; glisser de haut en bas, molette, flèches, double clic */
  const xy = (a, r) => [50 + r * Math.sin(a * Math.PI / 180), 50 - r * Math.cos(a * Math.PI / 180)].map(v => v.toFixed(1));
  const FLUTE = "M" + Array.from({length: 48}, (_, i) => xy(i * 7.5, i % 2 ? 31.5 : 34).join(" ")).join("L") + "Z";
  function dial(k) {
    const p = MG_P[k], ic = p[6] === "wave" ? MG_WAVES : p[6] === "lfo" ? MG_LFO : null, n = ic ? ic.length : p[6] === "ft" ? 5 : 11;
    let s = "";
    for (let i = 0; i < n; i++) {
      const a = -140 + 280 * i / (n - 1);
      if (ic) { const [x, y] = xy(a, 42.5); s += `<path class="i" transform="translate(${x - 8.4} ${y - 4.2}) scale(.7)" d="${ic[i][1]}"/>`; }
      else if (n === 5) { const [x, y] = xy(a, 43); s += `<text x="${x}" y="${+y + 3.4}">${MG_FEET[i]}</text>`; }
      else { const [x, y] = xy(a, 38), [u, w] = xy(a, i % 5 ? 42 : 45); s += `<path class="t" d="M${x} ${y}L${u} ${w}"/>`; }
    }
    return `<svg viewBox="0 0 100 100" aria-hidden="true"><g class="s">${s}</g><circle class="o" cx="50" cy="53" r="34"/><g class="r"><path class="f" d="${FLUTE}"/><path class="p" d="M50 17.5V31"/></g>
      <circle class="c" cx="50" cy="50" r="21"/><circle class="h" cx="50" cy="50" r="17"/><g class="r"><path class="q" d="M50 31V40"/></g></svg>`;
  }
  function gesture(el, k, size) {                          // glisser, molette, clavier, retour au réglage par défaut
    let g = null, acc = 0;
    const step = (n, fine) => { const p = MG_P[k], s = p[5]; set(k, s && (p[3] - p[2]) / s <= 40 ? lim(V[k] + Math.sign(n) * s, p[2], p[3]) : s && fine ? lim(+(V[k] + n * s).toFixed(3), p[2], p[3]) : val(k, lim(pos(k, V[k]) + n / 50, 0, 1))); };
    el.addEventListener("pointerdown", e => { if (e.button) return; el.setPointerCapture(e.pointerId); e.preventDefault(); el.focus({preventScroll: true}); g = {y: e.clientY, x: pos(k, V[k])}; drag++; });
    el.addEventListener("pointermove", e => { if (!g) return; const d = (g.y - e.clientY) / size() / (e.shiftKey ? 8 : 1); g.y = e.clientY; g.x = lim(g.x + d, 0, 1); set(k, val(k, g.x)); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(ev, () => { if (g) { g = null; drag--; } });
    el.addEventListener("wheel", e => { if (document.activeElement !== el) return; e.preventDefault(); acc += e.deltaY; if (Math.abs(acc) < 30) return; step(acc < 0 ? 1 : -1, e.shiftKey); acc = 0; }, {passive: false});
    el.addEventListener("dblclick", () => set(k, MG_P[k][7]));
    el.addEventListener("keydown", e => {
      const n = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5}[e.key];
      if (n) step(n, e.shiftKey); else if (e.key === "Home") set(k, MG_P[k][2]); else if (e.key === "End") set(k, MG_P[k][3]); else return;
      e.preventDefault();
    });
  }
  const knob = (k, html, cls) => `<div class="${cls}" tabindex="0" role="slider" data-mg="${k}" aria-label="${MG_P[k][1]}" title="${MG_P[k][1]}" aria-valuemin="${MG_P[k][2]}" aria-valuemax="${MG_P[k][3]}">${html}</div>`;
  function cell(k) {
    if (!k) return `<span class="mg-no"></span>`;
    if (Array.isArray(k)) return `<h4>${k[0]}</h4>`;
    if (k === "*") return `<div class="mg-lamp" title="Une note sonne"><i></i><b>Note</b></div>`;
    if (k === "@") return `<button class="mg-red" type="button" title="Relâcher toutes les notes"><i></i><b>Couper</b></button>`;
    return `<div class="mg-k${k === "cut" || k === "level" ? " big" : ""}"><b>${MG_P[k][0]}</b>${knob(k, dial(k), "mg-d")}<output></output></div>`;
  }
  const opts = (k, l) => `<div class="mg-sw"><b title="${MG_P[k][1]}">${MG_P[k][0]}</b><div role="group" aria-label="${MG_P[k][1]}">${l.map(([v, t, tip]) => `<button type="button" data-sw="${k}" data-v="${v}" title="${tip}">${t}</button>`).join("")}</div></div>`;
  const spin = k => `<div class="mg-sw"><b title="${MG_P[k][1]}">${MG_P[k][0]}</b><div role="group" aria-label="${MG_P[k][1]}"><button type="button" data-up="${k}" data-v="-1" aria-label="Moins">−</button><output data-o="${k}"></output><button type="button" data-up="${k}" data-v="1" aria-label="Plus">+</button></div></div>`;
  const black = n => [1, 3, 6, 8, 10].includes(n % 12), lo = 48, hi = 72;
  let white = 0;
  const keys = Array.from({length: hi - lo + 1}, (_, i) => { const n = lo + i, b = black(n); return `<i data-n="${n}" class="${b ? "b" : "w"}" style="--x:${b ? white : white++}"></i>`; }).join("");
  root.classList.add("mg");
  root.innerHTML = `<svg width="0" height="0" class="mg-defs" aria-hidden="true"><defs>
      <radialGradient id="mgSkirt" cx=".38" cy=".28" r=".85"><stop offset="0" stop-color="#4b4b4f"/><stop offset=".5" stop-color="#232326"/><stop offset="1" stop-color="#0b0b0d"/></radialGradient>
      <linearGradient id="mgCap" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fafafa"/><stop offset=".3" stop-color="#a9abb0"/><stop offset=".52" stop-color="#e9eaec"/><stop offset=".75" stop-color="#8c8e94"/><stop offset="1" stop-color="#d6d8dc"/></linearGradient>
    </defs></svg>
    <div class="mg-case"><div class="mg-face">${MG_SECTIONS.map(([t, n, l]) => `<section style="--n:${n}"><h3>${t}</h3><div class="mg-g">${l.map(cell).join("")}</div></section>`).join("")}</div>
      <div class="mg-bar"><div class="mg-lcd"><span class="mg-name"><i></i><span></span></span><span class="mg-info"></span></div>
        ${spin("oct")}${spin("bend")}
        ${opts("trig", [[0, "Liées", "Jeu lié : les enveloppes ne repartent qu'après un silence"], [1, "Relancées", "Chaque touche relance les enveloppes"]])}
        ${opts("prio", [[0, "Dernière", "La dernière touche enfoncée"], [1, "Grave", "La touche la plus grave"], [2, "Aiguë", "La touche la plus aiguë"]])}</div>
      <div class="mg-bed"><div class="mg-wh"><div class="mg-w" tabindex="0" role="slider" data-w="bend" aria-label="Molette de hauteur" title="Molette de hauteur : revient au milieu" aria-valuemin="-1" aria-valuemax="1" aria-valuenow="0"><i></i></div><b>Hauteur</b></div>
        <div class="mg-wh">${knob("mod", "<i></i>", "mg-w")}<b>Mod.</b></div>
        <div class="mg-kb" tabindex="0" role="application" aria-label="Clavier du synthé : touches de l'ordinateur, de W à la virgule et de A à I" title="À la souris, au doigt, ou au clavier de l'ordinateur une fois cliqué (deux rangées de lettres)">${keys}</div></div></div>`;
  for (const el of qa(".mg-d,[data-mg=mod]")) { const k = el.dataset.mg; K[k] = el; gesture(el, k, () => k === "mod" ? 90 : 190); }
  for (const b of qa("[data-sw]")) b.onclick = () => set(b.dataset.sw, +b.dataset.v);
  for (const b of qa("[data-up]")) b.onclick = () => { const k = b.dataset.up; set(k, lim(V[k] + +b.dataset.v, MG_P[k][2], MG_P[k][3])); };
  q(".mg-red").onclick = () => { held.clear(); lit(); push({panic: 1}); };

  function show(k) {
    const el = K[k];
    if (el) {
      const x = pos(k, V[k]), t = txt(k);
      if (k === "mod") el.style.setProperty("--y", x); else { el.style.setProperty("--a", (-140 + 280 * x).toFixed(1) + "deg"); el.nextElementSibling.textContent = t; }
      el.setAttribute("aria-valuenow", V[k]); el.setAttribute("aria-valuetext", t);
      for (const [i, p] of qa(".i,text", el).entries()) p.classList.toggle("on", i === V[k] - MG_P[k][2]);
    }
    for (const b of qa(`[data-sw="${k}"]`)) b.setAttribute("aria-pressed", +b.dataset.v === V[k]);
    for (const o of qa(`[data-o="${k}"]`)) o.textContent = txt(k);
  }

  /* clavier : la liste des touches tenues part à chaque changement, et chaque seconde (page fermée : le Pi les relâche seul) */
  const held = new Map(), kb = q(".mg-kb");               // origine (doigt ou touche de l'ordinateur) -> note
  let vel = 0.8, bendV = 0;
  const lit = () => { const on = new Set([...held.values(), ...((st && st.keys) || [])]); for (const i of kb.children) i.classList.toggle("on", on.has(+i.dataset.n)); };
  const sendKeys = () => push({keys: [...new Set(held.values())], vel, id});
  function hold(src, n) {
    if (held.get(src) === n || (n === undefined && !held.has(src))) return;
    if (n === undefined) held.delete(src); else { held.delete(src); held.set(src, n); }
    lit(); sendKeys();
  }
  const under = e => { const el = document.elementFromPoint(e.clientX, e.clientY); if (!el || el.parentElement !== kb) return;
    const r = el.getBoundingClientRect(); vel = +lim(0.35 + 0.65 * (e.clientY - r.top) / r.height, 0.3, 1).toFixed(2); return +el.dataset.n; };      // plus bas sur la touche : plus fort
  kb.addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); kb.focus({preventScroll: true}); kb.setPointerCapture(e.pointerId); hold(e.pointerId, under(e)); });
  kb.addEventListener("pointermove", e => { if (held.has(e.pointerId)) { const n = under(e); if (n !== undefined) hold(e.pointerId, n); } });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) kb.addEventListener(ev, e => hold(e.pointerId));
  kb.addEventListener("contextmenu", e => e.preventDefault());
  kb.addEventListener("keydown", e => { const i = MG_KEYS.indexOf(e.code); if (i < 0 || e.ctrlKey || e.metaKey || e.altKey) return; e.preventDefault(); if (!e.repeat) { vel = 0.8; hold(e.code, lo + i); } });
  kb.addEventListener("keyup", e => hold(e.code));
  const drop = () => { if (held.size) { held.clear(); lit(); sendKeys(); } };
  kb.addEventListener("blur", drop);
  window.addEventListener("blur", drop);
  document.addEventListener("visibilitychange", () => { if (document.hidden) drop(); });
  setInterval(() => { if (busy) return; if (held.size) sendKeys(); if (bendV) push({bend: bendV}); }, 1000);

  /* molette de hauteur : revient seule au milieu */
  const bw = q("[data-w]");
  let by = null;
  const bend = x => { bendV = x; bw.style.setProperty("--y", (x + 1) / 2); bw.setAttribute("aria-valuenow", x); const t = queue[queue.length - 1]; if (t && "bend" in t) t.bend = x; else push({bend: x}); };
  bw.addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); bw.setPointerCapture(e.pointerId); by = e.clientY; });
  bw.addEventListener("pointermove", e => { if (by !== null) bend(+lim((by - e.clientY) / 45, -1, 1).toFixed(2)); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) bw.addEventListener(ev, () => { if (by !== null) { by = null; bend(0); } });
  bw.addEventListener("keydown", e => { const x = {ArrowUp: 1, ArrowDown: -1}[e.key]; if (x) { e.preventDefault(); if (!e.repeat) bend(x); } });
  for (const ev of ["keyup", "blur"]) bw.addEventListener(ev, () => bendV && bend(0));

  /* préréglages : le groupe commun aux cartes ; Rec puis un numéro : y ranger les réglages en cours */
  const pre = opt.pre;
  function rec(on) { arm = on; clearTimeout(armT); if (on) armT = setTimeout(() => rec(false), 8000); info(); }
  if (pre) {
    pre.innerHTML = Array.from({length: 8}, (_, i) => `<button type="button" data-n="${i + 1}">${i + 1}</button>`).join("")
      + `<button type="button" class="prerec" aria-pressed="false" title="Enregistrer : appuyer sur Rec, puis sur le numéro où ranger les réglages en cours (Rec de nouveau, ou Échap : annuler)"><i></i>Rec</button>`;
    q(".prerec", pre).onclick = () => rec(!arm);
    for (const b of qa("[data-n]", pre)) b.onclick = () => { const n = +b.dataset.n, c = arm ? {save: n} : {preset: n}; rec(false); last = -1e9; push(c); };
    document.addEventListener("keydown", e => { if (e.key === "Escape" && arm) rec(false); });
  }
  function info() {
    const n = st ? st.preset : 0, names = st ? st.names : [];
    q(".mg-name i").textContent = !arm && n ? n : "";
    q(".mg-name span").textContent = arm ? "Choisir le numéro…" : n ? names[n - 1] : "Réglage modifié";
    q(".mg-info").textContent = st ? st.hint || st.kbd : "";
    q(".mg-lcd").classList.toggle("warn", !!(st && st.hint));
    q(".mg-lamp").classList.toggle("on", !!(st && st.note !== null));
    if (!pre) return;
    pre.classList.toggle("arm", arm);
    q(".prerec", pre).setAttribute("aria-pressed", arm);
    for (const b of qa("[data-n]", pre)) { const i = +b.dataset.n; b.setAttribute("aria-current", i === n); b.title = names[i - 1] ? `${i}. ${names[i - 1]}` : `Préréglage ${i}`; }
  }
  function update(s, mine) {                               // état du Pi : suivi sauf pendant un geste d'ici
    st = s;
    if (!drag && !busy && (mine || performance.now() - last > 1200)) for (const k in V) if (typeof s.v[k] === "number" && s.v[k] !== V[k]) { V[k] = s.v[k]; show(k); }
    info(); lit();
  }
  for (const k in V) show(k);
  bw.style.setProperty("--y", 0.5);
  info();
  return {update, push, el: K};
}
