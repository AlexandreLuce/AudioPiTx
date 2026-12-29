// indicateurs : niveau RMS de chaque bande en sortie (relevé de l'émetteur 1.11 ou plus), retombée douce
function drawLv(list, b, t, lo = GLO, hi = GHI) {
  list.forEach((g, i) => {
    const v = b ? Math.max(lo, b[i]) : lo;
    g.lv = v > g.lv ? v : Math.max(v, g.lv - 0.5);
    if (g.lv >= g.hold || t - g.holdT > 1500) { g.hold = g.lv; g.holdT = t; }
    const p = clamp((g.lv - lo) / (hi - lo), 0, 1), ph = clamp((g.hold - lo) / (hi - lo), 0, 1);
    g.m.style.height = (100 - p * 100) + "%";
    g.h.style.bottom = `calc(${ph * 100}% - 1px)`;
    g.h.style.opacity = g.hold > lo + 1 ? 1 : 0;
  });
}
function drawGeq(t) {
  if (!esBands) return;                                  // indicateurs ni affichés ni demandés
  if (EQ.eq_on) drawLv(PLV, LV && LV.pbands, t);
  if (EQ.geq_on) drawLv(GLV, LV && LV.bands, t);
}

function renderEq() {
  for (const b of BANDS) KN[b.p + "q"].range(0.3, qMax(b));
  for (const k in KN) KN[k].set(EQ[k]);
  let kills = 0;
  for (const b of BANDS) {
    const byp = !!EQ[b.p + "byp"], kill = !!EQ[b.p + "kill"], card = $(`#band-${b.i}`), led = $(".led", card);
    card.classList.toggle("off", byp);
    card.classList.toggle("killed", kill && !byp);
    led.setAttribute("aria-checked", !byp);
    led.textContent = byp ? "BYP" : "ON";
    $(".kill", card).setAttribute("aria-pressed", kill);
    for (const s of $$("[data-shape]", card)) s.setAttribute("aria-pressed", +s.dataset.v === (isShelf(b) ? 1 : 0));
    if (kill && !byp) kills++;
  }
  const pOn = !!EQ.eq_on, byp = !!EQ.bypass, mix = mixOn(), gOn = geqOn() || fltOn() || fxOn() || dlyOn() || riaOn() || mix;
  $("#eqCard").style.display = pOn ? "" : "none";
  $("#dspHint").hidden = pOn || !!EQ.geq_on || !!EQ.flt_on || !!EQ.fx_on || !!EQ.dly_on || !!EQ.sir_on || !!EQ.ria_on || !!EQ.mix_on;
  $("#eqCard").classList.toggle("byp", byp);
  $("#bypass").setAttribute("aria-checked", byp);
  $("#geqCard").style.display = EQ.geq_on ? "" : "none";
  $("#geqCard").classList.toggle("byp", !!EQ.geq_bypass);
  $("#geqBypass").setAttribute("aria-checked", !!EQ.geq_bypass);
  const off = (!pOn || byp) && !gOn;
  const active = BANDS.filter(b => !EQ[b.p + "byp"]).length;
  // chaîne audio de « Flux & réglages » : un traitement par ligne (jamais d'ascenseur dans la carte)
  const L = [], hz = f => fmtHz(f).join(" "), sdb = v => `${v > 0 ? "+" : v < 0 ? "−" : ""}${nf(Math.abs(v), 1)} dB`;
  if (EQ.in_gain) L.push(`Entrée ${sdb(EQ.in_gain)}`);
  if (EQ.ria_on) L.push(EQ.ria_bypass ? "RIAA en bypass" : `RIAA ${sdb(EQ.ria_gain)}`);
  if (pOn) L.push(byp ? "Paramétrique en bypass" : `Paramétrique : ${active} bande${active > 1 ? "s" : ""}${kills ? ` · ${kills} kill` : ""}`);
  if (EQ.geq_on) L.push(EQ.geq_bypass ? "10 bandes en bypass" : geqOn() ? "10 bandes" : "10 bandes à plat");
  if (EQ.flt_on) {
    const fu = FU.filter(u => !EQ[u.p + "bypass"]).map(u => `${u.n} ${FLT_T[EQ[u.p + "type"]].toLowerCase()} ${hz(EQ[u.p + "freq"])}${EQ[u.p + "kill"] ? " kill" : ""}`);
    L.push(fu.length ? `Filtre ${fu.join(" · ")}` : "Filtres en bypass");
  }
  if (EQ.sir_on) L.push("Sirène dub");
  if (EQ.dly_on) L.push(EQ.dly_bypass ? "Délai en bypass" : `Délai ${EQ.dly_mode ? "BBD" : "bande"} ${fmtMs(EQ.dly_time).join(" ")}`);
  if (EQ.fx_on) L.push(EQ.fx_bypass ? "Effets en bypass" : [(mix || EQ.echo_level > 0) && `Écho ${fmtMs(EQ.echo_time).join(" ")}`,
    (mix || EQ.rev_level > 0) && `Réverb ${fmtS(EQ.rev_time).join(" ")}`].filter(Boolean).join(" · ") || "Effets à 0 %");
  if (EQ.mix_on) L.push(mix ? "Mixage : entrée, sirène, effets" : "Mixage en bypass");
  if (EQ.gain) L.push(`Sortie ${sdb(EQ.gain)}`);                 // gain général : en fin de chaîne
  if (EQ.lim_on) L.push("Limiteur −1 dBFS");
  $("#fEq").innerHTML = (L.length ? L : ["Aucun traitement"]).map(t => `<span>${esc(t)}</span>`).join("");
  $("#fEqN").style.setProperty("--z", off ? "var(--warn)" : "var(--acc2)");
  limRender();
  drawCurve();
  renderFlt();
  renderDly();
  renderSir();
  renderRia();
  renderFx();
  renderMix();
  eqKnown = true;
  connectLevel();                                        // plugin d'égaliseur activé ou arrêté : indicateurs ou non
}

