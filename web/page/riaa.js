/* ---------- Correction RIAA (platine vinyle) : courbe de la norme, filtre subsonique et gain, mêmes formules que audiopitx-engine ---------- */
let RW = 640, RH = 170;                                  // suivent la largeur affichée (texte à 11 px comme les égaliseurs)
const RF0 = 10, RDB0 = -30, RDB1 = 30;
const riaH = f => { const w2 = (2 * Math.PI * f) ** 2; return (1 + w2 * 318e-6 ** 2) / ((1 + w2 * 3180e-6 ** 2) * (1 + w2 * 75e-6 ** 2)); };
const riaDb = f => 10 * Math.log10(riaH(f) / riaH(1000)) - (EQ.ria_sub ? 10 * Math.log10(1 + (EQ.ria_freq / f) ** 4) : 0);
const rx = f => PL + Math.log(f / RF0) / Math.log(FMAX / RF0) * (RW - PL - PR);
const ry = db => PT + (RDB1 - clamp(db, RDB0, RDB1)) / (RDB1 - RDB0) * (RH - PT - PB);
new ResizeObserver(() => {
  const w = Math.round($("#riasvg").clientWidth);
  if (!w || w === RW) return;
  RW = w;
  RH = clamp(Math.round(w * 0.26), 140, 190);
  $("#riasvg").setAttribute("viewBox", `0 0 ${RW} ${RH}`);
  riaGrid();
  renderRia();
}).observe($("#riasvg"));
function riaGrid() {
  let g = "";
  for (const f of [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, ...(RW < 450 ? [] : [10000]), 20000]) {
    const x = rx(f).toFixed(1);
    g += `<line class="gl" x1="${x}" x2="${x}" y1="${PT}" y2="${RH - PB}"/><text x="${x}" y="${RH - 7}" text-anchor="${f === 10 ? "start" : f === 20000 ? "end" : "middle"}">${f >= 1000 ? f / 1000 + "k" : f}</text>`;
  }
  for (const d of [-20, -10, 0, 10, 20]) {
    const y = ry(d).toFixed(1);
    g += `<line class="gl${d ? "" : " z"}" x1="${PL}" x2="${RW - PR}" y1="${y}" y2="${y}"/><text x="${PL - 6}" y="${y}" text-anchor="end" dominant-baseline="central">${d > 0 ? "+" + d : d}</text>`;
  }
  $("#riaGrid").innerHTML = g;
}
(function buildRia() {
  riaGrid();
  const box = $("#riaCard");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  mk("ria_gain", {label: "Gain", aria: "Gain de la correction à 1 kHz : 0 dB avec un préampli, 35 à 45 dB pour une cellule à aimant mobile branchée directement", min: 0, max: 60, step: 0.5, fmt: fmtDb});
  mk("ria_freq", {label: "Coupure", aria: "Coupure du filtre subsonique", min: 10, max: 40, step: 1, small: true, fmt: v => [String(Math.round(v)), "Hz"]});
  $("#riaBypass").onclick = () => eqChange({ria_bypass: EQ.ria_bypass ? 0 : 1});
  $("#riaSub").onclick = () => eqChange({ria_sub: EQ.ria_sub ? 0 : 1});
})();
function renderRia() {
  const c = $("#riaCard");
  c.style.display = EQ.ria_on ? "" : "none";
  c.classList.toggle("byp", !!EQ.ria_bypass);
  c.classList.toggle("nosub", !EQ.ria_sub);
  $("#riaBypass").setAttribute("aria-checked", !!EQ.ria_bypass);
  $("#riaSub").setAttribute("aria-checked", !!EQ.ria_sub);
  if (!EQ.ria_on) return;
  const N = 160, pts = [];
  for (let i = 0; i <= N; i++) {
    const f = RF0 * Math.pow(FMAX / RF0, i / N);
    pts.push(rx(f).toFixed(1) + " " + ry(riaDb(f)).toFixed(1));
  }
  $("#riaCurve").setAttribute("d", "M" + pts.join("L"));
  $("#riaInfo").hidden = !(riaOn() && EQ.ria_gain >= 30);
}

