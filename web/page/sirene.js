/* ---------- Sirène dub : pad à tenir (renouvelé chaque seconde : le Pi la relâche seul si la page disparaît),
 * maintien, courbe à glisser, réglages ---------- */
const SIR = {held: false, latch: false, t: 0, lt: -1e9, n: 0, busy: Promise.resolve()};   // lt : dernier geste ici ; n : envois en attente
const fmtSt = v => [(v > 0 ? "+" : v < 0 ? "−" : "") + nf(Math.abs(v), Math.abs(v) < 10 && v % 1 ? 1 : 0), "dt"];
function sirSend(body) {                                 // dans l'ordre d'appui, jamais deux à la fois
  SIR.n++;
  SIR.busy = SIR.busy.then(() => api("/api/siren", body)).then(r => { if (r) { SIR.latch = r.mode === "latch"; sirLive(); } },
    e => toast("Sirène", e.message, "err")).finally(() => SIR.n--);
  return SIR.busy;
}
function sirPress(on) {
  if (on === SIR.held) return;
  SIR.held = on;
  SIR.lt = performance.now();
  clearInterval(SIR.t);
  if (on) {
    SIR.latch = false;
    sirSend({gate: 1, mode: "hold"});
    SIR.t = setInterval(() => SIR.held && !SIR.n && sirSend({gate: 1, mode: "hold"}), 1000);   // réseau lent : pas d'empilement
  } else sirSend({gate: 0});
  sirLive();
}
const snapRate = v => v < 1 ? Math.round(v * 100) / 100 : v < 10 ? Math.round(v * 10) / 10 : Math.round(v);
/* Réglages de la sirène et du son 8 bits : repliés par défaut, ouverts d'une icône ; retenus dans ce navigateur */
const SET_KEY = "audiopitx-sirene", SETS = {sirSet: "sirEdit", chipSet: "chipEdit"};
let setOpen = [];
try { setOpen = JSON.parse(localStorage.getItem(SET_KEY) || "[]").filter(id => id in SETS); } catch (_) {}
function showSet(id, on) {
  $("#" + id).hidden = !on;
  $("#" + SETS[id]).setAttribute("aria-expanded", on);
}
for (const id in SETS) {
  showSet(id, setOpen.includes(id));
  $("#" + SETS[id]).onclick = () => {
    const on = $("#" + id).hidden;
    showSet(id, on);
    setOpen = setOpen.filter(x => x !== id).concat(on ? [id] : []);
    try { localStorage.setItem(SET_KEY, JSON.stringify(setOpen)); } catch (_) {}
  };
}
(function buildSir() {
  const box = $("#sirCard");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  mk("sir_pitch", {label: "Hauteur", aria: "Hauteur de la sirène", min: 30, max: 5000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  KN.sir_level = Slide($('[data-k="sir_level"]', box), {aria: "Niveau de la sirène (crête, dBFS)", min: -60, max: -3, step: 0.5, fmt: fmtDb,
    def: EQDEF.sir_level, change: v => eqChange({sir_level: v})});
  mk("sir_tone", {label: "Tonalité", aria: "Tonalité de la sirène (passe-bas)", min: 200, max: 20000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  mk("sir_rate", {label: "Vitesse", aria: "Vitesse de la modulation", min: 0.05, max: 40, log: true, small: true,
    snap: snapRate, fmt: v => [nf(v, v < 1 ? 2 : v < 10 ? 1 : 0), "Hz"]});
  mk("sir_depth", {label: "Profondeur", aria: "Profondeur de la modulation, en demi-tons de part et d'autre de la hauteur", min: 0, max: 24, step: 0.5, small: true, fmt: v => ["±" + nf(v, v % 1 ? 1 : 0), "dt"]});
  mk("sir_attack", {label: "Attaque", aria: "Attaque", min: 1, max: 2000, log: true, small: true, snap: v => Math.round(v), fmt: fmtMs});
  mk("sir_release", {label: "Relâchement", aria: "Relâchement (−60 dB au bout de ce temps)", min: 5, max: 8000, log: true, small: true,
    snap: v => v < 100 ? Math.round(v) : Math.round(v / 10) * 10, fmt: fmtMs});
  mk("sir_sweep", {label: "Glissé", aria: "Glissé de hauteur pendant le relâchement, en demi-tons", min: -36, max: 36, step: 1, bip: true, small: true, fmt: fmtSt});
  for (const el of $$("[data-swave]", box)) el.onclick = () => eqChange({sir_wave: +el.dataset.swave});
  for (const el of $$("[data-slfo]", box)) el.onclick = () => eqChange({sir_lfo: +el.dataset.slfo});
  const pad = $("#sirPad");
  pad.addEventListener("pointerdown", e => { if (e.button) return; pad.setPointerCapture(e.pointerId); e.preventDefault(); sirPress(true); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) pad.addEventListener(ev, () => sirPress(false));
  pad.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); sirPress(true); } });
  pad.addEventListener("keyup", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); sirPress(false); } });
  pad.addEventListener("blur", () => sirPress(false));
  // courbe : glisser règle la hauteur (vertical) et la vitesse (horizontal) ; un axe ne bouge qu'après 6 px
  const cv = $("#sirCurve");
  let g = null;
  cv.addEventListener("pointerdown", e => { if (e.button) return; cv.setPointerCapture(e.pointerId); e.preventDefault();
    g = {x: e.clientX, y: e.clientY, p: EQ.sir_pitch, r: EQ.sir_rate, h: false, v: false}; dragging = true; });
  cv.addEventListener("pointermove", e => {
    if (!g) return;
    const x = e.clientX - g.x, y = g.y - e.clientY, z = {};
    g.h = g.h || Math.abs(x) > 6; g.v = g.v || Math.abs(y) > 6;
    if (g.v) z.sir_pitch = clamp(snapHz(g.p * Math.pow(5000 / 30, y / cv.clientHeight / SIR_Y)), 30, 5000);
    if (g.h) z.sir_rate = clamp(snapRate(g.r * Math.pow(800, x / cv.clientWidth)), 0.05, 40);
    for (const k in z) if (z[k] === EQ[k]) delete z[k];
    if (Object.keys(z).length) eqChange(z);
  });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) cv.addEventListener(ev, () => { if (g) { g = null; dragging = false; } });
  $("#sirHold").onclick = () => { SIR.latch = !SIR.latch; SIR.lt = performance.now(); sirLive(); sirSend(SIR.latch ? {gate: 1, mode: "latch"} : {gate: 0}); };
})();
/* Hauteur dans le temps : 1,5 s tenue, puis le relâchement avec son glissé (à son échelle) ; formes du moteur (sir_lfo_at).
 * L'enveloppe se lit à l'opacité du trait : attaque, puis extinction */