// Seuls les réglages touchés sont envoyés : un changement fait ailleurs (autre navigateur, appli, plugin MIDI)
// n'est jamais écrasé par l'état, peut-être en retard, de cette page.
let sendT = 0, sending = false, again = false, eqDirty = {};
function eqChange(patch) {
  Object.assign(EQ, patch);
  for (const k in patch) eqDirty[k] = 1;
  for (const b of BANDS) if (isShelf(b) && EQ[b.p + "q"] > 2) { EQ[b.p + "q"] = 2; eqDirty[b.p + "q"] = 1; }
  eqTouched = performance.now();
  renderEq();
  if (!sendT) sendT = setTimeout(sendEq, 60);
}
async function sendEq() {
  sendT = 0;
  if (sending) { again = true; return; }
  const body = {};
  for (const k in eqDirty) body[k] = EQ[k];
  eqDirty = {};
  if (!Object.keys(body).length) return;
  sending = true;
  let res = null;
  try { res = await api("/api/eq", body); }
  catch (e) { toast("Égaliseur non appliqué", e.message, "err"); }
  sending = false;
  if (again) { again = false; sendEq(); }
  else if (res && !dragging && !Object.keys(eqDirty).length) {     // état complet du Pi (changements des autres compris)
    for (const k in EQDEF) if (k in res && !(k in body)) EQ[k] = k.endsWith("freq") ? snapHz(res[k]) : res[k];
    renderEq();
  }
}
// Réglage appliqué par le moteur (autre navigateur, redémarrage…) : repris si l'on ne touche à rien
function syncEq(e) {
  if (!e || dragging || sending || sendT || performance.now() - eqTouched < 2500) return;
  const tol = k => isFlag(k) ? 0 : k.endsWith("freq") ? 0.6 : 0.011;
  let diff = false;
  for (const k in EQDEF) if (k in e && Math.abs(e[k] - EQ[k]) > tol(k)) diff = true;
  if (diff) {
    for (const k in EQDEF) if (k in e) EQ[k] = k.endsWith("freq") ? snapHz(e[k]) : e[k];
    renderEq();
  }
}

