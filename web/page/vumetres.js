/* ---------- Vumètres ---------- */
const MIN_DB = -60, pct = db => clamp((db - MIN_DB) / -MIN_DB * 100, 0, 100);
const GLO = -66, GHI = -6;                          // échelle des indicateurs du 10 bandes (RMS d'une octave, dBFS)
const MTR = {};
(function buildMeters() {
  const marks = [-60, -48, -36, -24, -18, -12, -6, -3, 0].map(d => `<span${[-48, -18, -3].includes(d) ? ' class="n"' : ""} style="left:${pct(d)}%">${d}</span>`).join("");
  const cf = `Facteur de crête sur 3 secondes : écart entre la crête la plus haute et le niveau moyen (RMS). Plus il est grand, plus le son est dynamique ; s'il baisse entre l'entrée et la sortie, un traitement écrase les crêtes.`;
  $("#meters").innerHTML = [["in", "Entrée", "ADC"], ["out", "Sortie", "VBAN · Sendspin · DLNA · Snapcast · AirPlay"]].map(([io, name, what]) =>
    `<div class="mgroup"><h3>${name}<small>${what}</small><small class="cf" id="cf-${io}" title="${cf}" hidden></small></h3>` +
    [0, 1].map(c => `<div class="meter" id="m-${io}${c}"><b>${"GD"[c]}</b><div class="bar"><i class="rms"></i><i class="mask"></i><i class="hold"></i></div>
      <div class="mv"><span class="v">—</span><small class="r"></small><i class="clip" title="Saturation"></i></div></div>`).join("") +
    `<div class="scale"><i></i><div>${marks}</div><i></i></div></div>`).join("");
  for (const io of ["in", "out"]) for (const c of [0, 1]) {
    const el = $(`#m-${io}${c}`);
    MTR[io + c] = {peak: MIN_DB, hold: MIN_DB, holdT: 0, clipT: -1e9, mask: $(".mask", el), rms: $(".rms", el),
      holdEl: $(".hold", el), clip: $(".clip", el), v: $(".v", el), r: $(".r", el), d: null};
  }
})();

