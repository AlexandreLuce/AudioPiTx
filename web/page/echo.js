/* ---------- Écho et réverbération : réponse dans le temps (son direct, échos, enveloppe de la traîne) ---------- */
const fmtMs = v => v >= 1000 ? [(v / 1000).toLocaleString(LOC, {maximumFractionDigits: 2}), "s"] : [String(Math.round(v)), "ms"];
const fmtS = v => [v.toLocaleString(LOC, {minimumFractionDigits: v < 1 ? 2 : 1, maximumFractionDigits: v < 1 ? 2 : 1}), "s"];
const fmtPct = v => [String(Math.round(v)), "%"];
let XW = 640, XH = 150;                                 // suivent la largeur affichée (texte à 11 px comme les égaliseurs)
const XL = 34, XR = 10, XT = 10, XB = 20, XDB = -60;
new ResizeObserver(() => {
  const w = Math.round($("#fxsvg").clientWidth);
  if (!w || w === XW) return;
  XW = w;
  XH = clamp(Math.round(w * 0.22), 140, 200);
  $("#fxsvg").setAttribute("viewBox", `0 0 ${XW} ${XH}`);
  fxSpan = null;
  drawFx();
}).observe($("#fxsvg"));
let fxSpan = 0;
(function buildFx() {
  const box = $("#fxCard");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  mk("echo_level", {label: "Niveau", aria: "Niveau de l'écho (envoi)", min: 0, max: 100, step: 1, fmt: fmtPct});
  mk("echo_time", {label: "Temps", aria: "Temps de l'écho", min: 10, max: 2000, log: true, small: true, fmt: fmtMs,
    snap: v => { const s = v < 100 ? 1 : v < 1000 ? 5 : 10; return Math.round(v / s) * s; }});
  mk("echo_fb", {label: "Répétitions", aria: "Répétitions de l'écho (contre-réaction)", min: 0, max: 95, step: 1, small: true, fmt: fmtPct});
  mk("echo_tone", {label: "Tonalité", aria: "Tonalité des répétitions (passe-bas)", min: 500, max: 20000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  mk("rev_level", {label: "Niveau", aria: "Niveau de la réverbération (envoi)", min: 0, max: 100, step: 1, fmt: fmtPct});
  mk("rev_size", {label: "Taille", aria: "Taille de la salle", min: 0, max: 100, step: 1, small: true, fmt: fmtPct});
  mk("rev_time", {label: "Durée", aria: "Durée de la réverbération (RT60)", min: 0.2, max: 10, log: true, small: true, fmt: fmtS,
    snap: v => v < 1 ? Math.round(v * 20) / 20 : Math.round(v * 10) / 10});
  mk("rev_damp", {label: "Amortis.", aria: "Amortissement des aigus", min: 0, max: 100, step: 1, small: true, fmt: fmtPct});
  mk("rev_pre", {label: "Pré-délai", aria: "Pré-délai de la réverbération", min: 0, max: 250, step: 1, small: true, fmt: v => [String(Math.round(v)), "ms"]});
  $("#fxBypass").onclick = () => eqChange({fx_bypass: EQ.fx_bypass ? 0 : 1});
  for (const el of $$("[data-eping]", box)) el.onclick = () => eqChange({echo_ping: +el.dataset.eping});
  let taps = [];                                         // tap tempo : moyenne des derniers intervalles
  $("#fxTap").onclick = () => {
    const t = performance.now(), b = $("#fxTap");
    if (taps.length && t - taps[taps.length - 1] > 2500) taps = [];
    taps.push(t);
    if (taps.length > 6) taps.shift();
    b.setAttribute("aria-pressed", "true");
    setTimeout(() => b.setAttribute("aria-pressed", "false"), 90);
    if (taps.length >= 2) eqChange({echo_time: clamp(Math.round((taps[taps.length - 1] - taps[0]) / (taps.length - 1)), 10, 2000)});
  };
})();
function fxRepeats() {                                   // échos au-dessus de -60 dB (sans la tonalité)
  const l = EQ.echo_level / 100, fb = EQ.echo_fb / 100;
  if (l <= 0) return 0;
  const lead = 20 * Math.log10(l);
  if (lead < XDB) return 0;
  return fb <= 0 ? 1 : Math.min(200, 1 + Math.floor((lead - XDB) / (-20 * Math.log10(fb))));
}
function drawFx() {
  const n = fxRepeats(), hf = EQ.rev_time * (1 - 0.92 * EQ.rev_damp / 100);
  const need = Math.max(n * EQ.echo_time / 1000, EQ.rev_level > 0 ? EQ.rev_pre / 1000 + EQ.rev_time : 0, 0.3);
  const span = [0.5, 1, 2, 3, 5, 8, 12, 20].find(v => v >= need * 1.05) || 20;
  const tx = t => XL + t / span * (XW - XL - XR), dyx = db => XT + Math.max(XDB, Math.min(0, db)) / XDB * (XH - XT - XB);
  if (span !== fxSpan) {
    fxSpan = span;
    let g = "";
    const step = span <= 1 ? 0.1 : span <= 3 ? 0.5 : span <= 8 ? 1 : 2;
    for (let t = 0; t <= span + 1e-9; t += step) {
      const x = tx(t).toFixed(1), lab = t.toLocaleString(LOC, {maximumFractionDigits: 1}) + (t ? "" : " s");
      g += `<line class="gl" x1="${x}" x2="${x}" y1="${XT}" y2="${XH - XB}"/><text x="${x}" y="${XH - 6}" text-anchor="${t ? t >= span - 1e-9 ? "end" : "middle" : "start"}">${lab}</text>`;
    }
    for (const d of [0, -20, -40, -60]) {
      const y = dyx(d).toFixed(1);
      g += `<line class="gl${d ? "" : " z"}" x1="${XL}" x2="${XW - XR}" y1="${y}" y2="${y}"/><text x="${XL - 6}" y="${y}" text-anchor="end" dominant-baseline="central">${d}</text>`;
    }
    $("#fxGrid").innerHTML = g;
  }
  const y0 = dyx(XDB).toFixed(1);
  let taps = `<line class="d" x1="${tx(0).toFixed(1)}" x2="${tx(0).toFixed(1)}" y1="${y0}" y2="${dyx(0).toFixed(1)}"><title>Son direct</title></line>`;
  for (let k = 1; k <= n && k * EQ.echo_time / 1000 <= span; k++) {
    const db = 20 * Math.log10(EQ.echo_level / 100) + (k - 1) * 20 * Math.log10(Math.max(EQ.echo_fb / 100, 1e-9));
    const x = tx(k * EQ.echo_time / 1000).toFixed(1), side = EQ.echo_ping ? (k % 2 ? "l" : "r") : "l";
    taps += `<line class="${side}" x1="${x}" x2="${x}" y1="${y0}" y2="${dyx(db).toFixed(1)}"/>`;
  }
  $("#fxTaps").innerHTML = taps;
  if (EQ.rev_level > 0) {                                 // enveloppe : niveau de l'envoi, -60 dB après la durée
    const a = EQ.rev_pre / 1000, top = 20 * Math.log10(EQ.rev_level / 100) - 6;
    const xe = t => tx(Math.min(span, t)).toFixed(1), at = (T, t) => dyx(top + (XDB - top) * Math.min(1, (t - a) / T)).toFixed(1);
    $("#fxRev").setAttribute("d", `M${xe(a)} ${y0}L${xe(a)} ${dyx(top).toFixed(1)}L${xe(a + EQ.rev_time)} ${at(EQ.rev_time, Math.min(span, a + EQ.rev_time))}L${xe(a + EQ.rev_time)} ${y0}Z`);
    $("#fxRevHf").setAttribute("d", EQ.rev_damp > 0 ? `M${xe(a)} ${dyx(top).toFixed(1)}L${xe(a + hf)} ${at(hf, Math.min(span, a + hf))}` : "");
  } else {
    $("#fxRev").setAttribute("d", "");
    $("#fxRevHf").setAttribute("d", "");
  }
  // en direct : le tempo de l'écho (pour le caler sur la musique) et les alertes ; le reste se lit sur le graphique
  const hot = EQ.echo_fb >= 85 && EQ.echo_level > 0;
  const ebpm = Math.round(60000 / EQ.echo_time), eb = EQ.echo_level > 0 && ebpm >= 30 && ebpm <= 300;
  $("#fxInfo").textContent = (eb ? `Écho ${ebpm} BPM` : "")
    + (hot ? `${eb ? " · " : ""}répétitions très longues : la sortie peut saturer` : "");
  $("#fxInfo").classList.toggle("warn", hot);
}
// Préréglages : gardés par chaque plugin (écho et réverbération : 5 ; égaliseurs et filtre : 3), état publié, lu avec
// l'Enregistreur par /api/console ; un seul groupe armé (« Rec ») à la fois
const PRE = {};                                          // plugin -> {arm, t, d (préréglages publiés), p (en marche)}
const preGroup = pid => $(`[data-pre="${pid}"]`);
function presetRender(pid, p) {
  const g = preGroup(pid), st = PRE[pid] || (PRE[pid] = {arm: false, t: 0, d: null, p: null});
  if (!g) return;
  st.p = p;
  const d = p && p.status && p.status.data, btns = $$("[data-preset]", g);
  // statut des plugins : valeurs simples seulement, d'où p1…pN (noms) et p1d…pNd (descriptions)
  st.d = d && typeof d.preset === "number"
    ? {preset: d.preset, presets: btns.map(b => { const k = "p" + b.dataset.preset; return d[k] ? {name: d[k], desc: d[k + "d"] || ""} : null; })}
    : null;                                               // plugin arrêté, ou d'une version sans préréglages
  const off = !p ? "Plugin arrêté" : !st.d ? "Plugin à mettre à jour pour avoir les préréglages" : "";
  btns.forEach(b => {
    const i = +b.dataset.preset, pr = st.d && st.d.presets[i - 1];
    b.disabled = !!off;
    b.setAttribute("aria-current", !!st.d && st.d.preset === i);
    b.title = off || (st.arm ? `Enregistrer les réglages en cours dans le préréglage ${i}` + (pr ? ` (remplace « ${pr.name} »)` : "")
      : pr ? `${i}. ${pr.name} : ${pr.desc}` : `Préréglage ${i}`);
  });
  $(".prerec", g).disabled = !!off;
  const cur = st.d && st.d.preset ? st.d.presets[st.d.preset - 1] : null, name = $(".prename", g);
  if (name) name.textContent = st.arm ? "choisir le numéro où enregistrer…" : off ? off.toLowerCase() : cur ? `${st.d.preset}. ${cur.name}` : "réglage modifié";
}
function presetArm(pid, on) {
  if (on) for (const k in PRE) if (k !== pid && PRE[k].arm) presetArm(k, false);
  const st = PRE[pid], g = preGroup(pid);
  st.arm = on;
  clearTimeout(st.t);
  if (on) st.t = setTimeout(() => presetArm(pid, false), 8000);   // sans choix en 8 s : annulé
  $(".prerec", g).setAttribute("aria-pressed", on);
  g.classList.toggle("arm", on);
  presetRender(pid, st.p);
}
async function presetCmd(pid, c, what) {
  try { await api("/api/plugins", {action: "command", id: pid, command: c}); toast(what, "", "ok"); }
  catch (err) { toast(what, err.message, "err"); }
  setTimeout(recPoll, 600);
}
document.addEventListener("keydown", e => { if (e.key === "Escape") for (const k in PRE) if (PRE[k].arm) presetArm(k, false); });
$$("[data-pre]").forEach(g => {
  const pid = g.dataset.pre;
  presetRender(pid, null);
  $(".prerec", g).onclick = () => presetArm(pid, !PRE[pid].arm);
  $$("[data-preset]", g).forEach(b => b.onclick = () => {
    const i = b.dataset.preset, st = PRE[pid], pr = st.d && st.d.presets[i - 1];
    if (st.arm) { presetArm(pid, false); presetCmd(pid, "save" + i, `Préréglage ${i} enregistré`); }
    else presetCmd(pid, "preset" + i, `Préréglage ${i}` + (pr ? ` : ${pr.name}` : ""));
  });
});
function fxLive() {                                      // traîne qui s'éteint après le bypass (relevé du moteur 2.3)
  const el = $("#fxLive");
  if (el) el.hidden = !(EQ.fx_on && EQ.fx_bypass && fxTrail());
}
function renderFx() {
  const c = $("#fxCard");
  c.style.display = EQ.fx_on ? "" : "none";
  c.classList.toggle("byp", !!EQ.fx_bypass);
  $("#fxBypass").setAttribute("aria-checked", !!EQ.fx_bypass);
  for (const b of $$("[data-eping]", c)) b.setAttribute("aria-pressed", +b.dataset.eping === (EQ.echo_ping ? 1 : 0));
  $("#fxEcho").classList.toggle("off", !(EQ.echo_level > 0));
  $("#fxRevSec").classList.toggle("off", !(EQ.rev_level > 0));
  fxLive();
  if (EQ.fx_on) drawFx();
}

