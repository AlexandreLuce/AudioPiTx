/* ---------- Filtre résonant : mêmes formules que audiopitx-engine (réponse d'un filtre à variables d'état
 * trapézoïdal = celle des filtres du « Audio EQ Cookbook ») ---------- */
const FLT_QMAX = 12, FLT_T = ["Passe-bas", "Passe-haut", "Passe-bande"];
function fltQ(type, slope, r) {                       // Q de chaque étage selon la résonance (0 à 100 %)
  const t = r / 100, q1 = Math.SQRT1_2 * Math.pow(FLT_QMAX / Math.SQRT1_2, t);
  return type !== 2 && slope ? [0.5411961, 1.306563 * Math.pow(FLT_QMAX / 1.306563, t)] : slope ? [q1, q1] : [q1];
}
function fltCoef(type, fs, f, q) {
  const w = 2 * Math.PI * Math.min(f, fs * 0.45) / fs, c = Math.cos(w), al = Math.sin(w) / (2 * q), a0 = 1 + al;
  const b = type === 0 ? [(1 - c) / 2, 1 - c, (1 - c) / 2] : type === 1 ? [(1 + c) / 2, -(1 + c), (1 + c) / 2] : [al, 0, -al];
  return [b[0] / a0, b[1] / a0, b[2] / a0, -2 * c / a0, (1 - al) / a0];
}
function fuDb(u, f) {                                 // réponse d'un filtre à la fréquence f (dB, gain et kill compris)
  const p = u.p, t = EQ[p + "type"], sl = EQ[p + "slope"], fc = EQ[p + "freq"], w = 2 * Math.PI * Math.min(f, FS * 0.499) / FS;
  if (EQ[p + "bypass"]) return 0;
  if (!EQ[p + "kill"]) return fltQ(t, sl, EQ[p + "res"]).reduce((s, q) => s + magDb(fltCoef(t, FS, fc, q), w), 0) + EQ[p + "gain"];
  if (t === 2) {                                      // kill du passe-bande : réjecteur de même largeur
    const q = fltQ(2, 0, EQ[p + "res"])[0], ww = 2 * Math.PI * Math.min(fc, FS * 0.45) / FS, c = Math.cos(ww), a0 = 1 + Math.sin(ww) / (2 * q);
    return magDb([1 / a0, -2 * c / a0, 1 / a0, -2 * c / a0, (1 - Math.sin(ww) / (2 * q)) / a0], w) + EQ[p + "gain"];
  }
  const kt = t === 0 ? 1 : 0;                         // passe-bas -> passe-haut, et l'inverse (Butterworth)
  return fltQ(kt, sl, 0).reduce((s, q) => s + magDb(fltCoef(kt, FS, fc, q), w), 0) + EQ[p + "gain"];
}
const fltDb = f => fuDb(FU[0], f) + fuDb(FU[1], f);
const FW = 640, FH = 200, FDB0 = -36, FDB1 = 24;
const ffx = f => PL + Math.log(f / FMIN) / Math.log(FMAX / FMIN) * (FW - PL - PR);
const ffy = db => PT + (FDB1 - clamp(db, FDB0, FDB1)) / (FDB1 - FDB0) * (FH - PT - PB);
const fdy = r => FH - PB - r / 100 * (FH - PT - PB);  // résonance -> hauteur du point
(function buildFlt() {
  let g = "";
  for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
    const x = ffx(f).toFixed(1);
    g += `<line class="gl" x1="${x}" x2="${x}" y1="${PT}" y2="${FH - PB}"/><text x="${x}" y="${FH - 7}" text-anchor="${f === 20 ? "start" : f === 20000 ? "end" : "middle"}">${f >= 1000 ? f / 1000 + "k" : f}</text>`;
  }
  for (const d of [-36, -24, -12, 0, 12, 24]) {
    const y = ffy(d).toFixed(1);
    g += `<line class="gl${d ? "" : " z"}" x1="${PL}" x2="${FW - PR}" y1="${y}" y2="${y}"/><text x="${PL - 6}" y="${y}" text-anchor="end" dominant-baseline="central">${d > 0 ? "+" + d : d}</text>`;
  }
  $("#fltGrid").innerHTML = g;
  for (const u of FU) {
    const box = $(`.fu[data-fu="${u.n}"]`), p = u.p;
    const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
    mk(p + "freq", {label: "Fréquence", aria: `Fréquence du filtre ${u.n}`, min: 20, max: 20000, log: true, snap: snapHz, fmt: fmtHz});
    mk(p + "res", {label: "Résonance", aria: `Résonance du filtre ${u.n}`, min: 0, max: 100, step: 1, small: true, fmt: v => [String(Math.round(v)), "%"]});
    mk(p + "gain", {label: "Gain", aria: `Gain du filtre ${u.n}`, min: -24, max: 12, step: 0.5, bip: true, small: true, fmt: fmtDb});
    $("[data-fbyp]", box).onclick = () => eqChange({[p + "bypass"]: EQ[p + "bypass"] ? 0 : 1});
    for (const el of $$("[data-ftype]", box)) el.onclick = () => eqChange({[p + "type"]: +el.dataset.ftype});
    for (const el of $$("[data-fslope]", box)) el.onclick = () => eqChange({[p + "slope"]: +el.dataset.fslope});
    momentary($("[data-fkill]", box), p + "kill");
  }
  // glisser un point : fréquence à l'horizontale, résonance à la verticale (haut = 100 %) ; appui hors des points :
  // le plus proche vient se placer sous le doigt
  const svg = $("#fltsvg");
  const at = e => { const pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY; return pt.matrixTransform(svg.getScreenCTM().inverse()); };
  let cur = null;
  const set = e => {
    const pt = at(e), p = cur.p, f = snapHz(clamp(FMIN * Math.pow(FMAX / FMIN, (pt.x - PL) / (FW - PL - PR)), 20, 20000));
    const r = Math.round(clamp((FH - PB - pt.y) / (FH - PT - PB) * 100, 0, 100));
    if (f !== EQ[p + "freq"] || r !== EQ[p + "res"]) eqChange({[p + "freq"]: f, [p + "res"]: r});
  };
  svg.addEventListener("pointerdown", e => {
    const pt = at(e), d = u => Math.hypot(ffx(Math.min(EQ[u.p + "freq"], FS * 0.45)) - pt.x, fdy(EQ[u.p + "res"]) - pt.y)
      + (EQ[u.p + "bypass"] ? 40 : 0);                // à distance égale, le filtre en service
    cur = d(FU[0]) <= d(FU[1]) ? FU[0] : FU[1];
    svg.setPointerCapture(e.pointerId); dragging = true; e.preventDefault(); set(e);
  });
  svg.addEventListener("pointermove", e => { if (cur && svg.hasPointerCapture(e.pointerId)) set(e); });
  const end = () => { dragging = false; cur = null; };
  svg.addEventListener("pointerup", end);
  svg.addEventListener("pointercancel", end);
})();
// Interrupteur de direct (kill) : appui bref = enclenché jusqu'au prochain appui ; appui long (≥ 0,3 s) = le temps de
// l'appui seulement
function momentary(btn, key) {
  let t0 = 0, was = 0;
  btn.addEventListener("pointerdown", e => {
    if (e.button) return;
    btn.setPointerCapture(e.pointerId);
    t0 = performance.now(); was = EQ[key] ? 1 : 0;
    if (!was) eqChange({[key]: 1});
    e.preventDefault();
  });
  const up = () => {
    if (!t0) return;
    const long = performance.now() - t0 >= 300;
    t0 = 0;
    if (was || long) eqChange({[key]: 0});           // relâché : appui long, ou appui sur un kill déjà enclenché
  };
  btn.addEventListener("pointerup", up);
  btn.addEventListener("pointercancel", up);
  btn.addEventListener("keydown", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); eqChange({[key]: EQ[key] ? 0 : 1}); } });
}
function drawFlt() {
  const N = 200, pts = [], one = [[], []];
  let peak = -99;
  for (let i = 0; i <= N; i++) {
    const f = FMIN * Math.pow(FMAX / FMIN, i / N), a = fuDb(FU[0], f), b = fuDb(FU[1], f), x = ffx(f).toFixed(1);
    peak = Math.max(peak, a + b);
    pts.push(x + " " + ffy(a + b).toFixed(1));
    one[0].push(x + " " + ffy(a).toFixed(1)); one[1].push(x + " " + ffy(b).toFixed(1));
  }
  $("#fltCurve").setAttribute("d", "M" + pts.join("L"));
  $("#fltArea").setAttribute("d", `M${PL} ${ffy(FDB0)}L${pts.join("L")}L${FW - PR} ${ffy(FDB0)}Z`);
  const both = !EQ.flt_bypass && !EQ.flt2_bypass;     // courbe de chaque filtre : seulement s'ils agissent tous les deux
  FU.forEach((u, i) => {
    const c = $(`#fltsvg [data-fc="${u.n}"]`);
    c.setAttribute("d", both ? "M" + one[i].join("L") : "");
    const g = $(`#fltsvg [data-fd="${u.n}"]`), f = Math.min(EQ[u.p + "freq"], FS * 0.45), x = ffx(f).toFixed(1), y = fdy(EQ[u.p + "res"]).toFixed(1);
    $("circle", g).setAttribute("cx", x); $("circle", g).setAttribute("cy", y);
    $("text", g).setAttribute("x", x); $("text", g).setAttribute("y", y);
    const l = $("line", g), yc = ffy(fuDb(u, f) + fuDb(FU[1 - i], f)).toFixed(1);
    for (const [k, v] of [["x1", x], ["x2", x], ["y1", yc], ["y2", y]]) l.setAttribute(k, v);
    g.classList.toggle("off", !!EQ[u.p + "bypass"]);
    g.classList.toggle("kill", !!EQ[u.p + "kill"] && !EQ[u.p + "bypass"]);
  });
  const info = $("#fltInfo");                         // seulement l'alerte utile en direct
  info.hidden = !(peak > 6 && fltOn());
  info.textContent = `Gain maximal ${peak > 0 ? "+" : ""}${nf(peak, 1)} dB : baisser le gain si la sortie sature`;
}
function renderFlt() {
  const c = $("#fltCard");
  c.style.display = EQ.flt_on ? "" : "none";
  c.classList.toggle("byp", !!EQ.flt_bypass && !!EQ.flt2_bypass);
  for (const u of FU) {
    const box = $(`.fu[data-fu="${u.n}"]`), p = u.p;
    box.classList.toggle("off", !!EQ[p + "bypass"]);
    $("[data-fbyp]", box).setAttribute("aria-checked", !!EQ[p + "bypass"]);
    $("[data-fkill]", box).setAttribute("aria-pressed", !!EQ[p + "kill"]);
    for (const b of $$("[data-ftype]", box)) b.setAttribute("aria-pressed", +b.dataset.ftype === EQ[p + "type"]);
    for (const b of $$("[data-fslope]", box)) b.setAttribute("aria-pressed", +b.dataset.fslope === (EQ[p + "slope"] ? 1 : 0));
  }
  if (EQ.flt_on) drawFlt();
}