let LV = null;
function onLevel(d) {
  LV = d.in ? d : null;
  $("#vuErr").textContent = d.in ? (d.stall ? "Aucun échantillon reçu : carte ADC branchée et alimentée ? (à quartz : mode maître ; PCM1802 : maître 256 fs, POW à 3,3 V, SCKI sur la broche 7)" : "") : (d.error || "");
  for (const io of ["in", "out"]) for (const c of [0, 1]) {
    const m = MTR[io + c], x = LV && LV[io][c];
    m.d = x;
    m.v.textContent = x ? x[0].toFixed(1) : "—";
    m.r.textContent = x ? x[1].toFixed(1) : "";
  }
  if (LV) {
    $("#lvlInfo").textContent = `crête · RMS en dBFS · ${(LV.rate / 1000).toLocaleString(LOC)} kHz`;
    if (LV.rate !== FS) { FS = LV.rate; drawCurve(); if (EQ.flt_on) drawFlt(); }
    fxLive();
    dlyLive();
    sirLive();
    syncEq(LV.eq);
  }
  bpRender();
  limRender();
  crestRender();
}
// Facteur de crête de l'entrée et de la sortie, sur les 3 dernières secondes de relevés ; caché sans son
const CREST = {in: [], out: []};
let crestT = 0;
function crestRender() {
  const t = performance.now();
  for (const io of ["in", "out"]) {
    const q = CREST[io];
    if (!LV || LV.stall) q.length = 0;
    else q.push([t, Math.max(LV[io][0][0], LV[io][1][0]), (10 ** (LV[io][0][1] / 10) + 10 ** (LV[io][1][1] / 10)) / 2]);
    while (q.length && t - q[0][0] > 3000) q.shift();
  }
  if (t - crestT < 500 && LV) return;                      // deux fois par seconde : lisible
  crestT = t;
  for (const io of ["in", "out"]) {
    const q = CREST[io], pk = Math.max(...q.map(x => x[1])), rms = 10 * Math.log10(q.reduce((s, x) => s + x[2], 0) / q.length), el = $("#cf-" + io);
    el.hidden = !(pk > MIN_DB);
    if (!el.hidden) el.textContent = `crête/RMS ${nf(pk - rms, 1)} dB`;
  }
}
// Limiteur de sortie : interrupteur, et réduction en cours (dB), gardée une seconde pour être lisible
let limGr = 0, limT = 0, limPi2 = false;
// Pi 2 : limiteur sans True Peak (moteur 2.18.1), pour ménager son processeur : plafond en dBFS
function limModel(model) {
  if (limPi2 || !/^Raspberry Pi 2 /.test(model || "")) return;
  limPi2 = true;
  $("#limBtn").title = "Limiteur : retient les crêtes de la sortie à −1 dBFS au lieu de les couper net (saturation) quand un gain ou un égaliseur pousse le son trop fort. Sur un Pi 2, les crêtes qui naissent entre deux échantillons (True Peak) ne sont pas recherchées, pour ménager son processeur. Retard ajouté : moins de 2 ms. Éteint, il ne touche pas au son.";
  if (EQ.lim_on) renderEq();
}
$("#limBtn").onclick = () => eqChange({lim_on: EQ.lim_on ? 0 : 1});
function limRender() {
  const gr = LV && LV.lim || 0, t = performance.now(), b = $("#limGr");
  $("#limBtn").setAttribute("aria-checked", !!EQ.lim_on);
  b.hidden = !EQ.lim_on;
  if (gr >= limGr || t - limT > 1000) { limGr = gr; limT = t; }
  b.textContent = limGr >= 0.1 ? `−${nf(limGr, 1)} dB` : "0 dB";
  b.classList.toggle("act", limGr >= 0.1);
}
// Voyant bit-perfect (moteur 2.1 ou plus) : allumé quand rien ne touche au son (gain d'entrée à 0 dB, égaliseurs et
// filtre en bypass ou neutres) ; sinon, les traitements en cause dans l'infobulle
function bpRender() {
  const el = $("#bpLed"), on = LV && LV.bitperfect;
  el.hidden = !LV || LV.bitperfect === undefined || !!LV.stall;
  if (el.hidden) return;
  el.classList.toggle("on", !!on);
  el.textContent = "BitPerfect";                           // voyant allumé ou éteint, la raison dans l'infobulle
  const why = [];
  if (EQ.in_gain) why.push(`gain d'entrée ${EQ.in_gain > 0 ? "+" : ""}${nf(EQ.in_gain, 1)} dB`);
  if (EQ.eq_on && !EQ.bypass) why.push("égaliseur paramétrique en service");
  if (geqOn()) why.push("égaliseur 10 bandes en service");
  if (mixOn()) why.push("mixage en service");             // les effets sont dans son mélange
  else {
    if (fltOn()) why.push("filtre résonant en service");
    if (dlyOn()) why.push("délai analogique en service");
    else if (dlyTrail()) why.push("répétitions du délai en cours");
    if (fxOn()) why.push("écho ou réverbération en service");
    else if (fxTrail()) why.push("traîne de l'écho ou de la réverbération en cours");
  }
  if (EQ.lim_on) why.push("limiteur en service");
  el.title = on
    ? "BitPerfect : sortie du moteur identique au bit près aux 24 bits de la carte ADC, rien ne touche au son. Les flux en 24 bits "
      + "sans perte (VBAN 24 bits, Snapcast FLAC ou PCM, DLNA WAV ou FLAC, Sendspin, écoute) le transmettent tel quel."
    : "BitPerfect éteint : le son est recalculé (puis arrondi à 24 bits)" + (why.length ? " : " + why.join(", ") : " (transition en cours)")
      + ". Pour l'allumer : gain d'entrée à 0 dB, égaliseurs, filtre, effets et mixage en bypass, limiteur éteint.";
}
// bands=1 : le moteur calcule les indicateurs des bandes. Demandé seulement si un égaliseur est déplié dans la console
// affichée (avant le premier relevé : on le suppose présent) ; sinon le flux est rouvert sans.
let es = null, esBands = null, eqKnown = false, esT = 0;
function bandsWanted() {
  return CON.classList.contains("on") && [["eqCard", "eq_on"], ["geqCard", "geq_on"]]
    .some(([id, k]) => (!eqKnown || EQ[k]) && !$("#" + id).classList.contains("folded"));
}
// Page cachée (autre onglet du navigateur, téléphone en veille) : flux fermé, 20 relevés par seconde pour rien sur le Pi.
function connectLevel() {
  if (document.hidden || noAuth) { if (es) es.close(); es = null; return; }
  const b = bandsWanted();
  if (es && b === esBands) return;
  if (es) es.close();
  esBands = b;
  es = new EventSource(b ? "/api/level?bands=1" : "/api/level");
  esT = performance.now();
  es.onmessage = e => { esT = performance.now(); try { onLevel(JSON.parse(e.data)); } catch (_) {} };
  const src = es;
  es.onerror = () => {
    onLevel({error: "Connexion au vumètre perdue, nouvelle tentative…"});
    // réponse en erreur (page qui redémarre, trop de connexions) : le navigateur abandonne pour de bon, on rouvre
    if (src.readyState === EventSource.CLOSED) setTimeout(() => { if (es === src) { es = null; connectLevel(); } }, 3000);
  };
}
// Le Pi envoie un message toutes les 5 s au moins : silence plus long, connexion morte sans prévenir (courant coupé, Wi-Fi perdu)
setInterval(() => {
  if (!es || performance.now() - esT < 8000) return;
  onLevel({error: "Connexion au vumètre perdue, nouvelle tentative…"});
  es.close(); es = null;
  connectLevel();
}, 2000);
window.lvTabHook = connectLevel;
document.addEventListener("visibilitychange", connectLevel);
function drawMeters(t) {
  const shown = CON.classList.contains("on");                           // autre onglet : crêtes suivies, rien de dessiné
  for (const k in MTR) {
    const m = MTR[k], p = m.d ? m.d[0] : MIN_DB;
    m.peak = p > m.peak ? p : Math.max(p, m.peak - 0.4);                // retombée ~24 dB/s
    if (m.peak >= m.hold || t - m.holdT > 1500) { m.hold = m.peak; m.holdT = t; }
    if (m.d && m.d[2]) m.clipT = t;
    if (!shown) continue;
    m.mask.style.width = (100 - pct(m.peak)) + "%";
    m.rms.style.width = (m.d ? pct(m.d[1]) : 0) + "%";
    m.holdEl.style.left = `calc(${pct(m.hold)}% - 2px)`;
    m.holdEl.style.opacity = m.hold > MIN_DB ? 1 : 0;
    m.clip.classList.toggle("on", t - m.clipT < 2000);
  }
  drawGeq(t);
  if (shown) drawMix(t);
  requestAnimationFrame(drawMeters);
}

