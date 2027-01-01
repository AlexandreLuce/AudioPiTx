/* ---------- Sampler (plugin) : façade dessinée ici, prévue pour la page du plugin et pour une carte de la console ----------
 * Source : plugins/sampler/panneau.js et panneau.css d'AP-Plugins.
 * Mpc(boîte, {send, fail}) : send(commande) rend une promesse de l'état ; .update(état) ; .rev() : ce qu'elle a déjà reçu */
// réglage : [nom, description, minimum, maximum, pas, valeur de départ, couleur] ; mêmes bornes que main.py (PARAMS, puis PAD)
const MP_P = {
  tempo: ["Tempo", "Tempo du sampler, en noires par minute", 30, 300, 0.5, 90, "d"],
  swing: ["Balancement", "Balancement : retard d'une croche ou d'une double croche sur deux ; 50, régulier ; 66, ternaire", 50, 75, 1, 50, "d"],
  level: ["Volume", "Volume du sampler (crête, dBFS)", -60, -3, 0.5, -12, "r"],
  keep: ["Tempo gardé", "Garder le même tempo quand on change de programme", 0, 1, 1, 0],
  sync: ["Synchro", "Même tempo que les autres instruments synchronisés, et départ au début de leur mesure", 0, 1, 1, 0],
  quant: ["Quantification", "Les frappes sont ramenées sur cette grille à la lecture ; on peut en changer après coup", 0, 48, 1, 24],
  bars: ["Mesures", "Longueur de la séquence, en mesures à quatre temps", 1, 4, 1, 2],
};
const MP_PAD = {
  sound: ["Son", "Son joué par ce pad", -1, 127, 1, -1], vol: ["Niveau", "Volume du pad", 0, 100, 1, 80, "d"], tune: ["Hauteur", "Hauteur du pad, en demi-tons", -24, 24, 0.1, 0, "d"],
  hold: ["Jeu", "Façon de jouer le son", 0, 1, 1, 0], group: ["Groupe", "Les pads d'un même groupe se coupent l'un l'autre", 0, 16, 1, 0],
  start: ["Début", "Début du son", 0, 4194304, 1, 0], end: ["Fin", "Fin du son", 0, 4194304, 1, 0], loop: ["Boucle", "Retour de la boucle, pour un son tenu", -1, 4194304, 1, -1],
};
const MP_K = Object.keys(MP_PAD), MP_CTRL = {pvol: "Niveau du pad choisi", ptune: "Hauteur du pad choisi", swing: MP_P.swing[0], tempo: MP_P.tempo[0], level: MP_P.level[0]};
const MP_Q = [[0, "Libre", "Comme joué"], [48, "1/8", "Croches"], [32, "1/8 T", "Croches en triolet"], [24, "1/16", "Doubles croches"], [16, "1/16 T", "Doubles croches en triolet"], [12, "1/32", "Triples croches"]];
function Mpc(root, opt) {
  const V = {}, K = {}, q = (s, e = root) => e.querySelector(s), qa = (s, e = root) => [...e.querySelectorAll(s)];
  const loc = {en: "en-GB", de: "de-DE"}[window.APX_LANG && window.APX_LANG.lang] || "fr-FR";
  const num = (v, d) => v.toLocaleString(loc, {minimumFractionDigits: d, maximumFractionDigits: d}).replace("-", "−");
  const lim = (v, a, b) => Math.min(b, Math.max(a, v)), esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
  for (const k in MP_P) V[k] = MP_P[k][5];
  let st = null, last = -1e9, drag = 0, sel = 0, bank = 0, bar = 0, full = false, force = 100, copy = "", hits = null, off = Infinity, lit = -1, rev = 0;
  let pads = Array.from({length: 64}, () => MP_K.map(k => MP_PAD[k][5])), events = [], sounds = [], wave = [];
  const label = n => "ABCD"[n >> 4] + String((n & 15) + 1).padStart(2, "0"), get = (k, n = sel) => pads[n][MP_K.indexOf(k)];
  const G = () => V.quant || 24, cells = () => 384 / G(), total = () => V.bars * cells(), at = t => Math.floor((2 * t + G()) / (2 * G())) % total();

  /* commandes : une à la fois, dans l'ordre ; les réglages qui attendent se regroupent, les frappes jamais */
  const queue = [];
  let busy = false;
  async function push(c) {
    const t = queue[queue.length - 1];
    if (c.set && t && t.set) Object.assign(t.set, c.set);
    else if (c.pad && t && t.pad && t.pad[0] === c.pad[0]) Object.assign(t.pad[1], c.pad[1]);
    else queue.push(c);
    if (busy) return;
    busy = true;
    let r = null;
    while (queue.length) {
      try { r = await opt.send(queue.shift()); } catch (e) { r = null; rev = 0; last = -1e9; if (opt.fail) opt.fail(e); }
    }
    busy = false;
    if (r && r.v) update(r, true);
  }
  const spec = k => k[0] === "." ? MP_PAD[k.slice(1)] : MP_P[k], value = k => k[0] === "." ? get(k.slice(1)) : V[k];      // « .vol » : réglage du pad choisi
  function set(k, v) {
    if (value(k) === v) return;
    last = performance.now();
    if (k[0] === ".") { pads[sel][MP_K.indexOf(k.slice(1))] = v; push({pad: [sel, {[k.slice(1)]: v}]}); } else { V[k] = v; push({set: {[k]: v}}); }
    show(k);
  }

  /* bouton : glisser de haut en bas, molette, flèches, double clic */
  const pos = (k, v) => (v - spec(k)[2]) / (spec(k)[3] - spec(k)[2]);
  const val = (k, x) => { const [, , a, b, s] = spec(k); return +(Math.round((a + (b - a) * lim(x, 0, 1)) / s) * s).toFixed(2); };
  const txt = (k, v = value(k)) => k === "level" ? num(v, 1) + " dB" : k === "swing" ? num(v, 0) + " %" : k === "tempo" ? num(v, v % 1 ? 1 : 0) : k === ".tune" ? (v > 0 ? "+" : "") + num(v, v % 1 ? 1 : 0) : num(v, 0);
  const xy = (a, r) => [50 + r * Math.sin(a * Math.PI / 180), 50 - r * Math.cos(a * Math.PI / 180)].map(v => v.toFixed(1));
  function dial(c) {
    let s = "";
    for (let i = 0; i <= 10; i++) { const [x, y] = xy(-140 + 28 * i, 41), [u, w] = xy(-140 + 28 * i, 48); s += `M${x} ${y}L${u} ${w}`; }
    return `<svg viewBox="0 0 100 100" aria-hidden="true"><path class="t" d="${s}"/><circle class="o" cx="50" cy="53" r="34"/><circle class="s ${c}" cx="50" cy="50" r="34"/><g class="r"><circle class="c" cx="50" cy="50" r="26"/><path class="p" d="M50 18V40"/></g></svg>`;
  }
  function gesture(el, k) {
    let g = null, acc = 0;
    const step = (n, fine) => { const p = spec(k); set(k, val(k, pos(k, lim(value(k) + n * (fine ? p[4] : k === ".tune" ? 1 : Math.max(p[4], (p[3] - p[2]) / 50)), p[2], p[3])))); };
    el.addEventListener("pointerdown", e => { if (e.button) return; el.setPointerCapture(e.pointerId); e.preventDefault(); el.focus({preventScroll: true}); g = {y: e.clientY, x: pos(k, value(k))}; drag++; });
    el.addEventListener("pointermove", e => { if (!g) return; const d = (g.y - e.clientY) / 170 / (e.shiftKey ? 8 : 1); g.y = e.clientY; g.x = lim(g.x + d, 0, 1); let v = val(k, g.x); if (k === ".tune" && !e.shiftKey) v = Math.round(v); set(k, v); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(ev, () => { if (g) { g = null; drag--; } });
    el.addEventListener("wheel", e => { if (document.activeElement !== el) return; e.preventDefault(); acc += e.deltaY; if (Math.abs(acc) < 30) return; step(acc < 0 ? 1 : -1, e.shiftKey); acc = 0; }, {passive: false});
    el.addEventListener("dblclick", () => set(k, spec(k)[5]));
    el.addEventListener("keydown", e => {
      const n = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5}[e.key];
      if (n) step(n, e.shiftKey); else if (e.key === "Home") set(k, spec(k)[2]); else if (e.key === "End") set(k, spec(k)[3]); else return;
      e.preventDefault();
    });
  }
  const knob = k => { const p = spec(k); return `<div class="mp-k"><b>${p[0]}</b><div class="mp-d" tabindex="0" role="slider" data-mp="${k}" aria-label="${p[1]}" title="${p[1]}" aria-valuemin="${p[2]}" aria-valuemax="${p[3]}">${dial(p[6])}</div><output></output></div>`; };
  const seg = (k, l) => `<div class="mp-sw"><b title="${spec(k)[1]}">${spec(k)[0]}</b><div role="group" aria-label="${spec(k)[1]}">${l.map(([v, t, tip]) => `<button type="button" data-sw="${k}" data-v="${v}"${tip ? ` title="${tip}"` : ""}>${t}</button>`).join("")}</div></div>`;
  const act = (id, t, tip) => `<button type="button" class="mp-b" data-act="${id}" title="${tip}">${t}</button>`;
  root.classList.add("mp");
  root.innerHTML = `<div class="mp-case">
    <div class="mp-top"><div class="mp-logo"><b>Sampler</b><span>64 pads</span></div>
      <button type="button" class="mp-lcd" title="Renommer le programme"><span class="mp-name"><i></i><span></span></span><span class="mp-info"></span></button>
      <div class="mp-main">${knob("tempo")}${knob("swing")}${knob("level")}</div></div>
    <div class="mp-mid">
      <div class="mp-left"><div class="mp-banks"><div class="mp-sw"><div role="group" aria-label="Banque de pads">${[0, 1, 2, 3].map(b => `<button type="button" data-bank="${b}" title="Banque de pads ${"ABCD"[b]}">${"ABCD"[b]}</button>`).join("")}</div></div>
          ${act("full", "Force au plus", "Toutes les frappes à la force la plus grande ; sinon, plus bas sur le pad, plus fort")}</div>
        <div class="mp-pads">${[12, 13, 14, 15, 8, 9, 10, 11, 4, 5, 6, 7, 0, 1, 2, 3].map(i => `<button type="button" data-pad="${i}"><i></i><b></b><span></span></button>`).join("")}</div></div>
      <div class="mp-edit"><div class="mp-line"><b class="mp-id"></b><select class="mp-snd" aria-label="Son joué par ce pad"></select></div>
        <div class="mp-wave"><svg viewBox="0 0 160 100" preserveAspectRatio="none" aria-hidden="true"><path class="w"/><rect class="x a" y="0" height="100"/><rect class="x b" y="0" height="100"/></svg>
          ${["start", "end", "loop"].map(k => `<div class="mp-h ${k}" data-h="${k}" tabindex="0" role="slider" aria-label="${MP_PAD[k][1]}" title="${MP_PAD[k][1]}"><b>${{start: "D", end: "F", loop: "B"}[k]}</b></div>`).join("")}</div>
        <div class="mp-times"></div>
        <div class="mp-line mp-set">${knob(".vol")}${knob(".tune")}<div class="mp-col">${seg(".hold", [[0, "Une fois", "Joué jusqu'au bout, même relâché"], [1, "Tenu", "S'arrête quand le pad est relâché"]])}
          <div class="mp-row2"><button type="button" class="mp-b" data-act="loop" title="Un son tenu tourne entre le repère B et la fin">Boucle</button>
          <label class="mp-g" title="${MP_PAD.group[1]}"><b>${MP_PAD.group[0]}</b><select>${Array.from({length: 17}, (_, i) => `<option value="${i}">${i || "—"}</option>`).join("")}</select></label></div></div></div>
        <div class="mp-line mp-cut"><b title="Partager le son de ce pad en parts égales, une par pad, et écrire la séquence qui le rejoue">Découper en</b><select class="mp-n" aria-label="Nombre de tranches">${[2, 4, 8, 16].map(n => `<option${n === 16 ? " selected" : ""}>${n}</option>`).join("")}</select>
          <b>vers</b><select class="mp-to" aria-label="Banque où ranger les tranches">${[..."ABCD"].map((b, i) => `<option value="${i * 16}"${i === 2 ? " selected" : ""}>${b}</option>`).join("")}</select>
          ${act("slice", "Découper", "Remplace ces pads et la séquence ; « Annuler » les rend (deux appuis)")}${act("padcopy", "Copier le pad", "Copier ce pad : frapper ensuite celui qui le reçoit")}</div></div></div>
    <div class="mp-seq"><button type="button" class="mp-go" aria-pressed="false" title="Lecture / arrêt"><i></i><b>Start / Stop</b></button>
      <button type="button" class="mp-go rec" data-act="rec" aria-pressed="false" title="Enregistrer : les frappes s'ajoutent à la séquence, avec leur force"><i></i><b>Rec</b></button>
      ${seg("quant", MP_Q)}${seg("bars", [[1, "1"], [2, "2"], [3, "3"], [4, "4"]])}
      <div class="mp-acts">${act("undo", "Annuler", "Revenir à avant l'enregistrement ou le dernier changement d'ensemble ; un second appui le rétablit")}${act("tap", "Tap", "Taper au rythme : le tempo suit")}${act("keep", "Tempo gardé", MP_P.keep[1])}${act("sync", MP_P.sync[0], MP_P.sync[1])}</div></div>
    <div class="mp-gridbar"><div class="mp-sw"><b>Mesure montrée</b><div role="group" aria-label="Mesure montrée">${[0, 1, 2, 3].map(i => `<button type="button" data-bar="${i}">${i + 1}</button>`).join("")}</div></div>
      <div class="mp-sw"><b title="Force des frappes posées dans la grille">Force posée</b><div role="group" aria-label="Force des frappes posées dans la grille">${[[50, "Douce"], [100, "Moyenne"], [127, "Forte"]].map(([v, t]) => `<button type="button" data-force="${v}">${t}</button>`).join("")}</div></div>
      <div class="mp-acts">${act("erase", "Effacer le pad", "Retirer le pad choisi de toute la séquence (deux appuis)")}${act("clear", "Vider", "Vider la séquence (deux appuis)")}${act("double", "Doubler", "Deux fois plus de mesures, la seconde moitié copiée de la première")}</div></div>
    <div class="mp-grid" tabindex="0" role="application" aria-label="Séquence : flèches pour se déplacer, espace pour poser ou retirer une frappe"></div>
    <div class="mp-progs"><div class="mp-plist" role="group" aria-label="Programmes">${Array.from({length: 16}, (_, i) => `<button type="button" data-prog="${i + 1}"><b>${i + 1}</b><span></span></button>`).join("")}</div>
      <div class="mp-acts">${act("copy", "Copier", "Copier ce programme : choisir ensuite celui qui le reçoit")}${act("restore", "Usine", "Remettre ce programme comme à l'usine (deux appuis)")}</div></div></div>`;
  for (const el of qa(".mp-d")) { K[el.dataset.mp] = el; gesture(el, el.dataset.mp); }
  for (const b of qa("[data-sw]")) b.onclick = () => { set(b.dataset.sw, +b.dataset.v); paint(); };
  for (const b of qa("[data-bank]")) b.onclick = () => { bank = +b.dataset.bank; paint(); };
  for (const b of qa("[data-bar]")) b.onclick = () => { bar = +b.dataset.bar; paint(); };
  for (const b of qa("[data-force]")) b.onclick = () => { force = +b.dataset.force; paint(); };

  function show(k) {
    const el = K[k], v = value(k);
    if (el) {
      el.style.setProperty("--a", (-140 + 280 * pos(k, v)).toFixed(1) + "deg");
      el.nextElementSibling.textContent = txt(k);
      el.setAttribute("aria-valuenow", v); el.setAttribute("aria-valuetext", txt(k));
    }
    for (const b of qa(`[data-sw="${k}"]`)) b.setAttribute("aria-pressed", +b.dataset.v === v);
  }

  /* pads : plus bas sur le pad, plus fort ; plusieurs doigts à la fois */
  const fingers = new Map();
  function flash(n) { if (n >> 4 !== bank) return; const e = q(`[data-pad="${n & 15}"]`); e.classList.remove("hit"); void e.offsetWidth; e.classList.add("hit"); }
  function choose(n) { if (sel !== n) { sel = n; wave = []; last = performance.now(); push({sel: n}); } }
  function strike(n, vel) {
    if (copy === "pad") { copy = ""; if (n !== sel) { last = -1e9; push({padcopy: [sel, n]}); } return paint(); }
    push({hit: [n, vel]});
    choose(n); flash(n); paint();
  }
  for (const b of qa("[data-pad]")) {
    const n = () => bank * 16 + +b.dataset.pad;
    b.addEventListener("pointerdown", e => {
      if (e.button) return;
      const r = b.getBoundingClientRect(), p = n();
      e.preventDefault(); b.focus({preventScroll: true}); b.setPointerCapture(e.pointerId);
      if (copy !== "pad") fingers.set(e.pointerId, p);
      strike(p, full ? 127 : Math.round(lim(40 + 95 * (e.clientY - r.top) / r.height, 40, 127)));
    });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, e => { const p = fingers.get(e.pointerId); if (p === undefined) return; fingers.delete(e.pointerId); push({hit: [p, 0]}); });      // toujours : seul le moteur sait si le son est tenu
    b.addEventListener("contextmenu", e => e.preventDefault());
    b.addEventListener("click", e => { if (e.detail) return; const p = n(); strike(p, full ? 127 : 100); setTimeout(() => push({hit: [p, 0]}), 400); });      // au clavier de l'ordinateur
  }

  /* pad choisi : son, forme d'onde et ses trois repères */
  const size = () => { const s = sounds[get("sound")]; return s ? s[1] : 0; }, end = () => { const e = get("end"), n = size(); return e > 0 && e < n ? e : n; };
  q(".mp-snd").onchange = e => { last = -1e9; push({pad: [sel, {sound: +e.target.value}]}); };
  q(".mp-g select").onchange = e => set(".group", +e.target.value);
  for (const h of qa("[data-h]")) {
    const k = h.dataset.h, box = q(".mp-wave");
    const move = v => {
      const n = size(), s = get("start"), e = end();
      if (!n) return;
      v = Math.round(k === "start" ? lim(v, 0, e - 64) : k === "end" ? lim(v, s + 64, n) : lim(v, 0, e - 64));
      set("." + k, k === "end" && v >= n ? 0 : v); shape();
    };
    let on = false;
    h.addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); h.focus({preventScroll: true}); h.setPointerCapture(e.pointerId); on = true; drag++; });
    h.addEventListener("pointermove", e => { if (!on) return; const r = box.getBoundingClientRect(); move((e.clientX - r.left) / r.width * size()); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) h.addEventListener(ev, () => { if (on) { on = false; drag--; } });
    h.addEventListener("dblclick", () => { if (size()) { set("." + k, k === "loop" ? get("start") : 0); shape(); } });
    h.addEventListener("keydown", e => {
      const n = {ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1}[e.key];
      if (!n) return;
      e.preventDefault(); move((k === "end" ? end() : get(k)) + n * (e.shiftKey ? 48 : size() / 200));
    });
  }
  function shape() {
    const n = size(), s = get("start"), e = end(), l = get("loop"), looped = get("hold") && l >= 0, x = v => n ? 100 * v / n : 0, ms = v => num(v / 48, 0) + " ms";
    q(".mp-wave .w").setAttribute("d", wave.length ? "M0 50" + wave.map((v, i) => `L${i + .5} ${50 - v * .48}`).join("") + "L160 50" + wave.map((v, i) => `L${159.5 - i} ${50 + wave[159 - i] * .48}`).join("") + "Z" : "M0 50H160");
    const [a, b] = qa(".mp-wave .x");
    a.setAttribute("x", 0); a.setAttribute("width", 1.6 * x(s)); b.setAttribute("x", 1.6 * x(e)); b.setAttribute("width", Math.max(0, 160 - 1.6 * x(e)));
    for (const [k, v] of [["start", s], ["end", e], ["loop", l]]) {
      const h = q(`[data-h="${k}"]`);
      h.hidden = !n || k === "loop" && !looped; h.style.left = x(Math.max(0, v)) + "%";
      h.setAttribute("aria-valuemin", 0); h.setAttribute("aria-valuemax", n); h.setAttribute("aria-valuenow", Math.max(0, v)); h.setAttribute("aria-valuetext", ms(Math.max(0, v)));
    }
    q(".mp-times").textContent = n ? `${ms(s)} → ${ms(e)}${looped ? ` ↺ ${ms(l)}` : ""}` : "";
  }

  /* grille : un appui pose ou retire ; glisser continue le geste, ou allonge la note d'un pad tenu */
  const grid = q(".mp-grid");
  let made = "", brush = null, spot = [0, 0], edited = false;
  const row = r => bank * 16 + 15 - r;                                    // pad 1 en bas, comme sur les pads
  function lay() {
    const n = cells(), key = n + ":" + bank;
    if (key === made) return;
    made = key;
    grid.style.setProperty("--n", n);
    grid.innerHTML = Array.from({length: 16}, (_, r) => `<b data-r="${r}"></b>` + Array.from({length: n}, (_, c) => `<i data-c="${r},${c}"${Math.floor(c * 4 / n) & 1 ? ' class="z"' : ""}></i>`).join("")).join("");
  }
  const find = (p, i) => events.find(e => e[1] === p && e[0] < V.bars * 384 && at(e[0]) === i);
  function mark(p, i, vel, len) {
    const g = G();
    if (i >= total() || vel && len === undefined && find(p, i)) return;
    events = events.filter(e => !(e[1] === p && e[0] < V.bars * 384 && at(e[0]) === i));
    if (vel) events.push([i * g, p, vel, (len || 1) * g]);
    last = performance.now();
    const t = queue[queue.length - 1], c = {cell: [p, i, vel, len || 1]};
    if (t && t.cell && t.cell[0] === p && t.cell[1] === i) queue.pop();   // la même case, encore en attente : seule la dernière compte
    push(c); paint();
  }
  const under = e => { const t = document.elementFromPoint(e.clientX, e.clientY), b = t && t.closest("[data-c]"); return b && root.contains(b) ? b.dataset.c.split(",").map(Number) : null; };
  function begin(r, c) { const p = row(r), i = bar * cells() + c, on = !find(p, i); choose(p); mark(p, i, on ? force : 0); return {r, c, p, i, on, held: on && !!get("hold", p), len: 1}; }
  grid.addEventListener("pointerdown", e => {
    const u = under(e), b = e.target.closest("[data-r]");
    if (e.button) return;
    edited = false; paint();
    if (b) return strike(row(+b.dataset.r), 100);
    if (!u) return;
    e.preventDefault(); drag++; grid.setPointerCapture(e.pointerId); spot = u; brush = begin(...u);
  });
  grid.addEventListener("pointermove", e => {
    const u = brush && under(e);
    if (!u) return;
    if (brush.held) { const l = lim(u[1] - brush.c + 1, 1, total() - brush.i); if (l !== brush.len) { brush.len = l; mark(brush.p, brush.i, force, l); } }
    else if (u[0] === brush.r) mark(brush.p, bar * cells() + u[1], brush.on ? force : 0);
  });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) grid.addEventListener(ev, () => { if (brush) { brush = null; drag--; } });
  grid.addEventListener("keydown", e => {
    const d = {ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1]}[e.key];
    if (d) spot = [lim(spot[0] + d[0], 0, 15), lim(spot[1] + d[1], 0, cells() - 1)]; else if (e.key === " " || e.key === "Enter") begin(...spot); else return;
    e.preventDefault(); edited = true; paint();
  });

  /* transport, programmes */
  q(".mp-go").onclick = () => push({run: st && st.run ? 0 : 1});
  q(".mp-lcd").onclick = () => { if (!st) return; const n = prompt("Nom du programme", st.names[st.prog - 1]); if (n && n.trim()) push({name: n.trim().slice(0, 24)}); };
  for (const b of qa("[data-prog]")) b.onclick = () => { const n = +b.dataset.prog; last = -1e9; push(copy === "prog" ? {copy: n} : {prog: n}); copy = ""; paint(); };
  let armed = null, armT = 0;
  const arm = b => { clearTimeout(armT); if (armed) armed.classList.remove("arm"); armed = b; if (b) { b.classList.add("arm"); armT = setTimeout(() => arm(null), 3000); } };
  const DO = {rec: () => push({rec: -1}), tap: () => push({tap: 1}), keep: () => { set("keep", V.keep ? 0 : 1); paint(); }, sync: () => { set("sync", V.sync ? 0 : 1); paint(); }, full: () => { full = !full; paint(); }, undo: () => { last = -1e9; push({undo: 1}); },
    double: () => { last = -1e9; push({double: 1}); }, copy: () => { copy = copy === "prog" ? "" : "prog"; paint(); }, padcopy: () => { copy = copy === "pad" ? "" : "pad"; paint(); },
    loop: () => { const on = get("loop") < 0 || !get("hold"); last = performance.now(); if (on) set(".hold", 1); set(".loop", on ? get("start") : -1); paint(); }};
  const SURE = {slice: () => ({slice: [sel, +q(".mp-n").value, +q(".mp-to").value, 1]}), erase: () => ({erase: sel}), clear: () => ({clear: 1}), restore: () => ({restore: 1})};      // deux appuis
  for (const b of qa("[data-act]")) b.onclick = () => {
    const a = b.dataset.act;
    if (DO[a]) return DO[a]();
    if (armed !== b) return arm(b);
    arm(null); last = -1e9; push(SURE[a]());
  };

  /* tête de lecture : la position donnée par le Pi, prolongée ici entre deux relevés. Les horloges diffèrent : le plus petit écart vu fait foi */
  function lamps() {
    const s = st && st.seq, x = s && s.prog === st.prog ? (s.x + (Date.now() / 1000 - off - st.t) * s.rate) % s.len : -1, here = x < 0 ? -1 : Math.floor(x / G());
    if (here === lit) return;
    lit = here;
    const c = here - bar * cells();
    for (const e of qa(".now", grid)) e.classList.remove("now");
    if (here >= 0 && c >= 0 && c < cells()) for (const e of qa(`[data-c$=",${c}"]`, grid)) e.classList.add("now");
    for (const b of qa("[data-bar]")) b.classList.toggle("live", here >= 0 && +b.dataset.bar === Math.floor(here / cells()));
  }
  (function tick() { requestAnimationFrame(tick); if (st && (st.seq || lit >= 0) && root.offsetParent) lamps(); })();

  function paint() {
    bar = Math.min(bar, V.bars - 1);
    lay();
    for (const b of qa("[data-pad]")) {
      const n = bank * 16 + +b.dataset.pad, s = sounds[get("sound", n)];
      b.classList.toggle("sel", n === sel); b.classList.toggle("none", !s);
      b.children[1].textContent = label(n); b.children[2].textContent = s ? s[0] : "";
      b.setAttribute("aria-label", label(n) + (s ? " : " + s[0] : ""));
    }
    const n = cells(), base = bar * n;
    for (const e of qa("[data-r]", grid)) { const p = row(+e.dataset.r), s = sounds[get("sound", p)]; e.textContent = s ? s[0] : label(p); e.classList.toggle("on", p === sel); }
    for (const c of qa("[data-c].x,[data-c].l,[data-c].cur", grid)) { c.classList.remove("x", "l", "cur"); c.style.removeProperty("--f"); }
    for (const [t, p, v, d] of events) {
      if (p >> 4 !== bank || t >= V.bars * 384) continue;
      const i = at(t) - base, r = 15 - (p & 15);
      if (i >= 0 && i < n) { const c = q(`[data-c="${r},${i}"]`, grid); c.classList.add("x"); c.style.setProperty("--f", (.35 + .65 * v / 127).toFixed(2)); }
      if (get("hold", p)) for (let j = Math.max(0, i + 1); j < Math.min(n, i + Math.round(d / G())); j++) q(`[data-c="${r},${j}"]`, grid).classList.add("l");
    }
    if (edited) { const c = q(`[data-c="${spot}"]`, grid); if (c) c.classList.add("cur"); }
    for (const b of qa("[data-bar]")) { b.disabled = +b.dataset.bar >= V.bars; b.setAttribute("aria-pressed", +b.dataset.bar === bar); }
    for (const b of qa("[data-bank]")) b.setAttribute("aria-pressed", +b.dataset.bank === bank);
    for (const b of qa("[data-force]")) b.setAttribute("aria-pressed", +b.dataset.force === force);
    q(".mp-id").textContent = label(sel);
    const S = q(".mp-snd");
    if (S.options.length !== sounds.length + 1) S.innerHTML = `<option value="-1">—</option>` + sounds.map((s, i) => `<option value="${i}">${esc(s[0])}</option>`).join("");
    if (document.activeElement !== S) S.value = get("sound") < sounds.length ? get("sound") : -1;
    q(".mp-g select").value = get("group");
    for (const k of [".vol", ".tune", ".hold"]) show(k);
    shape();
    q(".mp-case").classList.toggle("copy", copy === "prog"); q(".mp-case").classList.toggle("padcopy", copy === "pad");
    q(".mp-go").setAttribute("aria-pressed", !!(st && st.run));
    for (const [a, on] of [["rec", st && st.rec], ["keep", V.keep], ["sync", V.sync], ["full", full], ["copy", copy === "prog"], ["padcopy", copy === "pad"], ["loop", get("hold") && get("loop") >= 0]]) q(`[data-act="${a}"]`).setAttribute("aria-pressed", !!on);
    q('[data-act="undo"]').disabled = !(st && st.undo); q('[data-act="double"]').disabled = V.bars > 2;
    for (const b of qa("[data-prog]")) {
      const i = +b.dataset.prog, on = !!st && st.prog === i, playing = st && st.seq ? st.seq.prog : 0;
      b.setAttribute("aria-pressed", on); b.classList.toggle("wait", on && playing > 0 && playing !== i); b.lastElementChild.textContent = st ? st.names[i - 1] : "";
    }
    q(".mp-name i").textContent = st && !copy ? st.prog : "";
    q(".mp-name span").textContent = copy ? "Copier vers…" : st ? st.names[st.prog - 1] : "";
    q(".mp-info").textContent = st ? st.hint || st.last || st.kbd : "";
    q(".mp-lcd").classList.toggle("warn", !!(st && st.hint));
    lit = -2; lamps();
  }
  function update(s, mine) {                               // état du Pi : suivi sauf pendant un geste d'ici
    const d = Date.now() / 1000 - s.t;
    off = Math.abs(d - off) > 5 ? d : Math.min(off + .002, d);
    st = s;
    if (hits !== null) for (let i = Math.max(hits, s.hit[0] - 16); i < s.hit[0]; i++) { const h = s.hit[1 + i % 16]; if (h >> 8) flash(h & 255); }
    hits = s.hit[0];
    if (!drag && !busy && (mine || performance.now() - last > 1200)) {
      for (const k in V) if (typeof s.v[k] === "number" && s.v[k] !== V[k]) { V[k] = s.v[k]; show(k); }
      if (s.pads) { pads = s.pads.map(p => [...p]); events = s.events.map(e => [...e]); sounds = s.sounds; rev = s.rev; }
      if (s.sel !== sel) { sel = s.sel; bank = sel >> 4; }
      wave = s.wave;
    }
    paint();
  }
  for (const k of [...Object.keys(V), ".vol", ".tune", ".hold"]) show(k);
  paint();
  return {update, push, rev: () => rev};
}