const SIR_Y = 0.8;                                       // part de la hauteur de la courbe pour 30 Hz à 5 kHz
const SIR_LFO = [p => Math.sin(2 * Math.PI * p), p => p < 0.5 ? 4 * p - 1 : 3 - 4 * p, p => p < 0.5 ? 1 : -1, p => 2 * p - 1, p => 1 - 2 * p];
function sirCurve() {
  const T = 1.5, rel = EQ.sir_release / 1000, off = 600 * clamp(T / (T + rel), 0.55, 0.85), lfo = SIR_LFO[EQ.sir_lfo] || SIR_LFO[1], oct = Math.log2(5000 / 30);
  const pts = [], y0 = Math.log2(EQ.sir_pitch / 30);
  for (let x = 0; x <= 600; x++) {
    const u = Math.max(0, (x - off) / (600 - off)), t = x < off ? x / off * T : T + u * rel, p = t * EQ.sir_rate;
    const y = 50 + 100 * SIR_Y * (0.5 - (y0 + (EQ.sir_depth * lfo(p - Math.floor(p)) + u * EQ.sir_sweep) / 12) / oct);
    pts.push(x + " " + clamp(y, 2, 98).toFixed(1));
  }
  $("#sirPath").setAttribute("d", "M" + pts.join("L"));
  const st = $$("#sirGrad stop");
  st[1].setAttribute("offset", (Math.min(1, EQ.sir_attack / 1000 / T) * off / 600).toFixed(3));
  st[2].setAttribute("offset", (off / 600).toFixed(3));
  const hz = $("#sirHz");
  hz.textContent = fmtHz(EQ.sir_pitch).join(" ");
  hz.classList.toggle("low", y0 > oct / 2);              // hors du chemin de la courbe
}
function sirLive() {                                     // sirène qui sonne : relevé du moteur 2.7 (ou appui en cours)
  const e = LV && LV.eq, gate = !!e && !!e.sir_gate, calm = performance.now() - SIR.lt > 1000;
  // déclenchée ailleurs (appli, surface MIDI, autre page) : vue comme maintenue ; arrêtée ailleurs : plus maintenue
  if (calm && !SIR.held && e && "sir_gate" in e) SIR.latch = gate;
  $("#sirPad").setAttribute("aria-pressed", SIR.held || SIR.latch || (calm && gate));
  $("#sirCard").classList.toggle("live", SIR.held || SIR.latch || (calm && gate));
  $("#sirHold").setAttribute("aria-checked", SIR.latch);
  // son 8 bits maintenu ou arrêté ailleurs (autre page, carte du plugin, 10 min passées) : suivi de même
  if (e && "chp_gate" in e && performance.now() - CHIP.lt > 1000) CHIP.on = !!e.chp_gate;
  $("#chipHold").setAttribute("aria-checked", CHIP.on);
  for (const b of $("#chipPads").children) b.setAttribute("aria-pressed", CHIP.on && +b.dataset.chip === EQ.chp_sel);
}
function renderSir() {
  const c = $("#sirCard");
  c.style.display = EQ.sir_on ? "" : "none";
  for (const b of $$("[data-swave]", c)) b.setAttribute("aria-pressed", +b.dataset.swave === EQ.sir_wave);
  for (const b of $$("[data-slfo]", c)) b.setAttribute("aria-pressed", +b.dataset.slfo === EQ.sir_lfo);
  if (!EQ.sir_on && SIR.held) sirPress(false);
  if (EQ.sir_on) sirCurve();
  sirLive();
  chipDraw();
}

