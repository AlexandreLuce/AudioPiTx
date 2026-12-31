/* ---------- Mixage : deux voies (entrée son, instruments) et leurs départs vers les effets, un retour par effet ---------- */
const MIX_OFF = -40, MIX_MAX = 6;                       // fader tout en bas : fermé
const MIX_CH = [
  {id: "in", name: "Entrée son", of: "de l'entrée son", c: "#34d399"},
  {id: "sir", name: "Instruments", of: "des instruments", c: "#fb7185"},
];
// Plugins entendus par la voie des instruments (« sir » : le nom d'origine de ses réglages) : en ajouter un ici
const MIX_INS = [() => EQ.sir_on, () => SYN.on, () => TBC.on, () => T8.on];
const MIX_FX = [
  {id: "flt", name: "Filtre", to: "le filtre résonant", of: "du filtre résonant", c: "#f472b6", plug: "Filtre résonant"},
  {id: "dly", name: "Délai", to: "le délai", of: "du délai", c: "#fbbf24", plug: "Délai analogique"},
  {id: "echo", name: "Écho", to: "l'écho", of: "de l'écho", c: "#38bdf8", plug: "Écho et réverbération"},
  {id: "rev", name: "Réverb", to: "la réverbération", of: "de la réverbération", c: "#a78bfa", plug: "Écho et réverbération"},
];
// Effet : plugin activé, en service (sorti de son bypass), et ce qui le met en service ou en bypass
const MIX_ST = {
  flt: [() => EQ.flt_on, () => fltOn(), on => on ? {flt_bypass: 0} : {flt_bypass: 1, flt2_bypass: 1}],
  dly: [() => EQ.dly_on, () => EQ.dly_on && !EQ.dly_bypass, on => ({dly_bypass: on ? 0 : 1})],
  echo: [() => EQ.fx_on, () => EQ.fx_on && !EQ.fx_bypass, on => ({fx_bypass: on ? 0 : 1})],
};
MIX_ST.rev = MIX_ST.echo;                               // l'écho et la réverbération ont le même bypass
// Fader vertical, même usage qu'un bouton rotatif : glisser (Maj : fin), molette, flèches, double-clic : 0 dB. La course
// est celle d'une table : 0 dB aux quatre cinquièmes, de plus en plus serrée vers le bas
const mixP = db => Math.pow((db - MIX_OFF) / (MIX_MAX - MIX_OFF), 1.6);
function Fader(host, o) {
  const marks = [6, 0, -6, -12, -24, MIX_OFF].map(d => `<span style="--p:${mixP(d).toFixed(3)}">${d > 0 ? "+" + d : d === MIX_OFF ? "−∞" : d < 0 ? "−" + -d : 0}</span>`).join("");
  host.innerHTML = `<div class="fw"><div class="fscale" aria-hidden="true">${marks}</div>
      <div class="fader" tabindex="0" role="slider" aria-orientation="vertical" aria-label="${esc(o.aria)}" aria-valuemin="${MIX_OFF}" aria-valuemax="${MIX_MAX}"><i class="ftrk"></i><i class="fcap"></i></div>
      <div class="glv"><i class="gm"></i><i class="gh"></i></div></div><div class="kval"><span></span><em>dB</em></div>`;
  const f = $(".fader", host), num = $(".kval span", host);
  const snap = x => clamp(Math.round(x * 2) / 2, MIX_OFF, MIX_MAX), fromP = p => snap(MIX_OFF + Math.pow(clamp(p, 0, 1), 1 / 1.6) * (MIX_MAX - MIX_OFF));
  let v = o.def, drag = null;
  function draw() {
    const shut = v <= MIX_OFF;
    f.style.setProperty("--p", mixP(v).toFixed(4));
    num.textContent = shut ? "−∞" : fmtDb(v)[0];
    f.setAttribute("aria-valuenow", v);
    f.setAttribute("aria-valuetext", shut ? "fermé" : fmtDb(v).join(" "));
  }
  const user = nv => { nv = snap(nv); if (nv !== v) { v = nv; draw(); o.change(v); } };
  f.addEventListener("pointerdown", e => { if (e.button) return; f.setPointerCapture(e.pointerId); drag = {y: e.clientY, p: mixP(v)}; dragging = true; e.preventDefault(); f.focus(); });
  f.addEventListener("pointermove", e => {
    if (!drag || !f.hasPointerCapture(e.pointerId)) return;
    user(fromP(drag.p + (drag.y - e.clientY) / (f.clientHeight - 26) / (e.shiftKey ? 5 : 1)));
  });
  const end = () => { drag = null; dragging = false; };
  f.addEventListener("pointerup", end);
  f.addEventListener("pointercancel", end);
  f.addEventListener("wheel", e => { e.preventDefault(); user(v + (e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 0.5 : 1)); }, {passive: false});
  f.addEventListener("keydown", e => {
    const to = {Home: MIX_OFF, End: MIX_MAX}[e.key], d = {ArrowUp: 0.5, ArrowRight: 0.5, ArrowDown: -0.5, ArrowLeft: -0.5, PageUp: 3, PageDown: -3}[e.key];
    if (to === undefined && !d) return;
    e.preventDefault();
    user(d ? v + d : to);
  });
  f.addEventListener("dblclick", () => user(o.def));
  draw();
  return {set(nv) { nv = snap(nv); if (!drag && nv !== v) { v = nv; draw(); } }};
}
const MLV = [];                                         // vumètres, dans l'ordre du relevé du moteur : voies puis retours
(function buildMix() {
  const mute = (k, aria) => `<button class="kill" type="button" data-mix="${k}" aria-pressed="false" aria-label="${esc(aria)}">Couper</button>`;
  $("#mixCh").innerHTML = MIX_CH.map(c => `<div class="mst ch" id="mst-${c.id}" style="--c:${c.c}">
      <div class="msth"><h3>${c.name}</h3><small class="mnote" hidden></small></div>
      <div class="mstb"><div class="msnd" role="group" aria-label="${esc(`Départs ${c.of}`)}">${MIX_FX.map(e => `<div data-k="mix_${c.id}_${e.id}" style="--c:${e.c}"></div>`).join("")}</div>
        <div class="mfad" data-k="mix_${c.id}_level"></div></div>
      ${mute(`mix_${c.id}_mute`, `Couper la voie ${c.of}`)}</div>`).join("");
  $("#mixRet").innerHTML = MIX_FX.map(e => `<div class="mst" id="mst-${e.id}" style="--c:${e.c}">
      <div class="msth"><h3>${e.name}</h3><button class="led" type="button" role="switch" data-mixfx="${e.id}"></button></div>
      <div class="mstb"><div class="mfad" data-k="mix_${e.id}_ret"></div></div><small class="mnote" hidden></small>
      ${mute(`mix_${e.id}_mute`, `Couper le retour ${e.of}`)}</div>`).join("");
  const box = $("#mixCard"), at = k => $(`[data-k="${k}"]`, box), opt = k => ({def: EQDEF[k], change: v => eqChange({[k]: v})});
  const lv = k => { const g = $(".glv", at(k)); MLV.push({m: $(".gm", g), h: $(".gh", g), lv: MIN_DB, hold: MIN_DB, holdT: 0}); };
  for (const c of MIX_CH) {
    const k = `mix_${c.id}_level`;
    KN[k] = Fader(at(k), {...opt(k), def: 0, aria: `Niveau ${c.of}`});
    lv(k);
    for (const e of MIX_FX) {
      const s = `mix_${c.id}_${e.id}`;
      KN[s] = Knob(at(s), {...opt(s), label: e.name, aria: `Départ ${c.of} vers ${e.to}`, min: 0, max: 100, step: 1, small: true, fmt: fmtPct});
    }
  }
  for (const e of MIX_FX) {
    const k = `mix_${e.id}_ret`;
    KN[k] = Fader(at(k), {...opt(k), aria: `Retour ${e.of}`});
    lv(k);
  }
  for (const b of $$("[data-mix]", box)) b.onclick = () => eqChange({[b.dataset.mix]: EQ[b.dataset.mix] ? 0 : 1});
  for (const b of $$("[data-mixfx]", box)) b.onclick = () => { const st = MIX_ST[b.dataset.mixfx]; eqChange(st[2](!st[1]())); };
  $("#mixBypass").onclick = () => eqChange({mix_bypass: EQ.mix_bypass ? 0 : 1});
  // le routage se règle dans le plugin : sa carte, relue à l'ouverture de l'onglet
  $("#mixRoute").onclick = e => {
    e.preventDefault();
    showTab("plugins");
    let n = 20;
    (function open() { if ($("#pl-mixer")) go("pl-mixer"); else if (n--) setTimeout(open, 150); })();
  };
})();
function drawMix(t) {
  if (EQ.mix_on && !$("#mixCard").classList.contains("folded")) drawLv(MLV, LV && LV.mixer, t, MIN_DB, 0);
}
function mixRouting() {                                  // routage en service, en clair
  const out = [], pre = MIX_CH.filter(c => EQ[`mix_${c.id}_pre`]);
  out.push(pre.length === 2 ? "Départs avant les faders" : pre.length ? `Départs ${pre[0].of} avant le fader` : "Départs après les faders");
  if (EQ.mix_flt_pos) out.push(EQ.mix_flt_pos === 1 ? "filtre en série sur l'entrée son" : "filtre en série sur les instruments");
  MIX_FX.forEach((a, i) => MIX_FX.slice(i + 1).forEach(b => { if (EQ[`mix_${a.id}_${b.id}`] && !(a.id === "flt" && EQ.mix_flt_pos)) out.push(`retour ${a.of} dans ${b.to}`); }));
  return out.join(" · ");
}
function renderMix() {
  const c = $("#mixCard"), ser = !!EQ.mix_flt_pos;
  c.style.display = EQ.mix_on ? "" : "none";
  c.classList.toggle("byp", !!EQ.mix_bypass);
  $("#mixBypass").setAttribute("aria-checked", !!EQ.mix_bypass);
  // cartes des effets : réglages que le mixage remplace
  for (const k of ["dly_mix", "echo_level", "rev_level"]) {
    const el = $(`[data-k="${k}"]`);
    el.classList.toggle("bymix", mixOn());
    el.title = mixOn() ? "Mixage en service : ce réglage est remplacé par ses départs et ses retours" : "";
  }
  if (!EQ.mix_on) return;
  for (const b of $$("[data-mix]", c)) b.setAttribute("aria-pressed", !!EQ[b.dataset.mix]);
  const note = (el, txt) => { const n = $(".mnote", el); n.hidden = !txt; if (n.textContent !== txt) n.textContent = txt; };
  const ins = $(`#mst-${MIX_CH[1].id}`), heard = MIX_INS.some(f => f());
  ins.classList.toggle("off", !heard);
  note(ins, heard ? "" : "aucun plugin activé");
  for (const e of MIX_FX) {
    const el = $(`#mst-${e.id}`), led = $(".led", el), [has, on] = MIX_ST[e.id].map(f => !!f()), s = e.id === "flt" && ser;
    el.classList.toggle("off", !on);
    el.classList.toggle("ser", s);
    led.disabled = !has;
    led.setAttribute("aria-checked", on);
    led.textContent = !has ? "—" : on ? "ON" : "BYP";
    led.title = !has ? `Plugin « ${e.plug} » arrêté` : on ? "En service ; un appui : bypass" : "En bypass, l'effet reste muet ; un appui : en service";
    led.setAttribute("aria-label", `Mise en service ${e.of}`);
    note(el, s ? (EQ.mix_flt_pos === 1 ? "en série sur l'entrée" : "en série sur les instruments") : "");
    for (const ch of MIX_CH) $(`[data-k="mix_${ch.id}_${e.id}"]`, c).classList.toggle("off", !on || s);
  }
  $("#mixInfo").textContent = mixRouting();
}

