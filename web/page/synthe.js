/* ---------- Synthé (plugin) : sa carte dans la console tant qu'il est en marche ; façade : synthe-panneau.js ----------
 * Réglages et touches passent par /api/synth, que la page web transmet au plugin ; état relu deux fois par seconde, carte visible */
const SYN = {on: false, t: 0};
const synMoog = Moog($("#synBox"), {pre: $("#synPre"), fail: e => toast("Synthé", e.message, "err"),
  send: c => api("/api/synth", c).then(() => { if (!c.keys && !c.set && !("bend" in c)) synPoll(120); return null; })});
function synRender(p) {
  const was = SYN.on;
  SYN.on = !!p;
  $("#synCard").hidden = !p;
  $("#synWeb").hidden = !(p && p.web_port);
  if (p && p.web_port) $("#synWeb").href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  if (was !== SYN.on) { renderEq(); synPoll(0); }
}
function synPoll(ms) {
  clearTimeout(SYN.t);
  SYN.t = setTimeout(async () => {
    if (!SYN.on) return;                                 // relancé par synRender
    const see = !document.hidden && $("#t-console").classList.contains("on") && !$("#synCard").classList.contains("folded");
    if (see) try { synMoog.update(await api("/api/synth")); } catch (_) {}
    synPoll(500);
  }, ms);
}
(() => {                                                 // réglages par défaut : deux appuis, comme les autres cartes
  const b = $("#synRst");
  let t = 0;
  const disarm = () => { clearTimeout(t); t = 0; b.classList.remove("arm"); };
  b.onclick = () => { if (!t) { b.classList.add("arm"); t = setTimeout(disarm, 3000); return; } disarm(); synMoog.push({reset: 1}); };
  b.addEventListener("blur", disarm);
})();