/* ---------- Sons 8 bits (même plugin) : huit pads, un son par appui ; réglages du son en cours ----------
 * Les sons mémorisés viennent de l'état du plugin (« nom|wave=2,pitch=880,… ») ; le Pi les joue lui-même (/api/siren) */
const CHIP = {snd: [], on: false, lt: -1e9};              // snd : [{name, v}] ; on : son maintenu ; lt : dernier geste
const CHK = ["wave", "pitch", "slide", "seq", "rate", "len", "hold"];
const CHW = [["Impulsion 12,5 %", "M1 10V2h2v8h9V2h2v8h8"], ["Impulsion 25 %", "M1 10V2h3v8h8V2h3v8h7"], ["Carré", "M1 10V2h5.5v8H12V2h5.5v8H23"],
  ["Triangle en marches", "M1 10h2V8h2V6h2V4h2V2h4v2h2v2h2v2h2v2h3"], ["Bruit", "M1 7h1V3h2v7h1V5h3V2h1v6h2V4h1v6h3V3h1v5h2V2h1v7h2V5h2"],
  ["Bruit métallique", "M1 10V2h1v8h2V4h1v6h1V2h2v8h1V2h1v8h2V4h1v6h1V2h2v8h1V2h1v8h2V4h1v6h1V2h1"]];
const CHQ = [["Une note", [0]], ["Deux notes", [0, 7]], ["Montée", [0, 4, 7, 12, 16, 19, 24]], ["Chute", [0, -4, -7, -12]],
  ["Fanfare", [0, null, 0, 0, 4, 4, 7, 7, null, 4, 12]], ["Arpège en boucle", [0, 4, 7, 0, 4, 7], 1], ["Octaves en boucle", [0, 12, 0, 12, 0, 12], 1],
  ["Ordinateur, en boucle", [0, 12, -5, 7, 3, 15, -9, 10], 1]];     // motifs du moteur (CHP_SEQ), null : silence ; 1 : en boucle
