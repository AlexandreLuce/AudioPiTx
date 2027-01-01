/* ---------- Boîte à rythmes Beat88 (plugin) : façade dessinée ici, la même dans la page du plugin et dans la carte de la console ----------
 * Source : plugins/beat88/panneau.js et panneau.css d'AP-Plugins ; la console en a une copie (tests/test_beat88.py les compare).
 * Beat88(boîte, {send, fail, grid}) : send(commande) rend une promesse de l'état ; grid : grille dépliée au départ ; .update(état) */
// réglage : [nom, description, minimum, maximum, pas, unité, valeur par défaut, couleur du capot] ; mêmes bornes que main.py (PARAMS)
const T8_P = {
  tempo: ["Tempo", "Tempo, en noires par minute", 30, 300, 0.5, "", 120, "g"],
  level: ["Volume", "Volume de la boîte à rythmes (crête, dBFS)", -60, -3, 0.5, "dB", -12, "g"],
  swing: ["Balancement", "Balancement : retard des pas pairs ; 50, régulier ; 66, ternaire", 50, 75, 1, "%", 50, "g"],
  acc: ["Accent", "Force des pas accentués", 0, 100, 1, "", 60, "r"],
  bdl: ["Niveau", "Grosse caisse : niveau", 0, 100, 1, "", 90, "w"],
  bdt: ["Tonalité", "Grosse caisse : attaque sourde ou claquante", 0, 100, 1, "", 40, "o"],
  bdd: ["Déclin", "Grosse caisse : durée", 0, 100, 1, "", 50, "o"],
  sdl: ["Niveau", "Caisse claire : niveau", 0, 100, 1, "", 80, "w"],
  sdt: ["Tonalité", "Caisse claire : peau grave ou aiguë", 0, 100, 1, "", 45, "o"],
  sds: ["Timbre", "Caisse claire : bruit du timbre", 0, 100, 1, "", 55, "o"],
  ltl: ["Niveau", "Tom ou conga grave : niveau", 0, 100, 1, "", 80, "w"],
  ltt: ["Accord", "Tom ou conga grave : hauteur", 0, 100, 1, "", 50, "o"],
  mtl: ["Niveau", "Tom ou conga médium : niveau", 0, 100, 1, "", 80, "w"],
  mtt: ["Accord", "Tom ou conga médium : hauteur", 0, 100, 1, "", 50, "o"],
  htl: ["Niveau", "Tom ou conga aigu : niveau", 0, 100, 1, "", 80, "w"],
  htt: ["Accord", "Tom ou conga aigu : hauteur", 0, 100, 1, "", 50, "o"],
  rsl: ["Niveau", "Rimshot ou claves : niveau", 0, 100, 1, "", 70, "w"],
  cpl: ["Niveau", "Clap ou maracas : niveau", 0, 100, 1, "", 80, "w"],
  cbl: ["Niveau", "Cloche : niveau", 0, 100, 1, "", 60, "w"],
  cyl: ["Niveau", "Cymbale : niveau", 0, 100, 1, "", 65, "w"],
  cyt: ["Tonalité", "Cymbale : grave ou brillante", 0, 100, 1, "", 50, "o"],
  cyd: ["Déclin", "Cymbale : durée", 0, 100, 1, "", 50, "o"],
  ohl: ["Niveau", "Charleston ouvert : niveau", 0, 100, 1, "", 65, "w"],
  ohd: ["Déclin", "Charleston ouvert : durée", 0, 100, 1, "", 50, "o"],
  chl: ["Niveau", "Charleston fermé : niveau", 0, 100, 1, "", 65, "w"],
  ltc: ["", "", 0, 1, 1, "", 0], mtc: ["", "", 0, 1, 1, "", 0], htc: ["", "", 0, 1, 1, "", 0], rsc: ["", "", 0, 1, 1, "", 0], cpc: ["", "", 0, 1, 1, "", 0],
  bar: ["Pas", "Nombre de pas de chaque variation", 1, 16, 1, "", 16],
  div: ["Division", "Pas par noire", 3, 8, 1, "", 4],
  var: ["Variation", "Variation jouée", 0, 2, 1, "", 0],
  keep: ["Tempo gardé", "Garder le même tempo quand on change de programme", 0, 1, 1, "", 0],
  sync: ["Synchro", "Même tempo que les autres instruments synchronisés, et départ au début de leur mesure", 0, 1, 1, "", 0],
};
// voie : [sigle, nom, boutons, autre son : [réglage, sigle, nom, son, les deux noms]] ; dans l'ordre des motifs, l'accent en dernier
const T8_V = {
  bd: ["BD", "Grosse caisse", ["bdl", "bdt", "bdd"]], sd: ["SD", "Caisse claire", ["sdl", "sdt", "sds"]],
  lt: ["LT", "Tom grave", ["ltl", "ltt"], ["ltc", "LC", "Conga grave", "lc", "Tom grave / Conga grave"]], mt: ["MT", "Tom médium", ["mtl", "mtt"], ["mtc", "MC", "Conga médium", "mc", "Tom médium / Conga médium"]],
  ht: ["HT", "Tom aigu", ["htl", "htt"], ["htc", "HC", "Conga aigu", "hc", "Tom aigu / Conga aigu"]], rs: ["RS", "Rimshot", ["rsl"], ["rsc", "CL", "Claves", "cl", "Rimshot / Claves"]],
  cp: ["CP", "Clap", ["cpl"], ["cpc", "MA", "Maracas", "ma", "Clap / Maracas"]], cb: ["CB", "Cloche", ["cbl"]], cy: ["CY", "Cymbale", ["cyl", "cyt", "cyd"]],
  oh: ["OH", "Charleston ouvert", ["ohl", "ohd"]], ch: ["CH", "Charleston fermé", ["chl"]], ac: ["AC", "Accent", ["acc"]],
};
const T8_ROWS = Object.keys(T8_V), T8_SOUNDS = [...T8_ROWS.slice(0, 11), "lc", "mc", "hc", "cl", "ma"];
const T8_DIV = [[4, "1/16", "Doubles croches"], [8, "1/32", "Triples croches"], [3, "1/8 T", "Croches en triolet"], [6, "1/16 T", "Doubles croches en triolet"]];
function Beat88(root, opt) {
  const V = {}, K = {}, q = (s, e = root) => e.querySelector(s), qa = (s, e = root) => [...e.querySelectorAll(s)];
  const loc = {en: "en-GB", de: "de-DE"}[window.APX_LANG && window.APX_LANG.lang] || "fr-FR";
  const num = (v, d) => v.toLocaleString(loc, {minimumFractionDigits: d, maximumFractionDigits: d}).replace("-", "−");
  const lim = (v, a, b) => Math.min(b, Math.max(a, v));
  for (const k in T8_P) V[k] = T8_P[k][6];
  let st = null, last = -1e9, drag = 0, row = "bd", part = 0, mode = "step", copy = false, hits = null, off = Infinity, lit = -1;
  let steps = [T8_ROWS.map(() => 0), T8_ROWS.map(() => 0)];

  const pos = (k, v) => (v - T8_P[k][2]) / (T8_P[k][3] - T8_P[k][2]);
  const val = (k, x) => { const [, , a, b, s] = T8_P[k]; return +(Math.round((a + (b - a) * lim(x, 0, 1)) / s) * s).toFixed(2); };
  const txt = k => k === "level" ? num(V[k], 1) + " dB" : k === "swing" ? num(V[k], 0) + " %" : k === "tempo" ? num(V[k], V[k] % 1 ? 1 : 0) : num(V[k], 0);

  /* commandes : une à la fois, dans l'ordre ; les réglages et les pas qui attendent se regroupent, les frappes jamais */
  const queue = [];
  let busy = false;
  async function push(c) {
    const t = queue[queue.length - 1];
    if (c.set && t && t.set) Object.assign(t.set, c.set);
    else if (c.row && t && t.row && t.row[0] === c.row[0] && t.row[1] === c.row[1]) t.row = c.row;
    else queue.push(c);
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

  /* bouton : jupe noire, capot de couleur, repère blanc ; glisser de haut en bas, molette, flèches, double clic */
  const xy = (a, r) => [50 + r * Math.sin(a * Math.PI / 180), 50 - r * Math.cos(a * Math.PI / 180)].map(v => v.toFixed(1));
  function dial(c) {
    let s = "";
    for (let i = 0; i <= 10; i++) { const a = -140 + 28 * i, [x, y] = xy(a, 40), [u, w] = xy(a, i % 5 ? 45 : 49); s += `M${x} ${y}L${u} ${w}`; }
    return `<svg viewBox="0 0 100 100" aria-hidden="true"><path class="t" d="${s}"/><circle class="o" cx="50" cy="54" r="34"/><circle class="s" cx="50" cy="50" r="34"/>
      <g class="r"><path class="n" d="M50 50 41 22a29 29 0 0 1 18 0Z"/><circle class="c ${c}" cx="50" cy="50" r="22"/><path class="p" d="M50 17V44"/></g></svg>`;
  }
  function gesture(el, k) {
    let g = null, acc = 0;
    const step = (n, fine) => { const p = T8_P[k]; set(k, lim(+(V[k] + n * (fine || p[4] * 40 > p[3] - p[2] ? p[4] : (p[3] - p[2]) / 50)).toFixed(2), p[2], p[3])); set(k, val(k, pos(k, V[k]))); };
    el.addEventListener("pointerdown", e => { if (e.button) return; el.setPointerCapture(e.pointerId); e.preventDefault(); el.focus({preventScroll: true}); g = {y: e.clientY, x: pos(k, V[k])}; drag++; });
    el.addEventListener("pointermove", e => { if (!g) return; const d = (g.y - e.clientY) / 170 / (e.shiftKey ? 8 : 1); g.y = e.clientY; g.x = lim(g.x + d, 0, 1); set(k, val(k, g.x)); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(ev, () => { if (g) { g = null; drag--; } });
    el.addEventListener("wheel", e => { if (document.activeElement !== el) return; e.preventDefault(); acc += e.deltaY; if (Math.abs(acc) < 30) return; step(acc < 0 ? 1 : -1, e.shiftKey); acc = 0; }, {passive: false});
    el.addEventListener("dblclick", () => set(k, T8_P[k][6]));
    el.addEventListener("keydown", e => {
      const n = {ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5}[e.key];
      if (n) step(n, e.shiftKey); else if (e.key === "Home") set(k, T8_P[k][2]); else if (e.key === "End") set(k, T8_P[k][3]); else return;
      e.preventDefault();
    });
  }
  const knob = (k, big) => `<div class="t8-k${big ? " big" : ""}"><b>${T8_P[k][0]}</b><div class="t8-d" tabindex="0" role="slider" data-t8="${k}" aria-label="${T8_P[k][1]}" title="${T8_P[k][1]}" aria-valuemin="${T8_P[k][2]}" aria-valuemax="${T8_P[k][3]}">${dial(T8_P[k][7])}</div><output></output></div>`;
  const order = ["ac", ...T8_ROWS.slice(0, 11)];
  const column = r => { const [s, n, l, a] = T8_V[r];
    return `<section data-col="${r}"><div class="t8-ks">${l.map(k => knob(k)).join("")}</div>`
      + (a ? `<button type="button" class="t8-alt" data-alt="${a[0]}" aria-pressed="false" title="${a[4]}"><span>${a[1]}</span><i></i><span>${s}</span></button>` : "")
      + `<button type="button" class="t8-sel" data-sel="${r}" aria-pressed="false" title="${n}"><i></i><b>${s}</b></button></section>`; };
  const seg = (k, l) => `<div class="t8-sw"><b title="${T8_P[k][1]}">${T8_P[k][0]}</b><div role="group" aria-label="${T8_P[k][1]}">${l.map(([v, t, tip]) => `<button type="button" data-sw="${k}" data-v="${v}" title="${tip}">${t}</button>`).join("")}</div></div>`;
  const act = (id, t, tip) => `<button type="button" class="t8-b" data-act="${id}" title="${tip}">${t}</button>`;
  root.classList.add("t8");
  root.innerHTML = `<div class="t8-case">
    <div class="t8-top"><div class="t8-logo"><b>Beat88</b><span>Boîte à rythmes</span></div>
      <button type="button" class="t8-lcd" title="Renommer le programme"><span class="t8-name"><i></i><span></span></span><span class="t8-info"></span></button>
      <div class="t8-main">${knob("tempo", true)}${knob("swing")}${knob("level", true)}</div></div>
    <div class="t8-inst">${order.map(column).join("")}</div>
    <div class="t8-grid" hidden>${order.map(r => `<div class="t8-row" data-row="${r}"><button type="button" data-play="${r}">${T8_V[r][0]}</button>${Array.from({length: 16}, (_, i) => `<i data-s="${i}"></i>`).join("")}</div>`).join("")}</div>
    <div class="t8-seq"><button type="button" class="t8-go" aria-pressed="false" title="Lecture / arrêt"><i></i><b>Start / Stop</b></button>
      <div class="t8-steps" role="group">${Array.from({length: 16}, (_, i) => `<button type="button" data-step="${i}" class="c${i >> 2}" aria-pressed="false"><i></i><u></u><b>${i + 1}</b></button>`).join("")}</div></div>
    <div class="t8-bar">
      <div class="t8-sw"><b>Touches</b><div role="group" aria-label="Rôle des seize touches"><button type="button" data-mode="step" title="Les seize touches posent les pas de l'instrument choisi">Pas</button><button type="button" data-mode="prog" title="Les seize touches choisissent un programme">Programme</button></div></div>
      ${seg("var", [[0, "A", "Variation A"], [1, "B", "Variation B"], [2, "A B", "Variation A, puis B"]])}
      <div class="t8-sw t8-edit" hidden><b title="Variation montrée par les touches">Édition</b><div role="group" aria-label="Variation montrée par les touches"><button type="button" data-part="0">A</button><button type="button" data-part="1">B</button></div></div>
      ${seg("div", T8_DIV)}
      <div class="t8-sw"><b title="${T8_P.bar[1]}">${T8_P.bar[0]}</b><div role="group" aria-label="${T8_P.bar[1]}"><button type="button" data-up="-1" aria-label="Moins">−</button><output data-o="bar"></output><button type="button" data-up="1" aria-label="Plus">+</button></div></div>
      <div class="t8-acts">${act("rec", "<i></i>Rec", "Enregistrer au vol : les frappes s'inscrivent au pas le plus proche")}${act("tap", "Tap", "Taper au rythme : le tempo suit")}${act("keep", "Tempo gardé", T8_P.keep[1])}${act("sync", T8_P.sync[0], T8_P.sync[1])}${act("grid", "Grille", "Montrer tous les instruments à la fois")}${act("clear", "Vider", "Vider la variation montrée (deux appuis)")}${act("dup", "A → B", "Copier la variation A dans la B (deux appuis)")}${act("copy", "Copier", "Copier ce programme : choisir ensuite le numéro où le ranger")}${act("restore", "Usine", "Remettre ce programme comme à l'usine (deux appuis)")}</div></div></div>`;
  for (const el of qa(".t8-d")) { K[el.dataset.t8] = el; gesture(el, el.dataset.t8); }
  for (const b of qa("[data-sw]")) b.onclick = () => { set(b.dataset.sw, +b.dataset.v); if (b.dataset.sw === "var" && V.var < 2) part = V.var; paint(); };
  for (const b of qa("[data-up]")) b.onclick = () => { set("bar", lim(V.bar + +b.dataset.up, 1, 16)); paint(); };
  for (const b of qa("[data-part]")) b.onclick = () => { part = +b.dataset.part; paint(); };
  for (const b of qa("[data-mode]")) b.onclick = () => { mode = b.dataset.mode; copy = false; paint(); };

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
    for (const b of qa(`[data-alt="${k}"]`)) b.setAttribute("aria-pressed", !!V[k]);
  }

  /* instruments : le sigle choisit la voie montrée par les seize touches, et la fait entendre */
  const sound = r => { const a = T8_V[r][3]; return a && V[a[0]] ? a[3] : r; };
  function flash(r) { for (const e of qa(`[data-sel="${r}"],[data-row="${r}"]`)) { e.classList.remove("hit"); void e.offsetWidth; e.classList.add("hit"); } }
  function play(r, e) {
    if (r === "ac") return;
    const b = e && e.detail ? e.currentTarget.getBoundingClientRect() : null;
    push({hit: sound(r), vel: b ? +lim(0.55 + 0.5 * (e.clientY - b.top) / b.height, 0.5, 1).toFixed(2) : 0.8});      // plus bas : plus fort
    flash(r);
  }
  for (const b of qa("[data-sel]")) b.addEventListener("click", e => { row = b.dataset.sel; if (mode === "prog") { mode = "step"; copy = false; } play(row, e); paint(); });
  for (const b of qa("[data-play]")) b.addEventListener("click", e => { row = b.dataset.play; play(row, e); paint(); });
  for (const b of qa("[data-alt]")) b.onclick = () => { set(b.dataset.alt, V[b.dataset.alt] ? 0 : 1); paint(); };

  /* pas : un appui pose ou retire ; glisser continue le même geste */
  let brush = null;
  function mark(r, i) {
    const j = T8_ROWS.indexOf(r), m = steps[part][j], v = brush.on ? m | 1 << i : m & ~(1 << i);
    if (i >= V.bar || v === m) return;
    steps[part][j] = v;
    last = performance.now();
    push({row: [part, r, v]});
    paint();
  }
  const under = e => { const t = document.elementFromPoint(e.clientX, e.clientY), b = t && t.closest("[data-step],[data-s]");
    return b && root.contains(b) ? b.dataset.step !== undefined ? [row, +b.dataset.step] : [b.parentElement.dataset.row, +b.dataset.s] : null; };
  const begin = (r, i) => { brush = {row: r, on: !(steps[part][T8_ROWS.indexOf(r)] >> i & 1)}; mark(r, i); };
  for (const box of [q(".t8-steps"), q(".t8-grid")]) {
    box.addEventListener("pointerdown", e => {
      const u = under(e);
      if (e.button || !u || mode === "prog" && box.classList.contains("t8-steps")) return;
      e.preventDefault(); drag++;
      box.setPointerCapture(e.pointerId);
      row = u[0]; begin(...u); paint();
    });
    box.addEventListener("pointermove", e => { if (!brush) return; const u = under(e); if (u && u[0] === brush.row) mark(...u); });
    for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) box.addEventListener(ev, () => { if (brush) { brush = null; drag--; } });
  }
  for (const b of qa("[data-step]")) b.addEventListener("click", e => {
    const i = +b.dataset.step;
    if (mode === "prog") {
      if (copy) { copy = false; push({copy: i + 1}); } else push({prog: i + 1});
      last = -1e9; paint();
    } else if (!e.detail) { begin(row, i); brush = null; }              // au clavier de l'ordinateur : pas de geste du pointeur
  });

  /* transport et programme */
  q(".t8-go").onclick = () => push({run: st && st.run ? 0 : 1});
  q(".t8-lcd").onclick = () => { if (!st) return; const n = prompt("Nom du programme", st.names[st.prog - 1]); if (n && n.trim()) push({name: n.trim().slice(0, 24)}); };
  let armed = null, armT = 0;
  const arm = b => { clearTimeout(armT); if (armed) armed.classList.remove("arm"); armed = b; if (b) { b.classList.add("arm"); armT = setTimeout(() => arm(null), 3000); } };
  const DO = {rec: () => push({rec: -1}), tap: () => push({tap: 1}), keep: () => { set("keep", V.keep ? 0 : 1); paint(); }, sync: () => { set("sync", V.sync ? 0 : 1); paint(); },
    copy: () => { copy = !copy; mode = copy ? "prog" : "step"; paint(); },
    grid: () => { const g = q(".t8-grid"); g.hidden = !g.hidden; try { localStorage.setItem("t8-grid", g.hidden ? 0 : 1); } catch (_) { /* stockage refusé */ } paint(); }};
  for (const b of qa("[data-act]")) b.onclick = () => {
    const a = b.dataset.act;
    if (DO[a]) return DO[a]();
    if (armed !== b) return arm(b);
    arm(null); last = -1e9;
    if (a === "clear") for (const r of T8_ROWS) push({row: [part, r, 0]}); else push({[a]: 1});
  };
  let grid = null;
  try { grid = localStorage.getItem("t8-grid"); } catch (_) { /* stockage refusé */ }
  q(".t8-grid").hidden = grid === null ? !opt.grid : grid === "0";

  /* voyants : la position donnée par le Pi, prolongée ici entre deux relevés. Les horloges diffèrent : le plus petit écart vu fait foi */
  function where() {
    const s = st && st.seq;
    if (!s) return null;
    const n = Math.floor(s.x + (Date.now() / 1000 - off - st.t) * s.rate), total = s.bar * s.parts, x = (n % total + total) % total;
    return {prog: s.prog, part: s.parts === 2 ? Math.floor(x / s.bar) : s.var, step: x % s.bar};
  }
  function lamps() {
    const w = where(), here = w && w.prog === st.prog && w.part === part ? w.step : -1;
    if (here !== lit) {
      for (const e of qa(".now")) e.classList.remove("now");
      if (here >= 0) for (const e of qa(`[data-s="${here}"]${mode === "step" ? `,[data-step="${here}"]` : ""}`)) e.classList.add("now");
      lit = here;
    }
    const v = w && V.var === 2 ? w.part : -1;
    for (const b of qa("[data-part]")) b.classList.toggle("live", +b.dataset.part === v);
  }
  (function tick() { requestAnimationFrame(tick); if (st && (st.seq || lit >= 0) && root.offsetParent) lamps(); })();

  function paint() {
    if (V.var < 2) part = V.var;
    const j = T8_ROWS.indexOf(row), names = st ? st.names : [], playing = st && st.seq ? st.seq.prog : 0;
    for (const b of qa("[data-step]")) {
      const i = +b.dataset.step, p = mode === "prog", on = p ? !!st && st.prog === i + 1 : !!(steps[part][j] >> i & 1);
      b.setAttribute("aria-pressed", on);
      b.classList.toggle("off", !p && i >= V.bar);
      b.classList.toggle("wait", p && on && playing > 0 && playing !== i + 1);
      b.classList.toggle("run", p && playing === i + 1);
      b.title = p ? names[i] ? `${i + 1}. ${names[i]}` : "" : `${T8_V[row][1]} : ${i + 1}`;
      b.classList.remove("now");
    }
    for (const r of qa(".t8-row")) {
      const m = steps[part][T8_ROWS.indexOf(r.dataset.row)];
      r.classList.toggle("on", r.dataset.row === row);
      for (const c of qa("[data-s]", r)) { const i = +c.dataset.s; c.className = `${m >> i & 1 ? "x" : ""}${i >= V.bar ? " off" : ""}`; }
    }
    lit = -2;
    for (const b of qa("[data-sel]")) b.setAttribute("aria-pressed", b.dataset.sel === row);
    for (const b of qa("[data-mode]")) b.setAttribute("aria-pressed", b.dataset.mode === mode);
    for (const b of qa("[data-part]")) b.setAttribute("aria-pressed", +b.dataset.part === part);
    q(".t8-edit").hidden = V.var < 2;
    q(".t8-case").classList.toggle("copy", copy);
    q(".t8-go").setAttribute("aria-pressed", !!(st && st.run));
    for (const [a, on] of [["rec", st && st.rec], ["keep", V.keep], ["sync", V.sync], ["copy", copy], ["grid", !q(".t8-grid").hidden]]) q(`[data-act="${a}"]`).setAttribute("aria-pressed", !!on);
    q(".t8-name i").textContent = st && !copy ? st.prog : "";
    q(".t8-name span").textContent = copy ? "Copier vers…" : st ? names[st.prog - 1] : "";
    q(".t8-info").textContent = st ? st.hint || st.kbd : "";
    q(".t8-lcd").classList.toggle("warn", !!(st && st.hint));
    lamps();
  }
  function update(s, mine) {                               // état du Pi : suivi sauf pendant un geste d'ici
    const d = Date.now() / 1000 - s.t;
    off = Math.abs(d - off) > 5 ? d : Math.min(off + .002, d);
    st = s;
    if (hits) s.hits.forEach((n, i) => { if (n !== hits[i]) { const x = T8_SOUNDS[i]; flash(T8_ROWS.includes(x) ? x : T8_ROWS.find(r => T8_V[r][3] && T8_V[r][3][3] === x)); } });
    hits = s.hits;
    if (!drag && !busy && (mine || performance.now() - last > 1200)) {
      for (const k in V) if (typeof s.v[k] === "number" && s.v[k] !== V[k]) { V[k] = s.v[k]; show(k); }
      steps = s.steps.map(r => [...r]);
    }
    paint();
  }
  for (const k in V) show(k);
  paint();
  return {update, push, el: K};
}
