/* ---------- Sirène dub : pad à tenir (renouvelé chaque seconde : le Pi la relâche seul si la page disparaît),
 * maintien, réglages ---------- */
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
(function buildSir() {
  const box = $("#sirCard");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  mk("sir_pitch", {label: "Hauteur", aria: "Hauteur de la sirène", min: 30, max: 5000, log: true, snap: snapHz, fmt: fmtHz});
  mk("sir_level", {label: "Niveau", aria: "Niveau de la sirène (crête, dBFS)", min: -60, max: -3, step: 0.5, small: true, fmt: fmtDb});
  mk("sir_tone", {label: "Tonalité", aria: "Tonalité de la sirène (passe-bas)", min: 200, max: 20000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  mk("sir_rate", {label: "Vitesse", aria: "Vitesse de la modulation", min: 0.05, max: 40, log: true, small: true,
    snap: v => v < 1 ? Math.round(v * 100) / 100 : v < 10 ? Math.round(v * 10) / 10 : Math.round(v), fmt: v => [nf(v, v < 1 ? 2 : v < 10 ? 1 : 0), "Hz"]});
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
  $("#sirHold").onclick = () => { SIR.latch = !SIR.latch; SIR.lt = performance.now(); sirLive(); sirSend(SIR.latch ? {gate: 1, mode: "latch"} : {gate: 0}); };
})();
function sirLive() {                                     // sirène qui sonne : relevé du moteur 2.7 (ou appui en cours)
  const e = LV && LV.eq, gate = !!e && !!e.sir_gate, calm = performance.now() - SIR.lt > 1000;
  // déclenchée ailleurs (appli, surface MIDI, autre page) : vue comme maintenue ; arrêtée ailleurs : plus maintenue
  if (calm && !SIR.held && e && "sir_gate" in e) SIR.latch = gate;
  $("#sirPad").setAttribute("aria-pressed", SIR.held || SIR.latch || (calm && gate));
  $("#sirLive").hidden = !(SIR.held || SIR.latch || gate || (!!e && !!e.sir_act));
  $("#sirHold").setAttribute("aria-checked", SIR.latch);
}
function renderSir() {
  const c = $("#sirCard");
  c.style.display = EQ.sir_on ? "" : "none";
  for (const b of $$("[data-swave]", c)) b.setAttribute("aria-pressed", +b.dataset.swave === EQ.sir_wave);
  for (const b of $$("[data-slfo]", c)) b.setAttribute("aria-pressed", +b.dataset.slfo === EQ.sir_lfo);
  if (!EQ.sir_on && SIR.held) sirPress(false);
  sirLive();
}

