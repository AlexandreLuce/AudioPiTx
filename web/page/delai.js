/* ---------- Délai analogique : son direct et répétitions selon le mélange (cos / sin), répétitions au-dessus de −60 dB ---------- */
const DLY_M = ["Bande", "BBD"];
let DW = 640, DH = 150, dlySpan = 0;
new ResizeObserver(() => {
  const w = Math.round($("#dlysvg").clientWidth);
  if (!w || w === DW) return;
  DW = w;
  DH = clamp(Math.round(w * 0.2), 130, 180);
  $("#dlysvg").setAttribute("viewBox", `0 0 ${DW} ${DH}`);
  dlySpan = 0;
  drawDly();
}).observe($("#dlysvg"));
(function buildDly() {
  const box = $("#dlyCard");
  const mk = (key, o) => KN[key] = Knob($(`[data-k="${key}"]`, box), {...o, def: EQDEF[key], change: v => eqChange({[key]: v})});
  mk("dly_mix", {label: "Mélange", aria: "Mélange : 0 % son direct seul, 50 % les deux à part égale, 100 % répétitions seules", min: 0, max: 100, step: 1, fmt: fmtPct});
  mk("dly_time", {label: "Temps", aria: "Temps du délai", min: 10, max: 2000, log: true, small: true, fmt: fmtMs,
    snap: v => { const s = v < 100 ? 1 : v < 1000 ? 5 : 10; return Math.round(v / s) * s; }});
  mk("dly_fb", {label: "Répétitions", aria: "Répétitions (contre-réaction) : au-delà de 100 %, auto-oscillation tenue par la saturation", min: 0, max: 110, step: 1, small: true, fmt: fmtPct});
  mk("dly_tone", {label: "Tonalité", aria: "Tonalité des répétitions (passe-bas)", min: 500, max: 20000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  mk("dly_low", {label: "Coupe-bas", aria: "Coupe-bas des répétitions (passe-haut)", min: 20, max: 1000, log: true, snap: snapHz, small: true, fmt: fmtHz});
  mk("dly_drive", {label: "Saturation", aria: "Saturation des répétitions", min: 0, max: 100, step: 1, small: true, fmt: fmtPct});
  mk("dly_mod", {label: "Modulation", aria: "Modulation du temps (pleurage de la bande, chorus du BBD)", min: 0, max: 100, step: 1, small: true, fmt: fmtPct});
  $("#dlyBypass").onclick = () => eqChange({dly_bypass: EQ.dly_bypass ? 0 : 1});
  for (const el of $$("[data-dmode]", box)) el.onclick = () => eqChange({dly_mode: +el.dataset.dmode});
  let taps = [];                                         // tap tempo : moyenne des derniers intervalles
  $("#dlyTap").onclick = () => {
    const t = performance.now(), b = $("#dlyTap");
    if (taps.length && t - taps[taps.length - 1] > 2500) taps = [];
    taps.push(t);
    if (taps.length > 6) taps.shift();
    b.setAttribute("aria-pressed", "true");
    setTimeout(() => b.setAttribute("aria-pressed", "false"), 90);
    if (taps.length >= 2) eqChange({dly_time: clamp(Math.round((taps[taps.length - 1] - taps[0]) / (taps.length - 1)), 10, 2000)});
  };
})();
function drawDly() {
  const T = EQ.dly_time / 1000, fb = EQ.dly_fb / 100, a = EQ.dly_mix * Math.PI / 200;
  const dry = Math.cos(a), wet = Math.sin(a), held = fb >= 1;
  const lead = wet > 1e-6 ? 20 * Math.log10(wet) : -Infinity;
  const n = lead < XDB ? 0 : held ? Infinity : fb <= 0 ? 1 : Math.min(200, 1 + Math.floor((lead - XDB) / (-20 * Math.log10(fb))));
  const need = Math.max(held ? Math.min(8 * T, 8) : n * T, 0.3);
  const span = [0.5, 1, 2, 3, 5, 8, 12, 20].find(v => v >= need * 1.05) || 20;
  const tx = t => XL + t / span * (DW - XL - XR), dy = db => XT + Math.max(XDB, Math.min(0, db)) / XDB * (DH - XT - XB);
  if (span !== dlySpan) {
    dlySpan = span;
    let g = "";
    const step = span <= 1 ? 0.1 : span <= 3 ? 0.5 : span <= 8 ? 1 : 2;
    for (let t = 0; t <= span + 1e-9; t += step) {
      const x = tx(t).toFixed(1), lab = t.toLocaleString(LOC, {maximumFractionDigits: 1}) + (t ? "" : " s");
      g += `<line class="gl" x1="${x}" x2="${x}" y1="${XT}" y2="${DH - XB}"/><text x="${x}" y="${DH - 6}" text-anchor="${t ? t >= span - 1e-9 ? "end" : "middle" : "start"}">${lab}</text>`;
    }
    for (const d of [0, -20, -40, -60]) {
      const y = dy(d).toFixed(1);
      g += `<line class="gl${d ? "" : " z"}" x1="${XL}" x2="${DW - XR}" y1="${y}" y2="${y}"/><text x="${XL - 6}" y="${y}" text-anchor="end" dominant-baseline="central">${d}</text>`;
    }
    $("#dlyGrid").innerHTML = g;
  }
  const y0 = dy(XDB).toFixed(1);
  let taps = dry > 1e-6 ? `<line class="d" x1="${tx(0).toFixed(1)}" x2="${tx(0).toFixed(1)}" y1="${y0}" y2="${dy(20 * Math.log10(dry)).toFixed(1)}"><title>Son direct</title></line>` : "";
  for (let k = 1; k <= n && k * T <= span; k++) {
    const db = lead + (held ? 0 : (k - 1) * 20 * Math.log10(Math.max(fb, 1e-9))), x = tx(k * T).toFixed(1);
    taps += `<line${held ? ' class="h"' : ""} x1="${x}" x2="${x}" y1="${y0}" y2="${dy(db).toFixed(1)}"/>`;
  }
  $("#dlyTaps").innerHTML = taps;
  // en direct : le tempo (pour le caler sur la musique) et les alertes ; le reste se lit sur le graphique et les boutons
  const bbd = !!EQ.dly_mode, bw = 819.2 / T, bpm = Math.round(60000 / EQ.dly_time);
  const parts = bpm >= 30 && bpm <= 300 ? [`${bpm} BPM`] : [];   // BBD : 4096 étages
  if (bbd && bw < EQ.dly_tone) parts.push(`aigus limités à ${fmtHz(snapHz(bw)).join(" ")} par le temps`);
  if (held && EQ.dly_mix > 0) parts.push("auto-oscillation : les répétitions ne s'éteignent plus");
  $("#dlyInfo").textContent = parts.join(" · ");
  $("#dlyInfo").classList.toggle("warn", held && EQ.dly_mix > 0);
}
function dlyLive() {                                     // répétitions qui s'éteignent après le bypass (relevé du moteur 2.6)
  const el = $("#dlyLive");
  if (el) el.hidden = !(EQ.dly_on && EQ.dly_bypass && dlyTrail());
}
function renderDly() {
  const c = $("#dlyCard");
  c.style.display = EQ.dly_on ? "" : "none";
  c.classList.toggle("byp", !!EQ.dly_bypass);
  $("#dlyBypass").setAttribute("aria-checked", !!EQ.dly_bypass);
  for (const b of $$("[data-dmode]", c)) b.setAttribute("aria-pressed", +b.dataset.dmode === (EQ.dly_mode ? 1 : 0));
  dlyLive();
  if (EQ.dly_on) drawDly();
}

