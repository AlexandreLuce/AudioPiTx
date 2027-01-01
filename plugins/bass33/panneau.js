/* ---------- Basse acid (plugin) : façade dessinée ici, la même dans la page du plugin et dans la carte de la console ----------
 * Source : plugins/bass33/panneau.js et panneau.css d'AP-Plugins ; la console en a une copie (tests/test_bass33.py les compare).
 * Acid(boîte, {send, pre, fail}) : send(commande) rend une promesse de l'état ; pre : groupe des sons ; .update(état) */
// réglage : [nom, description, minimum, maximum, courbe, pas, unité, valeur par défaut] ; mêmes bornes que main.py (PARAMS)
const TB_P = {
  wave: ["Onde", "Forme d'onde : dent de scie ou carré", 0, 1, "lin", 1, "", 0],
  tune: ["Accord", "Accord de la basse, en centièmes de demi-ton", -1200, 1200, "lin", 5, "ct", 0],
  cut: ["Coupure", "Filtre de la basse : fréquence de coupure", 100, 5000, "log", 0, "Hz", 420],
  res: ["Résonance", "Filtre de la basse : résonance", 0, 100, "lin", 1, "%", 70],
  env: ["Enveloppe", "Filtre de la basse : ouverture par l'enveloppe", 0, 100, "lin", 1, "%", 50],
  decay: ["Déclin", "Durée de l'enveloppe ; une note accentuée reste brève", 100, 3000, "log", 0, "ms", 400],
  acc: ["Accent", "Force des accents : volume et ouverture du filtre", 0, 100, "lin", 1, "%", 60],
  drive: ["Saturation", "Saturation en sortie", 0, 100, "lin", 1, "%", 10],
  slide: ["Glissé", "Durée du glissé d'une note à l'autre", 10, 400, "log", 0, "ms", 60],
  tempo: ["Tempo", "Tempo du motif, en noires par minute", 40, 240, "lin", 0.5, "bpm", 128],
  shuf: ["Shuffle", "Retard des pas pairs ; 50 : droit, 66 : ternaire", 50, 75, "lin", 1, "%", 50],
  level: ["Volume", "Niveau de la basse (crête, dBFS)", -60, -3, "lin", 0.5, "dB", -12],
  trans: ["Transposer", "Transposition du motif, en demi-tons", -24, 24, "lin", 1, "±", 0],
  kb: ["Clavier", "Ce que fait le clavier pendant que le motif tourne", 0, 1, "lin", 1, "", 1],
  oct: ["Octave", "Octave du clavier", -3, 3, "lin", 1, "±", -1],
  force: ["Seuil d'accent", "Force de frappe à partir de laquelle une touche est accentuée", 1, 127, "lin", 1, "", 105],
  sync: ["Synchro", "Même tempo que les autres instruments synchronisés, et départ au début de leur mesure", 0, 1, "lin", 1, "", 0],
};
const TB_NOTES = "C C♯ D D♯ E F F♯ G G♯ A A♯ B".split(" "), TB_LOW = 24, TB_HIGH = 72, TB_REST = 0, TB_TIE = 2, TB_ACC = 1024, TB_GLI = 2048;
const TB_KIND = [["Silence", "M5 5h6v2H5z"], ["Note", "M8 1a5 5 0 1 0 0 10A5 5 0 0 0 8 1z"], ["Prolongée : la note d'avant continue", "M0 4h16v4H0z"]];
const TB_KEYS = "KeyZ KeyS KeyX KeyD KeyC KeyV KeyG KeyB KeyH KeyN KeyJ KeyM KeyQ Digit2 KeyW Digit3 KeyE KeyR Digit5 KeyT Digit6 KeyY Digit7 KeyU KeyI".split(" ");
function Acid(root, opt) {
  const V = {}, K = {}, id = "p" + Math.random().toString(36).slice(2, 10), q = (s, e = root) => e.querySelector(s), qa = (s, e = root) => [...e.querySelectorAll(s)];
  const loc = {en: "en-GB", de: "de-DE"}[window.APX_LANG && window.APX_LANG.lang] || "fr-FR";
  const num = (v, d) => v.toLocaleString(loc, {minimumFractionDigits: d, maximumFractionDigits: d}).replace("-", "−");
  const lim = (v, a, b) => Math.min(b, Math.max(a, v)), sign = v => (v > 0 ? "+" : "") + num(v, 0), name = n => TB_NOTES[n % 12] + (Math.floor(n / 12) - 1);
  for (const k in TB_P) V[k] = TB_P[k][7];
  let st = null, last = -1e9, drag = 0, arm = false, armT = 0, copy = false, sel = -1, PAT = {n: 1, len: 16, steps: Array(16).fill(36)};

  /* valeur <-> position du bouton (0 à 1), et son texte */
  const pos = (k, v) => { const [, , a, b, c] = TB_P[k]; return lim(c === "log" ? Math.log(v / a) / Math.log(b / a) : (v - a) / (b - a), 0, 1); };
  const val = (k, x) => { const [, , a, b, c, s] = TB_P[k], v = c === "log" ? a * Math.pow(b / a, x) : a + (b - a) * x;
    return s ? +(Math.round(v / s) * s).toFixed(3) : +v.toPrecision(v < 100 ? 2 : 3); };
  function txt(k) {
    const v = V[k];
    switch (TB_P[k][6]) {
      case "Hz": return v >= 1000 ? num(v / 1000, 1) + " kHz" : num(v, 0) + " Hz";
      case "ms": return v >= 1000 ? num(v / 1000, 1) + " s" : num(v, 0) + " ms";
      case "%": return num(v, 0) + " %";
      case "dB": return num(v, 1) + " dB";
      case "bpm": return num(v, v % 1 ? 1 : 0);
      case "ct": return sign(v) + " ct";
      default: return sign(v);
    }
  }

  /* commandes : une à la fois, dans l'ordre ; les réglages et les retouches qui attendent se regroupent, les touches jamais */
  const queue = [];
  let busy = false;
  async function push(c) {
    const t = queue[queue.length - 1];
    if (c.set && t && t.set) Object.assign(t.set, c.set); else if (c.edit && t && t.edit && t.edit.n === c.edit.n) t.edit = c.edit; else queue.push(c);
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
  function write(f) {                                      // retouche du motif affiché : le motif entier part à chaque fois
    PAT = {n: PAT.n, len: PAT.len, steps: PAT.steps.slice()};
    f(PAT);
    last = performance.now();
    draw();
    push({edit: PAT});
  }

  /* boutons blancs, repère noir ; glisser de haut en bas, molette, flèches, double clic */
  const xy = (a, r) => [50 + r * Math.sin(a * Math.PI / 180), 50 - r * Math.cos(a * Math.PI / 180)].map(v => v.toFixed(1));
  const TICKS = Array.from({length: 11}, (_, i) => { const a = -140 + 28 * i, [x, y] = xy(a, 41), [u, w] = xy(a, i % 5 ? 45 : 48); return `<path class="t" d="M${x} ${y}L${u} ${w}"/>`; }).join("");
  const SKIRT = "M" + Array.from({length: 40}, (_, i) => xy(i * 9, i % 2 ? 34 : 36).join(" ")).join("L") + "Z";
  const DIAL = `<svg viewBox="0 0 100 100" aria-hidden="true">${TICKS}<circle class="o" cx="50" cy="54" r="36"/><g class="r"><path class="f" d="${SKIRT}"/></g><circle class="c" cx="50" cy="50" r="27"/><g class="r"><path class="p" d="M50 17V44"/></g></svg>`;
  function gesture(el, k, size, get, put) {                 // glisser, molette, clavier, retour au réglage par défaut
    let g = null, acc = 0;
    const p = TB_P[k];
    get = get || (() => V[k]);
    put = put || (v => set(k, v));
    const ps = v => k ? pos(k, v) : (v - TB_LOW) / (TB_HIGH - TB_LOW), vl = x => k ? val(k, x) : Math.round(TB_LOW + x * (TB_HIGH - TB_LOW));
    const step = (n, fine) => { if (!k) return put(lim(get() + n, TB_LOW, TB_HIGH)); const s = p[5]; put(s && ((p[3] - p[2]) / s <= 50 || fine) ? lim(+(get() + (fine ? n : Math.sign(n)) * s).toFixed(3), p[2], p[3]) : val(k, lim(pos(k, get()) + n / 50, 0, 1))); };
    el.addEventListener("pointerdown", e => { if (e.button) return; el.setPointerCapture(e.pointerId); e.preventDefault(); el.focus({preventScroll: true}); g = {y: e.clientY, x: ps(get())}; drag++; });
    el.addEventListener("pointermove", e => { if (!g) return; const d = (g.y - e.clientY) / size / (e.shiftKey ? 8 : 1); g.y = e.clientY; g.x = lim(g.x + d, 0, 1); const v = vl(g.x); if (v !== get()) put(v); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(ev, () => { if (g) { g = null; drag--; } });
    el.addEventListener("wheel", e => { if (document.activeElement !== el) return; e.preventDefault(); acc += e.deltaY; if (Math.abs(acc) < 30) return; step(acc < 0 ? 1 : -1, e.shiftKey); acc = 0; }, {passive: false});
    if (k) el.addEventListener("dblclick", () => put(p[7]));
    el.addEventListener("keydown", e => {
      const n = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: k ? 5 : 12, PageDown: k ? -5 : -12}[e.key];
      if (n) step(n, e.shiftKey); else if (e.key === "Home") put(k ? p[2] : TB_LOW); else if (e.key === "End") put(k ? p[3] : TB_HIGH); else return;
      e.preventDefault();
    });
  }
  const knob = (k, big) => `<div class="tb-k${big ? " big" : ""}"><b>${TB_P[k][0]}</b><div class="tb-d" tabindex="0" role="slider" data-tb="${k}" aria-label="${TB_P[k][1]}" title="${TB_P[k][1]}" aria-valuemin="${TB_P[k][2]}" aria-valuemax="${TB_P[k][3]}">${DIAL}</div><output></output></div>`;
  const spin = k => `<div class="tb-sw"><b title="${TB_P[k][1]}">${TB_P[k][0]}</b><div role="group" aria-label="${TB_P[k][1]}"><button class="tb-b" type="button" data-up="${k}" data-v="-1" aria-label="Moins">−</button><output data-o="${k}"></output><button class="tb-b" type="button" data-up="${k}" data-v="1" aria-label="Plus">+</button></div></div>`;
  const black = n => [1, 3, 6, 8, 10].includes(n % 12), lo = 48, hi = 72;
  let white = 0;
  const keys = Array.from({length: hi - lo + 1}, (_, i) => { const n = lo + i, b = black(n); return `<i data-n="${n}" data-t="${TB_NOTES[n % 12]}" class="${b ? "b" : "w"}" style="--x:${b ? white : white++}"></i>`; }).join("");
  const steps = Array.from({length: 16}, (_, i) => `<div class="tb-s" data-i="${i}" role="group" aria-label="Pas ${i + 1}"><button class="n" type="button" aria-pressed="false" title="Choisir ce pas : les touches du clavier y écrivent leur note, puis passent au suivant"><i></i>${i + 1}</button>
      <div class="tb-p" tabindex="0" role="slider" aria-label="Note du pas ${i + 1}" title="Note : glisser de haut en bas" aria-valuemin="${TB_LOW}" aria-valuemax="${TB_HIGH}"><em></em><i></i></div>
      <button class="k" type="button"></button><button class="a" type="button" title="Accent" aria-label="Accent">AC</button><button class="g" type="button" title="Glissé : lie cette note à la suivante" aria-label="Glissé vers la note suivante">GL</button></div>`).join("");
  root.classList.add("tb");
  root.innerHTML = `<svg width="0" height="0" class="tb-defs" aria-hidden="true"><defs>
      <linearGradient id="tbSkirt" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff"/><stop offset=".5" stop-color="#d2d5d7"/><stop offset="1" stop-color="#94989c"/></linearGradient>
      <radialGradient id="tbCap" cx=".36" cy=".3" r=".9"><stop offset="0" stop-color="#fff"/><stop offset=".6" stop-color="#eceded"/><stop offset="1" stop-color="#c3c6c9"/></radialGradient></defs></svg>
    <div class="tb-case"><div class="tb-top"><div class="tb-id"><strong>Basse acid</strong><span>Ligne de basse, 16 pas</span></div>
        <div class="tb-lcd"><i></i><span class="tb-name"></span><span class="tb-info"></span></div></div>
      <div class="tb-row"><div class="tb-wave"><b>${TB_P.wave[0]}</b><div role="group" aria-label="${TB_P.wave[1]}"><button type="button" data-sw="wave" data-v="0" title="Dent de scie" aria-label="Dent de scie"><svg viewBox="0 0 24 12" aria-hidden="true"><path d="M1 11 12 1v10L23 1v10"/></svg></button><button type="button" data-sw="wave" data-v="1" title="Carré" aria-label="Carré"><svg viewBox="0 0 24 12" aria-hidden="true"><path d="M1 11V1h7v10h7V1h8"/></svg></button></div></div>
        ${["tune", "cut", "res", "env", "decay", "acc", "drive", "slide"].map(k => knob(k)).join("")}</div>
      <div class="tb-row tb-mid">${knob("tempo", 1)}${knob("shuf")}<div class="tb-pats"><div class="tb-ph"><b>Motif</b>
          <button class="tb-b" type="button" data-do="left" title="Décaler le motif d'un pas vers la gauche" aria-label="Décaler vers la gauche">◀</button><button class="tb-b" type="button" data-do="right" title="Décaler le motif d'un pas vers la droite" aria-label="Décaler vers la droite">▶</button>
          <button class="tb-b" type="button" data-do="alea" title="Remplacer ce motif par un autre, tiré au sort (deux appuis)">Hasard</button><button class="tb-b" type="button" data-do="copy" aria-pressed="false" title="Copier ce motif : appuyer, puis choisir où le ranger">Copier</button><button class="tb-b" type="button" data-do="clear" title="Vider ce motif (deux appuis)">Vider</button></div>
        <div class="tb-pg" role="group" aria-label="Choisir le motif">${Array.from({length: 16}, (_, i) => `<button type="button" data-pat="${i + 1}" title="Motif ${i + 1}">${i + 1}</button>`).join("")}</div></div>${knob("level", 1)}</div>
      <div class="tb-seq">${steps}</div>
      <div class="tb-bed"><button class="tb-run" type="button" aria-pressed="false" title="Marche ou arrêt du motif"><i></i><b>Marche</b></button>
        <div class="tb-kb" tabindex="0" role="application" aria-label="Clavier de la basse : touches de l'ordinateur, de W à la virgule et de A à I" title="À la souris, au doigt, ou au clavier de l'ordinateur une fois cliqué (deux rangées de lettres)">${keys}</div>
        <div class="tb-opt"><div class="tb-sw"><b title="${TB_P.sync[1]}">${TB_P.sync[0]}</b><div role="group" aria-label="${TB_P.sync[1]}"><button class="tb-b" type="button" data-sw="sync" data-v="1">Oui</button><button class="tb-b" type="button" data-sw="sync" data-v="0">Non</button></div></div>
          <div class="tb-sw"><b title="${TB_P.kb[1]}">${TB_P.kb[0]}</b><div role="group" aria-label="${TB_P.kb[1]}"><button class="tb-b" type="button" data-sw="kb" data-v="1" title="Pendant que le motif tourne, une touche le transpose">Transpose</button><button class="tb-b" type="button" data-sw="kb" data-v="0" title="Une touche joue par-dessus le motif">Joue</button></div></div>
          ${spin("trans")}${spin("oct")}<div class="tb-sw"><b title="Longueur du motif">Pas</b><div role="group" aria-label="Longueur du motif"><button class="tb-b" type="button" data-len="-1" aria-label="Moins">−</button><output class="tb-len"></output><button class="tb-b" type="button" data-len="1" aria-label="Plus">+</button></div></div></div></div></div>`;
  for (const el of qa(".tb-d")) { K[el.dataset.tb] = el; gesture(el, el.dataset.tb, 190); }
  for (const b of qa("[data-sw]")) b.onclick = () => set(b.dataset.sw, +b.dataset.v);
  for (const b of qa("[data-up]")) b.onclick = () => { const k = b.dataset.up; set(k, lim(V[k] + +b.dataset.v, TB_P[k][2], TB_P[k][3])); };
  for (const b of qa("[data-len]")) b.onclick = () => { const n = lim(PAT.len + +b.dataset.len, 1, 16); if (n !== PAT.len) write(p => { p.len = n; }); };
  function show(k) {
    const el = K[k];
    if (el) {
      const t = txt(k);
      el.style.setProperty("--a", (-140 + 280 * pos(k, V[k])).toFixed(1) + "deg");
      el.nextElementSibling.textContent = t;
      el.setAttribute("aria-valuenow", V[k]); el.setAttribute("aria-valuetext", t);
    }
    for (const b of qa(`[data-sw="${k}"]`)) b.setAttribute("aria-pressed", +b.dataset.v === V[k]);
    for (const o of qa(`[data-o="${k}"]`)) o.textContent = txt(k);
    if (k === "tempo") info();
  }

  /* grille des pas */
  const cols = qa(".tb-s"), kind = x => x >> 8 & 3;
  const pick = i => { sel = i; draw(); };
  cols.forEach((c, i) => {
    q(".n", c).onclick = () => pick(sel === i ? -1 : i);
    q(".k", c).onclick = () => write(p => { p.steps[i] = p.steps[i] & ~768 | [1, 2, 0][kind(p.steps[i])] << 8; });
    q(".a", c).onclick = () => write(p => { p.steps[i] ^= TB_ACC; });
    q(".g", c).onclick = () => write(p => { p.steps[i] ^= TB_GLI; });
    gesture(q(".tb-p", c), "", 130, () => PAT.steps[i] & 127, v => write(p => { p.steps[i] = p.steps[i] & ~127 | v; if (kind(p.steps[i]) === TB_REST) p.steps[i] |= 256; }));
  });
  function draw() {
    cols.forEach((c, i) => {
      const x = PAT.steps[i], n = x & 127, k = kind(x), s = q(".tb-p", c), kb = q(".k", c);
      if (+c.dataset.k !== k || !kb.firstChild) { c.dataset.k = k; kb.innerHTML = `<svg viewBox="0 0 16 12" aria-hidden="true"><path d="${TB_KIND[k][1]}"/></svg>`; kb.title = TB_KIND[k][0]; kb.setAttribute("aria-label", TB_KIND[k][0]); }
      c.classList.toggle("off", i >= PAT.len); c.classList.toggle("sel", i === sel); c.classList.toggle("ac", k === 1 && !!(x & TB_ACC));
      q(".n", c).setAttribute("aria-pressed", i === sel);
      s.style.setProperty("--y", ((n - TB_LOW) / (TB_HIGH - TB_LOW)).toFixed(3)); s.firstElementChild.textContent = name(n);
      s.setAttribute("aria-valuenow", n); s.setAttribute("aria-valuetext", name(n));
      q(".a", c).setAttribute("aria-pressed", !!(x & TB_ACC)); q(".g", c).setAttribute("aria-pressed", !!(x & TB_GLI));
    });
    q(".tb-len").textContent = PAT.len;
  }

  /* motifs */
  const DO = {}, twice = b => { if (b.dataset.arm) { delete b.dataset.arm; b.setAttribute("aria-pressed", false); return true; } b.dataset.arm = 1; b.setAttribute("aria-pressed", true); setTimeout(() => { delete b.dataset.arm; b.setAttribute("aria-pressed", false); }, 3000); return false; };
  const setCopy = on => { copy = on; q("[data-do=copy]").setAttribute("aria-pressed", on); q(".tb-pg").classList.toggle("arm", on); };
  DO.left = () => write(p => { p.steps.splice(p.len - 1, 0, p.steps.shift()); });
  DO.right = () => write(p => { p.steps.unshift(p.steps.splice(p.len - 1, 1)[0]); });
  DO.alea = b => { if (twice(b)) { last = -1e9; push({alea: PAT.n}); } };
  DO.clear = b => { if (twice(b)) write(p => { p.steps = Array(16).fill(36); p.len = 16; }); };
  DO.copy = () => setCopy(!copy);
  for (const b of qa("[data-do]")) b.onclick = () => DO[b.dataset.do](b);
  for (const b of qa("[data-pat]")) b.onclick = () => { const n = +b.dataset.pat, c = copy ? {copy: n} : {pattern: n}; setCopy(false); last = -1e9; push(c); };
  q(".tb-run").onclick = () => push({run: st && st.run ? 0 : 1});

  /* voyant du pas joué : calculé ici entre deux relevés, d'après la position donnée par le Pi */
  let ref = null, lamp = -1;
  const phase = () => ref.at + (performance.now() - ref.t) * V.tempo / 15000;
  function light() {
    let i = -1;
    if (ref && st && st.run && st.play === PAT.n) { const p = phase(); if (p >= 0) i = Math.floor(p) % st.plen; }
    if (i !== lamp) { if (cols[lamp]) cols[lamp].classList.remove("now"); if (cols[i]) cols[i].classList.add("now"); lamp = i; }
  }
  setInterval(() => { if (!document.hidden && (lamp >= 0 || (st && st.run))) light(); }, 25);

  /* clavier : la liste des touches tenues part à chaque changement, et chaque seconde (page fermée : le Pi les relâche seul) */
  const held = new Map(), kb = q(".tb-kb");               // origine (doigt ou touche de l'ordinateur) -> note
  let vel = 0.7;
  const lit = () => { const on = new Set([...held.values(), ...((st && st.keys) || [])]); for (const i of kb.children) i.classList.toggle("on", on.has(+i.dataset.n)); };
  const sendKeys = () => push({keys: [...new Set(held.values())], vel, id});
  function hold(src, n) {
    if (held.get(src) === n || (n === undefined && !held.has(src))) return;
    const first = !held.has(src);
    if (n === undefined) held.delete(src); else { held.delete(src); held.set(src, n); }
    lit();
    if (sel >= 0 && first) { const i = sel; sel = (sel + 1) % PAT.len; write(p => { p.steps[i] = p.steps[i] & ~895 | 256 | lim(n + 12 * V.oct, TB_LOW, TB_HIGH); }); }
    if (sel < 0 || !(st && st.run) || n === undefined) sendKeys();          // pas choisi : la touche l'écrit ; motif à l'arrêt, elle s'entend aussi
  }
  const under = e => { const el = document.elementFromPoint(e.clientX, e.clientY); if (!el || el.parentElement !== kb) return;
    const r = el.getBoundingClientRect(); vel = +lim(0.4 + 0.6 * (e.clientY - r.top) / r.height, 0.3, 1).toFixed(2); return +el.dataset.n; };      // tout en bas de la touche : accentuée
  kb.addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); kb.focus({preventScroll: true}); kb.setPointerCapture(e.pointerId); hold(e.pointerId, under(e)); });
  kb.addEventListener("pointermove", e => { if (held.has(e.pointerId)) { const n = under(e); if (n !== undefined) hold(e.pointerId, n); } });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) kb.addEventListener(ev, e => hold(e.pointerId));
  kb.addEventListener("contextmenu", e => e.preventDefault());
  kb.addEventListener("keydown", e => { const i = TB_KEYS.indexOf(e.code); if (i < 0 || e.ctrlKey || e.metaKey || e.altKey) return; e.preventDefault(); if (!e.repeat) { vel = e.shiftKey ? 1 : 0.7; hold(e.code, lo + i); } });
  kb.addEventListener("keyup", e => hold(e.code));
  const drop = () => { if (held.size) { held.clear(); lit(); sendKeys(); } };
  kb.addEventListener("blur", drop);
  window.addEventListener("blur", drop);
  document.addEventListener("visibilitychange", () => { if (document.hidden) drop(); });
  setInterval(() => { if (!busy && held.size) sendKeys(); }, 1000);

  /* sons : le groupe commun aux cartes ; Rec puis un numéro : y ranger les réglages en cours */
  const pre = opt.pre;
  function rec(on) { arm = on; clearTimeout(armT); if (on) armT = setTimeout(() => rec(false), 8000); info(); }
  if (pre) {
    pre.innerHTML = Array.from({length: 8}, (_, i) => `<button type="button" data-n="${i + 1}">${i + 1}</button>`).join("")
      + `<button type="button" class="prerec" aria-pressed="false" title="Enregistrer : appuyer sur Rec, puis sur le numéro où ranger les réglages en cours (Rec de nouveau, ou Échap : annuler)"><i></i>Rec</button>`;
    q(".prerec", pre).onclick = () => rec(!arm);
    for (const b of qa("[data-n]", pre)) b.onclick = () => { const n = +b.dataset.n, c = arm ? {save: n} : {preset: n}; rec(false); last = -1e9; push(c); };
  }
  document.addEventListener("keydown", e => { if (e.key !== "Escape") return; if (arm) rec(false); if (copy) setCopy(false); if (sel >= 0) pick(-1); });
  function info() {
    const n = st ? st.preset : 0, names = st ? st.names : [], run = !!(st && st.run);
    q(".tb-lcd i").textContent = String(PAT.n).padStart(2, "0") + " " + txt("tempo");
    q(".tb-name").textContent = arm ? "Choisir le numéro…" : n ? names[n - 1] : "Réglage modifié";
    q(".tb-info").textContent = st ? st.hint || st.kbd : "";
    q(".tb-lcd").classList.toggle("warn", !!(st && st.hint));
    q(".tb-run").setAttribute("aria-pressed", run); q(".tb-run b").textContent = run ? "Arrêt" : "Marche";
    for (const b of qa("[data-pat]")) {
      const i = +b.dataset.pat, on = i === PAT.n;
      b.setAttribute("aria-current", on); b.classList.toggle("has", !st || !!st.used[i - 1]);
      b.classList.toggle("play", run && i === st.play); b.classList.toggle("wait", run && on && i !== st.play);
    }
    if (!pre) return;
    pre.classList.toggle("arm", arm);
    q(".prerec", pre).setAttribute("aria-pressed", arm);
    for (const b of qa("[data-n]", pre)) { const i = +b.dataset.n; b.setAttribute("aria-current", i === n); b.title = names[i - 1] ? `${i}. ${names[i - 1]}` : `Préréglage ${i}`; }
  }
  function update(s, mine) {                               // état du Pi : suivi sauf pendant un geste d'ici
    st = s;
    if (!drag && !busy && (mine || performance.now() - last > 1200)) {
      for (const k in V) if (typeof s.v[k] === "number" && s.v[k] !== V[k]) { V[k] = s.v[k]; show(k); }
      if (s.pat !== PAT.n) sel = -1;
      PAT = {n: s.pat, len: s.len, steps: s.steps.slice()};
      draw();
    }
    if (s.run && s.at >= 0) {
      const t = performance.now(), at = s.at + (s.age || 0) * V.tempo / 15;
      if (!ref || Math.abs(phase() - at) > 0.3) ref = {at, t}; else ref = {at: phase() + 0.2 * (at - phase()), t};
    } else ref = null;
    info(); lit(); light();
  }
  for (const k in V) show(k);
  draw(); info();
  return {update, push, el: K};
}