$("#bypass").onclick = () => eqChange({bypass: EQ.bypass ? 0 : 1});
// Réglages par défaut, le même bouton sur chaque carte : un premier appui l'arme (3 s), le second remet ; jamais le
// bypass de la carte ni les préréglages
const RST = {
  peq: () => { const z = {}; for (const b of BANDS) Object.assign(z, {[b.p + "gain"]: 0, [b.p + "kill"]: 0, [b.p + "byp"]: 0}); return z; },
  eq10: () => Object.fromEntries(GEQ.map((f, i) => [`geq_${i + 1}`, 0])),
  filter: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^flt2?_/.test(k) && !/_(on|bypass)$/.test(k)).map(k => [k, EQDEF[k]])),
  delay: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^dly_/.test(k) && !/_(on|bypass)$/.test(k)).map(k => [k, EQDEF[k]])),
  echo: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^(echo|rev)_/.test(k)).map(k => [k, EQDEF[k]])),
  siren: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^sir_/.test(k) && k !== "sir_on").map(k => [k, EQDEF[k]])),
  mixer: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^mix_((in|sir)_(level|mute|flt|dly|echo|rev)|(flt|dly|echo|rev)_(ret|mute))$/.test(k)).map(k => [k, EQDEF[k]])),
  riaa: () => Object.fromEntries(Object.keys(EQDEF).filter(k => /^ria_/.test(k) && !/_(on|bypass)$/.test(k)).map(k => [k, EQDEF[k]])),
};
for (const b of $$("[data-rst]")) {
  let t = 0;
  const disarm = () => { clearTimeout(t); t = 0; b.classList.remove("arm"); };
  b.onclick = () => {
    if (!t) { b.classList.add("arm"); t = setTimeout(disarm, 3000); return; }
    disarm();
    eqChange(RST[b.dataset.rst]());
  };
  b.addEventListener("blur", disarm);
}

// pastilles déplaçables sur la courbe
(function handles() {
  const svg = $("#eqsvg");
  const toSvg = e => { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); };
  for (const h of $$(".hdl", svg)) {
    const b = BANDS[h.dataset.b - 1], F = b.p + "freq", G = b.p + "gain", Q = b.p + "q";
    h.addEventListener("pointerdown", e => { h.setPointerCapture(e.pointerId); dragging = true; e.preventDefault(); });
    h.addEventListener("pointermove", e => {
      if (!h.hasPointerCapture(e.pointerId)) return;
      const p = toSvg(e);
      eqChange({[F]: snapHz(clamp(xf(p.x), b.fmin, b.fmax)), [G]: clamp(Math.round(yd(p.y) * 2) / 2, -12, 12)});
    });
    const end = () => { dragging = false; };
    h.addEventListener("pointerup", end);
    h.addEventListener("pointercancel", end);
    h.addEventListener("wheel", e => {             // molette : gain ; Maj + molette : largeur Q
      e.preventDefault();
      const d = e.deltaY < 0 ? 1 : -1;
      if (e.shiftKey) eqChange({[Q]: clamp(snapQ(EQ[Q] * Math.pow(1.1, d)), 0.3, qMax(b))});
      else eqChange({[G]: clamp(EQ[G] + d * 0.5, -12, 12)});
    }, {passive: false});
    h.addEventListener("keydown", e => {
      const m = {ArrowUp: [0, .5], ArrowDown: [0, -.5], ArrowRight: [1, 0], ArrowLeft: [-1, 0]}[e.key];
      if (!m) return;
      e.preventDefault();
      eqChange({[F]: snapHz(clamp(EQ[F] * Math.pow(1.06, m[0]), b.fmin, b.fmax)), [G]: clamp(EQ[G] + m[1], -12, 12)});
    });
  }
})();