function chipSounds(d) {
  const out = [];
  for (let i = 1; d && typeof d["s" + i] === "string"; i++) {
    const s = d["s" + i], p = s.lastIndexOf("|"), v = Object.fromEntries(s.slice(p + 1).split(",").map(x => x.split("=")));
    out.push({name: s.slice(0, p), v: Object.fromEntries(CHK.map(k => ["chp_" + k, +v[k]]))});
  }
  return out;
}
const chipDesc = v => [(CHW[v.chp_wave] || CHW[2])[0], fmtHz(v.chp_pitch).join(" "), (CHQ[v.chp_seq] || CHQ[0])[0], fmtMs(v.chp_len).join(" ")].join(" · ");
const chipSame = v => CHK.every(k => Math.abs(v["chp_" + k] - EQ["chp_" + k]) <= 0.06);
function chipSend(n, mode = CHIP.on ? "latch" : "once") {   // après les réglages en attente, dans l'ordre d'appui
  CHIP.lt = performance.now();
  SIR.busy = SIR.busy.then(async () => {
    if (!n && mode !== "stop") for (let i = 0; i < 50 && (sendT || sending); i++) await new Promise(r => setTimeout(r, 20));
    const v = await api("/api/siren", {chip: n, mode});
    CHIP.lt = performance.now();
    if (n) { eqTouched = performance.now(); Object.assign(EQ, v); renderEq(); }
  }).catch(e => toast("Son 8 bits", e.message, "err"));
}
function chipHold(on) {
  CHIP.on = on;
  chipSend(0, on ? "latch" : "stop");
  sirLive();
}
function chipPad(n) {                                    // maintenu : le même son l'arrête, un autre prend sa place
  if (CHIP.on && n === EQ.chp_sel) chipHold(false);
  else chipSend(n);
}
async function chipSave() {                               // réglages en cours rangés dans le son choisi
  const n = EQ.chp_sel;
  try { await api("/api/eq", {...Object.fromEntries(CHK.map(k => ["chp_" + k, EQ["chp_" + k]])), chp_sel: n}); }
  catch (e) { return toast("Son 8 bits", e.message, "err"); }
  eqTouched = performance.now();
  presetCmd("siren", "chipsave", `Son ${n} enregistré`);
}
/* Forme d'un son sur sa touche : sa hauteur du début à la fin (motif et glissé), ou un souffle pour les bruits */
function chipShape(v) {
  if (v.chp_wave > 3) return "M" + [3, 15, 4, 14, 6, 13, 8, 12, 10, 11].map((y, i) => (3 + i * 4.2).toFixed(1) + " " + y).join("L");
  const [, a, loop] = CHQ[v.chp_seq] || CHQ[0], n = Math.max(0.01, v.chp_len * v.chp_rate / 1000);     // n : durée en notes
  const k = Math.min(loop ? 8 : a.length, Math.ceil(n)), end = loop ? Math.min(n, 8) : n, P = [];      // hors boucle, la dernière note est tenue
  for (let i = 0; i < k; i++) {
    const s = a[i % a.length], t0 = i / end, t1 = i === k - 1 ? 1 : Math.min(1, (i + 1) / end);
    if (s !== null) P.push([t0, s + v.chp_slide * t0], [t1, s + v.chp_slide * t1]);
  }
  const ys = P.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), sp = Math.max(7, hi - lo);
  return "M" + P.map(([t, s]) => `${(3 + t * 38).toFixed(1)} ${(9 + ((lo + hi) / 2 - s) / sp * 13).toFixed(1)}`).join("L");
}
function chipRender(p) {                                 // plugin arrêté, ou d'avant la version 1.1 : pas de sons 8 bits
  const snd = chipSounds(p && p.status && p.status.data);
  $("#chip").hidden = !snd.length;
  if (JSON.stringify(snd) === JSON.stringify(CHIP.snd)) return;
  CHIP.snd = snd;
  const box = $("#chipPads");
  if (box.childElementCount !== snd.length) {
    box.innerHTML = snd.map((_, i) => `<button class="chpad" type="button" data-chip="${i + 1}"><svg viewBox="0 0 44 18" aria-hidden="true"><path/></svg><span></span></button>`).join("");
    for (const b of box.children) {
      const go = () => chipPad(+b.dataset.chip);
      b.addEventListener("pointerdown", e => { if (!e.button) { e.preventDefault(); b.focus({preventScroll: true}); go(); } });   // son dès l'appui
      b.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); go(); } });
    }
  }
  chipDraw();
}
function chipDraw() {
  for (const b of $("#chipPads").children) {
    const n = +b.dataset.chip, s = CHIP.snd[n - 1], cur = n === EQ.chp_sel;
    if (b.dataset.name !== s.name) { b.dataset.name = s.name; $("span", b).textContent = s.name; }   // affiché : peut-être traduit
    const d = chipShape(s.v), path = $("path", b);
    if (path.getAttribute("d") !== d) path.setAttribute("d", d);
    b.setAttribute("aria-current", cur);
    b.classList.toggle("edited", cur && !chipSame(s.v));
    const t = `${s.name} · ${chipDesc(s.v)}`;
    if (b.dataset.tip !== t) { b.dataset.tip = t; b.title = t; }
  }
  const cur = CHIP.snd[EQ.chp_sel - 1], ok = !cur || chipSame(cur.v), sv = $("#chipSave");
  sv.disabled = ok;
  if (sv.dataset.ok !== String(ok)) { sv.dataset.ok = ok; sv.textContent = ok ? "Son enregistré" : "Enregistrer le son"; }
  for (const b of $$("[data-cwave]")) b.setAttribute("aria-pressed", +b.dataset.cwave === EQ.chp_wave);
  for (const b of $$("[data-cseq]")) b.setAttribute("aria-pressed", +b.dataset.cseq === EQ.chp_seq);
}
(function buildChip() {
  const box = $("#chip"), ico = p => `<svg viewBox="0 0 24 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="${p}"/></svg>`;
  const notes = a => { const lo = Math.min(...a), w = 22 / a.length, k = 9 / Math.max(12, Math.max(...a) - lo);
    return a.map((s, i) => s === null ? "" : `M${(1 + i * w).toFixed(1)} ${(10.5 - (s - lo) * k).toFixed(1)}h${Math.max(1, w - 1).toFixed(1)}`).join(""); };
  const btn = (k, i, t, p) => `<button type="button" data-${k}="${i}" title="${t}" aria-label="${t}">${ico(p)}</button>`;
  $("#chipWave").innerHTML = CHW.map(([t, p], i) => btn("cwave", i, t, p)).join("");
  $("#chipSeq").innerHTML = CHQ.map(([t, a], i) => btn("cseq", i, t, notes(a))).join("");
  for (const b of $$("[data-cwave]", box)) b.onclick = () => eqChange({chp_wave: +b.dataset.cwave});
  for (const b of $$("[data-cseq]", box)) b.onclick = () => eqChange({chp_seq: +b.dataset.cseq});
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, small: true, def: EQDEF[key], change: v => eqChange({[key]: v})});
  KN.chp_level = Slide($('[data-k="chp_level"]', box), {aria: "Niveau des sons 8 bits (crête, dBFS)", min: -60, max: -3, step: 0.5, fmt: fmtDb,
    def: EQDEF.chp_level, change: v => eqChange({chp_level: v})});
  mk("chp_pitch", {label: "Hauteur", aria: "Hauteur du son 8 bits, au départ", min: 30, max: 5000, log: true, snap: snapHz, fmt: fmtHz});
  mk("chp_slide", {label: "Glissé", aria: "Glissé de la hauteur jusqu'à la fin du son, en demi-tons", min: -48, max: 48, step: 1, bip: true, fmt: fmtSt});
  mk("chp_rate", {label: "Vitesse", aria: "Vitesse du motif, en notes par seconde", min: 1, max: 40, log: true, snap: v => v < 10 ? Math.round(v * 2) / 2 : Math.round(v), fmt: v => [nf(v, v % 1 ? 1 : 0), "/s"]});
  mk("chp_len", {label: "Durée", aria: "Durée du son 8 bits", min: 20, max: 3000, log: true, snap: v => v < 100 ? Math.round(v) : Math.round(v / 10) * 10, fmt: fmtMs});
  mk("chp_hold", {label: "Tenue", aria: "Tenue à plein niveau, avant la descente, en pourcentage de la durée", min: 0, max: 100, step: 5, fmt: v => [nf(v, 0), "%"]});
  $("#chipPlay").onclick = () => chipSend(0);
  $("#chipHold").onclick = () => chipHold(!CHIP.on);
  $("#chipSave").onclick = chipSave;
})();
